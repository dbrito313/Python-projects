"""Simulação: um grupo M3 com 12 jogadores M3 reais + 1 'falso M3'.

O falso M3 diz que é M3 mas na verdade joga como um M5.
Vê quantos jogos o sistema demora a tirá-lo do grupo, e quanto
isso afetou os ratings dos jogadores verdadeiros.

    python3 simulacao.py
"""
import random
from datetime import datetime, timedelta

from padel.levels import level_for
from padel.rating import expected_game_share
from padel.service import Padel, PadelError


def play_set(rng, p_game: float) -> tuple[int, int]:
    a = b = 0
    while True:
        if rng.random() < p_game:
            a += 1
        else:
            b += 1
        if (max(a, b) >= 6 and abs(a - b) >= 2) or max(a, b) == 7:
            return a, b


def play_match(rng, p_game: float) -> list[tuple[int, int]]:
    """Joga à melhor de 3 sets, jogo a jogo, com a probabilidade real."""
    sets = []
    while True:
        sets.append(play_set(rng, p_game))
        wa = sum(x > y for x, y in sets)
        wb = len(sets) - wa
        if wa == 2 or wb == 2:
            return sets


def simulate(seed: int = 7, verbose: bool = True) -> dict:
    rng = random.Random(seed)
    padel = Padel()
    club = padel.create_club("Clube Exemplo", "admin")
    padel.create_group("CLUBE-M3", club, "M3", "https://chat.whatsapp.com/exemplo")
    padel.create_group("CLUBE-M5", club, "M5")

    now = datetime(2026, 1, 5, 19, 0)
    true_skill = {}
    for i in range(12):
        phone = f"m3_{i:02d}"
        skill = rng.uniform(1530, 1670)
        true_skill[phone] = skill
        padel.register(phone, f"Jogador{i:02d}", "M3")
        # jogadores com historial: rating já estabilizado perto do nível real
        padel.db.execute("UPDATE players SET mu = ?, rd = 70, games_played = 30, "
                         "last_played = ? WHERE phone = ?",
                         (min(1695, max(1505, skill + rng.gauss(0, 20))), now.isoformat(), phone))
        padel.request_join(phone, "CLUBE-M3", now)

    ego = "ego"
    true_skill[ego] = 1250  # joga como M5
    padel.register(ego, "Ego", "M3")
    padel.request_join(ego, "CLUBE-M3", now)
    # um novato honesto: diz M3 e é mesmo M3 -> NÃO deve ser expulso
    true_skill["novato"] = 1580
    padel.register("novato", "Novato", "M3")
    padel.request_join("novato", "CLUBE-M3", now)
    honest_start = {p: padel.get_player(p).rating.mu for p in true_skill if p != ego}

    removed_after = None
    ego_history = []
    for rnd in range(40):
        now += timedelta(days=1)
        members = [r["phone"] for r in padel.db.execute(
            "SELECT phone FROM memberships WHERE group_code = 'CLUBE-M3'")]
        rng.shuffle(members)
        # o ego e o novato tentam sempre jogar enquanto puderem
        for eager in ("novato", ego):
            if eager in members:
                members.remove(eager)
                members.insert(0, eager)
        for chunk in range(0, 8, 4):  # 2 campos por dia
            game_id = padel.create_game("admin", "CLUBE-M3", now, f"Campo {chunk // 4 + 1}")
            joined = []
            for ph in list(members):
                if len(joined) == 4:
                    break
                try:
                    padel.sign_up(ph, game_id, now)
                    joined.append(ph)
                    members.remove(ph)
                except PadelError:
                    pass
            if len(joined) < 4:
                continue
            game = padel._game(game_id)
            team_a, team_b = padel._teams(game)
            ta = sum(true_skill[p] for p in team_a) / 2
            tb = sum(true_skill[p] for p in team_b) / 2
            sets = play_match(rng, expected_game_share(ta, tb))
            padel.report(team_a[0], game_id, sets, now)
            padel.confirm(team_b[0], game_id, now)
            if ego in joined:
                ego_history.append(padel.get_player(ego).rating.mu)
        if removed_after is None and not padel._is_member(ego, "CLUBE-M3"):
            removed_after = len(ego_history)

    veterans = [p for p in honest_start if p != "novato"]
    honest_kicked = [p for p in veterans if not padel._is_member(p, "CLUBE-M3")]
    honest_drift = sum(abs(padel.get_player(p).rating.mu - honest_start[p])
                       for p in veterans) / len(veterans)
    novato = padel.get_player("novato")
    ego_final = padel.get_player(ego).rating.mu
    if verbose:
        print("Rating do 'falso M3' (diz M3, joga como M5) após cada jogo:")
        print("  " + " ".join(f"{mu:.0f}" for mu in ego_history))
        if removed_after:
            print(f"-> Removido do grupo M3 ao fim de {removed_after} jogos "
                  f"(nível estimado: {level_for(ego_final)}).")
        else:
            print("-> Ainda não removido ao fim de 40 dias.")
        print(f"Novato honesto (M3 real): rating {novato.rating.mu:.0f}, "
              f"continua no grupo: {padel._is_member('novato', 'CLUBE-M3')}")
        print(f"Veteranos M3 expulsos injustamente: {len(honest_kicked)} de {len(veterans)}")
    return {"ego_games": len(ego_history), "removed_after": removed_after,
            "novato_ok": padel._is_member("novato", "CLUBE-M3"),
            "honest_kicked": len(honest_kicked), "honest_drift": honest_drift}


def summary(runs: int = 40) -> None:
    rs = [simulate(seed, verbose=False) for seed in range(runs)]
    games = sorted(r["ego_games"] for r in rs)
    print(f"\n=== {runs} simulações de 40 dias ===")
    print(f"Jogos M3 que o falso M3 conseguiu jogar: mediana {games[runs // 2]}, "
          f"pior caso {games[-1]}")
    print(f"Novato honesto manteve-se no M3: {sum(r['novato_ok'] for r in rs)}/{runs}")
    print(f"Veteranos M3 expulsos injustamente: "
          f"{sum(r['honest_kicked'] for r in rs)} em {runs * 12}")


if __name__ == "__main__":
    simulate()
    summary()
