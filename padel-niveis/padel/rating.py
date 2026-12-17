"""Sistema de rating para pares (padel), baseado em Glicko-1.

Cada jogador tem:
  - mu: força estimada (escala tipo Elo, ~1500 = nível médio M3)
  - rd: incerteza ("rating deviation"). Jogador novo = 200,
        jogador com muitos jogos ~40-60 (sabemos bem o nível dele).

Porque isto resolve o problema do "falso M3 com ego":
  um jogador novo tem rd alto, por isso cada resultado move o rating dele MUITO.
  Se diz que é M3 mas perde sistematicamente contra M3, em 4-6 jogos o rating
  cai para fora da banda M3 e o sistema deixa de o aceitar nesses jogos.
  Os jogadores estabelecidos (rd baixo) quase não são afetados por perder
  contra ele, por isso ele não "estraga" o rating dos outros.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

Q = math.log(10) / 400
RD_NEW = 200.0          # incerteza de um jogador novo (só sabemos o nível que declarou)
RD_VOUCHED = 150.0      # incerteza se um clube de confiança recomendou o nível
RD_MIN = 40.0           # nunca ficamos 100% certos
RD_CONFIRMED = 110.0    # abaixo disto o nível é considerado "confirmado"
# Inatividade: a incerteza volta a crescer (de 40 até 200 num ano parado)
RD_GROWTH_PER_DAY = math.sqrt((RD_NEW**2 - RD_MIN**2) / 365)


@dataclass
class Rating:
    mu: float
    rd: float

    @property
    def confirmed(self) -> bool:
        return self.rd <= RD_CONFIRMED

    @property
    def conservative(self) -> float:
        """Estimativa pessimista (limite inferior ~95%)."""
        return self.mu - 2 * self.rd


def _g(rd: float) -> float:
    return 1 / math.sqrt(1 + 3 * Q * Q * rd * rd / math.pi**2)


def expected(mu: float, opp_mu: float, opp_rd: float = 0.0) -> float:
    """Probabilidade de vitória de `mu` contra `opp_mu`."""
    return 1 / (1 + 10 ** (-_g(opp_rd) * (mu - opp_mu) / 400))


def team_rating(players: list[Rating]) -> Rating:
    mu = sum(p.mu for p in players) / len(players)
    rd = math.sqrt(sum(p.rd**2 for p in players) / len(players))
    return Rating(mu, rd)


def win_probability(team_a: list[Rating], team_b: list[Rating]) -> float:
    a, b = team_rating(team_a), team_rating(team_b)
    return expected(a.mu, b.mu, math.sqrt(a.rd**2 + b.rd**2))


def inflate_for_inactivity(r: Rating, days_inactive: float) -> Rating:
    if days_inactive <= 0:
        return r
    rd = math.sqrt(r.rd**2 + (RD_GROWTH_PER_DAY**2) * days_inactive)
    return Rating(r.mu, min(rd, RD_NEW))


# Cada JOGO (game) dentro de um encontro é tratado como uma "mini-partida".
# Diferença de 200 pontos = ~76% de ganhar o encontro, mas só ~58% de ganhar
# cada jogo, daí a escala maior.
GAME_SCALE = 1400.0
QG = math.log(10) / GAME_SCALE
# Os jogos de um encontro não são independentes (parceiro, dia, vento...),
# por isso cada jogo conta só como uma fração de observação independente.
GAME_WEIGHT = 1.0


def _g_games(rd: float) -> float:
    return 1 / math.sqrt(1 + 3 * QG * QG * rd * rd / math.pi**2)


def expected_game_share(mu: float, opp_mu: float, opp_rd: float = 0.0) -> float:
    """Percentagem esperada de jogos ganhos."""
    return 1 / (1 + 10 ** (-_g_games(opp_rd) * (mu - opp_mu) / GAME_SCALE))


def update_match(
    team_a: list[Rating],
    team_b: list[Rating],
    games_a: int,
    games_b: int,
) -> tuple[list[Rating], list[Rating]]:
    """Atualiza os 4 ratings após um encontro. Devolve (novos_a, novos_b).

    Usa os jogos ganhos e não só a vitória: 6-1 6-2 diz muito mais sobre o
    nível de cada equipa do que 7-6 6-7 10-8. Isto é o que permite apanhar
    rapidamente quem não é do nível que declarou.
    """
    n = (games_a + games_b) * GAME_WEIGHT
    if n <= 0:
        raise ValueError("Resultado sem jogos")

    def _update(team: list[Rating], opp: list[Rating], won: int) -> list[Rating]:
        mine, theirs = team_rating(team), team_rating(opp)
        g = _g_games(theirs.rd)
        e = expected_game_share(mine.mu, theirs.mu, theirs.rd)
        share = won / (games_a + games_b)
        d2 = 1 / (QG * QG * g * g * n * e * (1 - e))
        # Cada jogador só pesa 1/2 na força da equipa: o resultado diz
        # menos sobre cada um do que diria num jogo de singulares.
        w = 1 / len(team)
        out = []
        for p in team:
            # Cada jogador move-se em proporção à SUA incerteza:
            # novos mexem muito, veteranos mexem pouco.
            pre = 1 / (1 / p.rd**2 + w * w / d2)
            mu = p.mu + w * QG * pre * g * n * (share - e)
            out.append(Rating(mu, max(math.sqrt(pre), RD_MIN)))
        return out

    return _update(team_a, team_b, games_a), _update(team_b, team_a, games_b)
