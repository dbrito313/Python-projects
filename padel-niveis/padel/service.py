"""Regras de negócio: jogadores, clubes, grupos, jogos e resultados.

Princípios anti-batota:
  1. O rating pertence ao JOGADOR (número de WhatsApp), não ao clube.
     O clube não o consegue editar; é o mesmo em todos os clubes.
  2. Só o próprio jogador se inscreve num jogo, a partir do seu WhatsApp.
     O clube pode meter quem quiser no grupo de WhatsApp, mas o bot só aceita
     inscrições de quem tem rating dentro da banda do grupo.
  3. Resultados só contam quando um adversário confirma.
  4. Jogadores novos ("provisórios") entram com incerteza alta: no máximo
     1 provisório por jogo, e o rating deles ajusta-se muito depressa.
     Saem do grupo quando o sistema tem confiança de que estão abaixo
     (ou acima) do nível — um mau dia não chega para expulsar ninguém.
  5. Os clubes podem recomendar o nível de um jogador novo, mas cada
     recomendação é verificada mais tarde. Clubes que inflacionam níveis
     perdem a confiança e as recomendações deixam de ter efeito.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import levels
from .matchmaking import best_pairing
from .rating import (RD_NEW, RD_VOUCHED, Rating, inflate_for_inactivity,
                     update_match)

MAX_PROVISIONAL_PER_GAME = 1
AUTO_CONFIRM_AFTER = timedelta(hours=24)
MIN_VOUCHES_TO_JUDGE = 5
MIN_CLUB_TRUST = 0.6

SCHEMA = """
CREATE TABLE IF NOT EXISTS clubs (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, admin_phone TEXT NOT NULL,
    vouch_hits INTEGER DEFAULT 0, vouch_total INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS groups_ (
    code TEXT PRIMARY KEY, club_id INTEGER NOT NULL REFERENCES clubs(id),
    level TEXT NOT NULL, invite_link TEXT);
CREATE TABLE IF NOT EXISTS players (
    phone TEXT PRIMARY KEY, name TEXT NOT NULL, mu REAL NOT NULL, rd REAL NOT NULL,
    claimed_level TEXT NOT NULL, games_played INTEGER DEFAULT 0, last_played TEXT,
    vouch_club_id INTEGER, vouch_level TEXT, vouch_resolved INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS memberships (
    group_code TEXT, phone TEXT, PRIMARY KEY (group_code, phone));
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY, group_code TEXT NOT NULL, starts_at TEXT NOT NULL,
    court TEXT, status TEXT NOT NULL DEFAULT 'open',
    team_a TEXT, team_b TEXT, sets TEXT, reported_by_team TEXT, reported_at TEXT);
CREATE TABLE IF NOT EXISTS signups (
    game_id INTEGER, phone TEXT, PRIMARY KEY (game_id, phone));
"""

Outgoing = list[tuple[str, str]]  # [(telefone, mensagem)]


class PadelError(Exception):
    """Erro com mensagem pronta a enviar ao utilizador."""


@dataclass
class Player:
    phone: str
    name: str
    rating: Rating
    claimed_level: str
    games_played: int
    last_played: datetime | None

    @property
    def provisional(self) -> bool:
        return not self.rating.confirmed


class Padel:
    def __init__(self, db_path: str = ":memory:"):
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ------------------------------------------------------------ clubes
    def create_club(self, name: str, admin_phone: str) -> int:
        cur = self.db.execute(
            "INSERT INTO clubs (name, admin_phone) VALUES (?, ?)", (name, admin_phone))
        self.db.commit()
        return cur.lastrowid

    def create_group(self, code: str, club_id: int, level: str, invite_link: str = "") -> None:
        self.db.execute("INSERT INTO groups_ VALUES (?, ?, ?, ?)",
                        (code.upper(), club_id, levels.normalize(level), invite_link))
        self.db.commit()

    def club_trust(self, club_id: int) -> float:
        c = self._club(club_id)
        return (c["vouch_hits"] + 1) / (c["vouch_total"] + 2)

    def club_is_trusted(self, club_id: int) -> bool:
        c = self._club(club_id)
        if c["vouch_total"] < MIN_VOUCHES_TO_JUDGE:
            return True
        return self.club_trust(club_id) >= MIN_CLUB_TRUST

    def _club(self, club_id: int) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM clubs WHERE id = ?", (club_id,)).fetchone()
        if row is None:
            raise PadelError("Clube não encontrado.")
        return row

    def _admin_club(self, admin_phone: str) -> sqlite3.Row:
        row = self.db.execute(
            "SELECT * FROM clubs WHERE admin_phone = ?", (admin_phone,)).fetchone()
        if row is None:
            raise PadelError("Só administradores de clube podem fazer isto.")
        return row

    def _group(self, code: str) -> sqlite3.Row:
        row = self.db.execute(
            "SELECT * FROM groups_ WHERE code = ?", (code.upper(),)).fetchone()
        if row is None:
            raise PadelError(f"Grupo {code} não existe.")
        return row

    # ---------------------------------------------------------- jogadores
    def register(self, phone: str, name: str, claimed_level: str) -> Player:
        level = levels.normalize(claimed_level)
        existing = self.get_player(phone)
        if existing and existing.games_played > 0:
            raise PadelError(
                "Já estás registado e já tens jogos. O teu nível agora é "
                "calculado pelos resultados e não pode ser alterado à mão.")
        self.db.execute(
            "INSERT OR REPLACE INTO players (phone, name, mu, rd, claimed_level) "
            "VALUES (?, ?, ?, ?, ?)",
            (phone, name, levels.starting_mu(level), RD_NEW, level))
        self.db.commit()
        return self.get_player(phone)

    def get_player(self, phone: str, now: datetime | None = None) -> Player | None:
        row = self.db.execute("SELECT * FROM players WHERE phone = ?", (phone,)).fetchone()
        if row is None:
            return None
        last = datetime.fromisoformat(row["last_played"]) if row["last_played"] else None
        r = Rating(row["mu"], row["rd"])
        if now and last:
            r = inflate_for_inactivity(r, (now - last).total_seconds() / 86400)
        return Player(phone, row["name"], r, row["claimed_level"],
                      row["games_played"], last)

    def _require_player(self, phone: str, now: datetime | None = None) -> Player:
        p = self.get_player(phone, now)
        if p is None:
            raise PadelError("Ainda não estás registado. Envia: REGISTAR <nome> <nível>")
        return p

    def vouch(self, admin_phone: str, player_phone: str, level: str) -> str:
        """O clube recomenda o nível de um jogador novo (só antes do 1º jogo)."""
        club = self._admin_club(admin_phone)
        level = levels.normalize(level)
        p = self._require_player(player_phone)
        if p.games_played > 0:
            raise PadelError("Só é possível recomendar jogadores que ainda não jogaram.")
        if not self.club_is_trusted(club["id"]):
            return ("As recomendações do teu clube estão suspensas: demasiados jogadores "
                    "recomendados acabaram fora do nível indicado.")
        self.db.execute(
            "UPDATE players SET mu = ?, rd = ?, vouch_club_id = ?, vouch_level = ?, "
            "vouch_resolved = 0 WHERE phone = ?",
            (levels.starting_mu(level), RD_VOUCHED, club["id"], level, player_phone))
        self.db.commit()
        return f"Recomendação registada: {p.name} como {level}. Vai ser verificada pelos resultados."

    # ------------------------------------------------------------- grupos
    def request_join(self, phone: str, group_code: str, now: datetime) -> str:
        p = self._require_player(phone, now)
        g = self._group(group_code)
        if not levels.can_join(p.rating, g["level"]):
            current = levels.level_for(p.rating.mu)
            raise PadelError(
                f"O grupo {g['code']} é de nível {g['level']}. O teu nível atual é "
                f"{current}. Procura um grupo {current}.")
        self.db.execute("INSERT OR IGNORE INTO memberships VALUES (?, ?)", (g["code"], phone))
        self.db.commit()
        extra = " (provisório: o teu nível vai ser confirmado nos próximos jogos)" \
            if p.provisional else ""
        link = f"\nLink do grupo: {g['invite_link']}" if g["invite_link"] else ""
        return f"Aceite no grupo {g['code']} ({g['level']}){extra}.{link}"

    def _is_member(self, phone: str, group_code: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM memberships WHERE group_code = ? AND phone = ?",
            (group_code, phone)).fetchone() is not None

    # -------------------------------------------------------------- jogos
    def create_game(self, admin_phone: str, group_code: str,
                    starts_at: datetime, court: str = "") -> int:
        club = self._admin_club(admin_phone)
        g = self._group(group_code)
        if g["club_id"] != club["id"]:
            raise PadelError("Esse grupo não pertence ao teu clube.")
        cur = self.db.execute(
            "INSERT INTO games (group_code, starts_at, court) VALUES (?, ?, ?)",
            (g["code"], starts_at.isoformat(), court))
        self.db.commit()
        return cur.lastrowid

    def _game(self, game_id: int) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        if row is None:
            raise PadelError(f"Jogo {game_id} não existe.")
        return row

    def _signups(self, game_id: int) -> list[str]:
        return [r["phone"] for r in self.db.execute(
            "SELECT phone FROM signups WHERE game_id = ?", (game_id,))]

    def open_games(self, phone: str) -> list[sqlite3.Row]:
        return list(self.db.execute(
            "SELECT g.*, (SELECT COUNT(*) FROM signups s WHERE s.game_id = g.id) AS n "
            "FROM games g JOIN memberships m ON m.group_code = g.group_code "
            "WHERE m.phone = ? AND g.status = 'open' ORDER BY g.starts_at", (phone,)))

    def sign_up(self, phone: str, game_id: int, now: datetime) -> Outgoing:
        p = self._require_player(phone, now)
        game = self._game(game_id)
        g = self._group(game["group_code"])
        if game["status"] != "open":
            raise PadelError("Este jogo já não está aberto.")
        if not self._is_member(phone, g["code"]):
            raise PadelError(f"Primeiro pede entrada no grupo: ENTRAR {g['code']}")
        if not levels.can_stay(p.rating, g["level"]):
            raise PadelError(
                f"O teu nível atual ({levels.level_for(p.rating.mu)}) já não "
                f"corresponde ao grupo {g['level']}.")
        current = self._signups(game_id)
        if phone in current:
            raise PadelError("Já estás inscrito neste jogo.")
        others = {ph: self._require_player(ph, now) for ph in current}
        if p.provisional and sum(o.provisional for o in others.values()) >= MAX_PROVISIONAL_PER_GAME:
            raise PadelError(
                "Este jogo já tem um jogador com nível por confirmar. "
                "Escolhe outro jogo para proteger o equilíbrio.")
        ratings = {ph: o.rating for ph, o in others.items()} | {phone: p.rating}

        self.db.execute("INSERT INTO signups VALUES (?, ?)", (game_id, phone))
        self.db.commit()
        if len(ratings) < 4:
            return [(phone, f"Inscrito no jogo {game_id} ({len(ratings)}/4).")]

        team_a, team_b, prob = best_pairing(ratings)
        self.db.execute(
            "UPDATE games SET status = 'full', team_a = ?, team_b = ? WHERE id = ?",
            (json.dumps(team_a), json.dumps(team_b), game_id))
        self.db.commit()
        names = {ph: self._require_player(ph).name for ph in ratings}
        msg = (f"Jogo {game_id} fechado! {game['starts_at'][:16].replace('T', ' ')} "
               f"{game['court'] or ''}\n"
               f"{names[team_a[0]]} & {names[team_a[1]]}  vs  "
               f"{names[team_b[0]]} & {names[team_b[1]]}\n"
               f"Equilíbrio previsto: {prob:.0%} / {1 - prob:.0%}\n"
               f"No fim, um jogador envia: RESULTADO {game_id} 6-4 6-3")
        return [(ph, msg) for ph in ratings]

    def leave(self, phone: str, game_id: int) -> Outgoing:
        game = self._game(game_id)
        if phone not in self._signups(game_id):
            raise PadelError("Não estás inscrito neste jogo.")
        if game["status"] not in ("open", "full"):
            raise PadelError("Já não é possível sair deste jogo.")
        self.db.execute("DELETE FROM signups WHERE game_id = ? AND phone = ?", (game_id, phone))
        self.db.execute(
            "UPDATE games SET status = 'open', team_a = NULL, team_b = NULL WHERE id = ?",
            (game_id,))
        self.db.commit()
        out = [(phone, f"Saíste do jogo {game_id}.")]
        if game["status"] == "full":
            out += [(ph, f"Alguém saiu do jogo {game_id}; voltou a estar aberto (3/4).")
                    for ph in self._signups(game_id)]
        return out

    # ---------------------------------------------------------- resultados
    def _teams(self, game: sqlite3.Row) -> tuple[list[str], list[str]]:
        if not game["team_a"]:
            raise PadelError("Este jogo ainda não tem equipas formadas.")
        return json.loads(game["team_a"]), json.loads(game["team_b"])

    def report(self, phone: str, game_id: int, sets: list[tuple[int, int]],
               now: datetime) -> Outgoing:
        """`sets` vem da perspetiva de quem reporta: (os meus jogos, os deles)."""
        game = self._game(game_id)
        if game["status"] not in ("full", "disputed"):
            raise PadelError("Este jogo não está à espera de resultado.")
        team_a, team_b = self._teams(game)
        if phone in team_a:
            mine, theirs, as_a = "A", team_b, sets
        elif phone in team_b:
            mine, theirs, as_a = "B", team_a, [(b, a) for a, b in sets]
        else:
            raise PadelError("Só jogadores deste jogo podem reportar o resultado.")
        _validate_sets(as_a)
        self.db.execute(
            "UPDATE games SET status = 'reported', sets = ?, reported_by_team = ?, "
            "reported_at = ? WHERE id = ?",
            (json.dumps(as_a), mine, now.isoformat(), game_id))
        self.db.commit()
        score = " ".join(f"{a}-{b}" for a, b in sets)
        reporter = self._require_player(phone).name
        return [(phone, f"Resultado registado. À espera de confirmação dos adversários.")] + [
            (ph, f"{reporter} reportou o jogo {game_id}: {score} (do ponto de vista dele/a).\n"
                 f"Responde CONFIRMAR {game_id} ou CONTESTAR {game_id}.")
            for ph in theirs]

    def confirm(self, phone: str, game_id: int, now: datetime) -> Outgoing:
        game = self._game(game_id)
        if game["status"] != "reported":
            raise PadelError("Não há resultado por confirmar neste jogo.")
        team_a, team_b = self._teams(game)
        confirming_team = team_b if game["reported_by_team"] == "A" else team_a
        if phone not in confirming_team:
            raise PadelError("O resultado tem de ser confirmado por um adversário.")
        return self._apply_result(game, now)

    def dispute(self, phone: str, game_id: int) -> Outgoing:
        game = self._game(game_id)
        team_a, team_b = self._teams(game)
        if phone not in team_a + team_b or game["status"] != "reported":
            raise PadelError("Não podes contestar este jogo.")
        self.db.execute("UPDATE games SET status = 'disputed' WHERE id = ?", (game_id,))
        self.db.commit()
        club = self._club(self._group(game["group_code"])["club_id"])
        return [(ph, f"Resultado do jogo {game_id} contestado. Reportem de novo o resultado "
                     f"correto (RESULTADO {game_id} ...).") for ph in team_a + team_b] + [
            (club["admin_phone"], f"[Admin] Resultado do jogo {game_id} foi contestado.")]

    def auto_confirm(self, now: datetime) -> Outgoing:
        """Corre periodicamente: confirma resultados não contestados ao fim de 24h."""
        out: Outgoing = []
        for game in self.db.execute("SELECT * FROM games WHERE status = 'reported'").fetchall():
            if now - datetime.fromisoformat(game["reported_at"]) >= AUTO_CONFIRM_AFTER:
                out += self._apply_result(game, now)
        return out

    def _apply_result(self, game: sqlite3.Row, now: datetime) -> Outgoing:
        team_a, team_b = self._teams(game)
        sets = json.loads(game["sets"])
        games_a, games_b = _count_games(sets)
        before = {ph: self._require_player(ph, now) for ph in team_a + team_b}
        new_a, new_b = update_match([before[p].rating for p in team_a],
                                    [before[p].rating for p in team_b],
                                    games_a, games_b)
        for ph, r in zip(team_a + team_b, new_a + new_b):
            self.db.execute(
                "UPDATE players SET mu = ?, rd = ?, games_played = games_played + 1, "
                "last_played = ? WHERE phone = ?", (r.mu, r.rd, now.isoformat(), ph))
        self.db.execute("UPDATE games SET status = 'done' WHERE id = ?", (game["id"],))
        self.db.commit()

        out: Outgoing = []
        for ph in team_a + team_b:
            p = self._require_player(ph, now)
            delta = p.rating.mu - before[ph].rating.mu
            out.append((ph, f"Jogo {game['id']} confirmado. Rating: {p.rating.mu:.0f} "
                            f"({delta:+.0f}), nível {levels.level_for(p.rating.mu)}"
                            f"{'' if p.rating.confirmed else ' (provisório)'}."))
            self._resolve_vouch(ph, p.rating)
            out += self._check_memberships(p)
        return out

    def _resolve_vouch(self, phone: str, r: Rating) -> None:
        row = self.db.execute("SELECT * FROM players WHERE phone = ?", (phone,)).fetchone()
        if row["vouch_club_id"] is None or row["vouch_resolved"] or not r.confirmed:
            return
        hit = levels.in_band(r, row["vouch_level"], levels.TOLERANCE)
        self.db.execute(
            "UPDATE clubs SET vouch_total = vouch_total + 1, vouch_hits = vouch_hits + ? "
            "WHERE id = ?", (int(hit), row["vouch_club_id"]))
        self.db.execute("UPDATE players SET vouch_resolved = 1 WHERE phone = ?", (phone,))
        self.db.commit()

    def _check_memberships(self, p: Player) -> Outgoing:
        """Remove o jogador de grupos cujo nível já não corresponde ao dele."""
        out: Outgoing = []
        rows = self.db.execute(
            "SELECT g.*, c.admin_phone FROM memberships m "
            "JOIN groups_ g ON g.code = m.group_code JOIN clubs c ON c.id = g.club_id "
            "WHERE m.phone = ?", (p.phone,)).fetchall()
        for g in rows:
            if levels.can_stay(p.rating, g["level"]):
                continue
            self.db.execute("DELETE FROM memberships WHERE group_code = ? AND phone = ?",
                            (g["code"], p.phone))
            self.db.commit()
            new_level = levels.level_for(p.rating.mu)
            alt = self.db.execute(
                "SELECT code FROM groups_ WHERE club_id = ? AND level = ?",
                (g["club_id"], new_level)).fetchone()
            hint = f" Podes pedir entrada no grupo {alt['code']}: ENTRAR {alt['code']}" if alt else ""
            out.append((p.phone, f"Os teus resultados indicam nível {new_level}, por isso "
                                 f"saíste do grupo {g['code']} ({g['level']}).{hint}"))
            out.append((g["admin_phone"], f"[Admin] {p.name} ({p.phone}) já não é "
                                          f"{g['level']}: removam-no do grupo de WhatsApp {g['code']}."))
        return out


def parse_sets(text: str) -> list[tuple[int, int]]:
    """'6-3 6-4' -> [(6, 3), (6, 4)]"""
    sets = []
    for part in text.replace(",", " ").split():
        try:
            a, b = part.split("-")
            sets.append((int(a), int(b)))
        except ValueError:
            raise PadelError(f"Resultado inválido: '{part}'. Exemplo: 6-3 6-4") from None
    return sets


def _validate_sets(sets: list[tuple[int, int]]) -> None:
    if not 1 <= len(sets) <= 3:
        raise PadelError("Indica entre 1 e 3 sets. Exemplo: 6-3 6-4")
    for a, b in sets:
        if a == b or min(a, b) < 0 or max(a, b) > 20:
            raise PadelError(f"Set inválido: {a}-{b}")
    wins = sum(a > b for a, b in sets)
    if wins * 2 == len(sets):
        raise PadelError("O resultado tem de ter um vencedor.")


def _count_games(sets: list[tuple[int, int]]) -> tuple[int, int]:
    """Soma jogos; um super tie-break (ex: 10-8) conta como 1-0."""
    ga = gb = 0
    for a, b in sets:
        if max(a, b) > 7:
            a, b = int(a > b), int(b > a)
        ga, gb = ga + a, gb + b
    return ga, gb
