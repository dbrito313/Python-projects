"""Formação de equipas equilibradas."""
from __future__ import annotations

from .rating import Rating, win_probability


def best_pairing(players: dict[str, Rating]) -> tuple[list[str], list[str], float]:
    """Dos 3 emparelhamentos possíveis com 4 jogadores, escolhe o mais equilibrado.

    Devolve (equipa_a, equipa_b, prob_vitoria_a).
    """
    if len(players) != 4:
        raise ValueError("Um jogo precisa de exatamente 4 jogadores")
    ids = sorted(players)
    first = ids[0]
    best = None
    for partner in ids[1:]:
        a = [first, partner]
        b = [p for p in ids if p not in a]
        prob = win_probability([players[x] for x in a], [players[x] for x in b])
        if best is None or abs(prob - 0.5) < abs(best[2] - 0.5):
            best = (a, b, prob)
    return best

