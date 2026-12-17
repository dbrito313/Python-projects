"""Níveis (M1 = melhor ... M6 = iniciação) mapeados para bandas de rating.

As bandas são configuráveis. Para entrar num grupo o rating tem de estar
dentro da banda; para continuar a jogar lá há uma tolerância (histerese),
para ninguém andar a saltar de grupo por causa de um mau dia.
"""
from __future__ import annotations

from .rating import Rating

# nível -> (mínimo, máximo) de mu
LEVELS: dict[str, tuple[float, float]] = {
    "M6": (0, 1100),
    "M5": (1100, 1300),
    "M4": (1300, 1500),
    "M3": (1500, 1700),
    "M2": (1700, 1900),
    "M1": (1900, 4000),
}
TOLERANCE = 75.0  # margem para continuar no grupo depois de admitido
BENEFIT_OF_DOUBT = 0.5  # quantos "rd" de dúvida damos antes de tirar alguém do grupo


def normalize(level: str) -> str:
    level = level.strip().upper()
    if level not in LEVELS:
        raise ValueError(f"Nível desconhecido: {level}. Usa M1 a M6.")
    return level


def starting_mu(level: str) -> float:
    """Quem declara um nível começa no meio da banda, com incerteza alta.

    Um M3 verdadeiro fica por lá; um falso M3 cai para fora da banda
    nos primeiros jogos, porque o rating dele ainda se move muito.
    """
    lo, hi = LEVELS[normalize(level)]
    lo, hi = max(lo, 900), min(hi, 2100)
    return (lo + hi) / 2


def level_for(mu: float) -> str:
    for name, (lo, hi) in LEVELS.items():
        if lo <= mu < hi:
            return name
    return "M1" if mu >= 1900 else "M6"


def in_band(r: Rating, level: str, tolerance: float = 0.0) -> bool:
    lo, hi = LEVELS[normalize(level)]
    return lo - tolerance <= r.mu < hi + tolerance


def can_join(r: Rating, level: str) -> bool:
    """Admissão num grupo: estritamente dentro da banda."""
    return in_band(r, level)


def can_stay(r: Rating, level: str) -> bool:
    """Continuar a jogar no grupo.

    Só sai quem está fora da banda + tolerância COM CONFIANÇA: um jogador
    novo (incerteza alta) não sai por um mau dia; um jogador cujo nível
    já está bem medido sai assim que passa o limite.
    """
    lo, hi = LEVELS[normalize(level)]
    doubt = BENEFIT_OF_DOUBT * r.rd
    return lo - TOLERANCE <= r.mu + doubt and r.mu - doubt < hi + TOLERANCE
