"""Interpreta mensagens de WhatsApp e devolve as respostas a enviar.

Não depende do WhatsApp: recebe (telefone, texto) e devolve [(telefone, texto)].
Isto permite testar tudo localmente com o simulador.
"""
from __future__ import annotations

from datetime import datetime

from . import levels
from .service import Outgoing, Padel, PadelError, parse_sets

HELP = """🎾 Comandos:
REGISTAR <nome> <nível>   ex: REGISTAR Ana M3
NIVEL                     ver o teu rating
ENTRAR <grupo>            pedir entrada num grupo
JOGOS                     ver jogos abertos
JOGAR <id>                inscrever num jogo
SAIR <id>                 sair de um jogo
RESULTADO <id> 6-4 6-3    reportar (os teus jogos primeiro)
CONFIRMAR <id> / CONTESTAR <id>

Clubes (admin):
NOVOJOGO <grupo> <AAAA-MM-DD> <HH:MM> [campo]
RECOMENDAR <telefone> <nível>"""


class Bot:
    def __init__(self, padel: Padel):
        self.padel = padel

    def handle(self, phone: str, text: str, now: datetime | None = None) -> Outgoing:
        now = now or datetime.now()
        parts = text.strip().split()
        if not parts:
            return [(phone, HELP)]
        cmd, args = parts[0].upper(), parts[1:]
        try:
            return self._dispatch(phone, cmd, args, now)
        except PadelError as e:
            return [(phone, f"⚠️ {e}")]
        except (ValueError, IndexError):
            return [(phone, "Não percebi. Envia AJUDA para ver os comandos.")]

    def _dispatch(self, phone: str, cmd: str, args: list[str], now: datetime) -> Outgoing:
        p = self.padel
        if cmd == "REGISTAR":
            name, level = " ".join(args[:-1]), args[-1]
            if not name:
                raise ValueError
            player = p.register(phone, name, level)
            return [(phone, f"Bem-vindo/a {player.name}! Começas como {player.claimed_level} "
                            f"provisório. O teu nível real vai ser definido pelos resultados "
                            f"confirmados — não pelo que dizemos de nós próprios 😉")]
        if cmd == "NIVEL":
            pl = p.get_player(phone, now)
            if pl is None:
                raise PadelError("Ainda não estás registado. Envia: REGISTAR <nome> <nível>")
            status = "confirmado" if pl.rating.confirmed else "provisório"
            return [(phone, f"{pl.name}: rating {pl.rating.mu:.0f} ± {2 * pl.rating.rd:.0f}\n"
                            f"Nível {levels.level_for(pl.rating.mu)} ({status}), "
                            f"{pl.games_played} jogos.")]
        if cmd == "ENTRAR":
            return [(phone, p.request_join(phone, args[0], now))]
        if cmd == "JOGOS":
            games = p.open_games(phone)
            if not games:
                return [(phone, "Não há jogos abertos nos teus grupos.")]
            lines = [f"#{g['id']} {g['group_code']} {g['starts_at'][:16].replace('T', ' ')} "
                     f"{g['court'] or ''} ({g['n']}/4)" for g in games]
            return [(phone, "Jogos abertos:\n" + "\n".join(lines) + "\nEnvia JOGAR <id>")]
        if cmd == "JOGAR":
            return p.sign_up(phone, int(args[0]), now)
        if cmd == "SAIR":
            return p.leave(phone, int(args[0]))
        if cmd == "RESULTADO":
            return p.report(phone, int(args[0]), parse_sets(" ".join(args[1:])), now)
        if cmd == "CONFIRMAR":
            return p.confirm(phone, int(args[0]), now)
        if cmd == "CONTESTAR":
            return p.dispute(phone, int(args[0]))
        if cmd == "NOVOJOGO":
            when = datetime.fromisoformat(f"{args[1]}T{args[2]}")
            game_id = p.create_game(phone, args[0], when, " ".join(args[3:]))
            return [(phone, f"Jogo #{game_id} criado. Os jogadores do grupo {args[0].upper()} "
                            f"inscrevem-se com JOGAR {game_id}.")]
        if cmd == "RECOMENDAR":
            return [(phone, p.vouch(phone, args[0], args[1]))]
        return [(phone, HELP)]
