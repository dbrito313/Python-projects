import unittest
from datetime import datetime, timedelta

from padel import levels
from padel.bot import Bot
from padel.matchmaking import best_pairing
from padel.rating import RD_NEW, Rating, update_match
from padel.service import Padel, PadelError, parse_sets

NOW = datetime(2026, 3, 1, 19, 0)


def veteran(padel: Padel, phone: str, mu: float, groups=("M3",)):
    padel.register(phone, phone, "M3")
    padel.db.execute("UPDATE players SET mu = ?, rd = 50, games_played = 30 WHERE phone = ?",
                     (mu, phone))
    for g in groups:
        padel.request_join(phone, g, NOW)


class RatingTests(unittest.TestCase):
    def test_winners_gain_losers_lose(self):
        a = [Rating(1600, 60), Rating(1600, 60)]
        b = [Rating(1600, 60), Rating(1600, 60)]
        new_a, new_b = update_match(a, b, 12, 5)
        self.assertTrue(all(r.mu > 1600 for r in new_a))
        self.assertTrue(all(r.mu < 1600 for r in new_b))

    def test_new_player_moves_much_more_than_veteran(self):
        new, vet = Rating(1600, RD_NEW), Rating(1600, 50)
        (n2, v2), _ = update_match([new, vet], [Rating(1600, 50)] * 2, 3, 12)
        self.assertGreater(1600 - n2.mu, 5 * (1600 - v2.mu))

    def test_bigger_margin_moves_more(self):
        team = [Rating(1600, 100)] * 2
        close, _ = update_match(team, team, 13, 11)
        rout, _ = update_match(team, team, 12, 1)
        self.assertGreater(rout[0].mu, close[0].mu)

    def test_uncertainty_shrinks_with_games(self):
        (r, _), _ = update_match([Rating(1600, RD_NEW), Rating(1600, 50)],
                                 [Rating(1600, 50)] * 2, 12, 10)
        self.assertLess(r.rd, RD_NEW)


class MatchmakingTests(unittest.TestCase):
    def test_strongest_plays_with_weakest(self):
        players = {"a": Rating(1700, 50), "b": Rating(1650, 50),
                   "c": Rating(1520, 50), "d": Rating(1500, 50)}
        team_a, team_b, prob = best_pairing(players)
        self.assertIn(sorted(team_a), (["a", "d"], ["b", "c"]))
        self.assertAlmostEqual(prob, 0.5, delta=0.05)


class LevelTests(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(levels.level_for(1600), "M3")
        self.assertEqual(levels.level_for(1200), "M5")
        self.assertEqual(levels.starting_mu("M3"), 1600)

    def test_bad_day_does_not_remove_new_player(self):
        # novo jogador com incerteza alta, ligeiramente abaixo do limite
        self.assertTrue(levels.can_stay(Rating(1400, 200), "M3"))
        # o mesmo rating, mas já bem medido -> sai
        self.assertFalse(levels.can_stay(Rating(1380, 50), "M3"))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.p = Padel()
        self.club = self.p.create_club("Clube", "admin")
        self.p.create_group("C-M3", self.club, "M3", "https://chat.whatsapp.com/x")
        self.p.create_group("C-M4", self.club, "M4")
        self.p.create_group("C-M5", self.club, "M5")

    def full_game(self):
        for ph, mu in [("a", 1680), ("b", 1640), ("c", 1560), ("d", 1520)]:
            veteran(self.p, ph, mu, ("C-M3",))
        gid = self.p.create_game("admin", "C-M3", NOW)
        out = []
        for ph in "abcd":
            out = self.p.sign_up(ph, gid, NOW)
        return gid, out

    def test_cannot_join_group_of_other_level(self):
        veteran(self.p, "weak", 1250, ())
        with self.assertRaises(PadelError):
            self.p.request_join("weak", "C-M3", NOW)
        self.assertIn("C-M5", self.p.request_join("weak", "C-M5", NOW))

    def test_club_member_without_level_cannot_sign_up(self):
        # o clube pôs alguém no grupo de WhatsApp, mas ele não é membro no bot
        self.p.register("intruso", "Intruso", "M5")
        gid = self.p.create_game("admin", "C-M3", NOW)
        with self.assertRaises(PadelError):
            self.p.sign_up("intruso", gid, NOW)

    def test_only_admin_of_club_creates_games(self):
        other = self.p.create_club("Outro", "admin2")
        self.p.create_group("O-M3", other, "M3")
        with self.assertRaises(PadelError):
            self.p.create_game("admin", "O-M3", NOW)
        with self.assertRaises(PadelError):
            self.p.create_game("random", "C-M3", NOW)

    def test_full_game_forms_balanced_teams_and_notifies_all(self):
        gid, out = self.full_game()
        self.assertEqual({to for to, _ in out}, set("abcd"))
        team_a, team_b = self.p._teams(self.p._game(gid))
        self.assertIn(sorted(team_a), (["a", "d"], ["b", "c"]))

    def test_max_one_provisional_per_game(self):
        veteran(self.p, "v", 1600, ("C-M3",))
        for ph in ("n1", "n2"):
            self.p.register(ph, ph, "M3")
            self.p.request_join(ph, "C-M3", NOW)
        gid = self.p.create_game("admin", "C-M3", NOW)
        self.p.sign_up("v", gid, NOW)
        self.p.sign_up("n1", gid, NOW)
        with self.assertRaises(PadelError):
            self.p.sign_up("n2", gid, NOW)

    def test_result_needs_opponent_confirmation(self):
        gid, _ = self.full_game()
        team_a, team_b = self.p._teams(self.p._game(gid))
        before = self.p.get_player(team_a[0]).rating.mu
        self.p.report(team_a[0], gid, [(6, 2), (6, 3)], NOW)
        with self.assertRaises(PadelError):  # o parceiro não pode confirmar
            self.p.confirm(team_a[1], gid, NOW)
        self.assertEqual(self.p.get_player(team_a[0]).rating.mu, before)
        self.p.confirm(team_b[0], gid, NOW)
        self.assertGreater(self.p.get_player(team_a[0]).rating.mu, before)

    def test_report_from_losing_side_is_mirrored(self):
        gid, _ = self.full_game()
        team_a, team_b = self.p._teams(self.p._game(gid))
        before = self.p.get_player(team_a[0]).rating.mu
        self.p.report(team_b[0], gid, [(2, 6), (3, 6)], NOW)  # B perdeu
        self.p.confirm(team_a[0], gid, NOW)
        self.assertGreater(self.p.get_player(team_a[0]).rating.mu, before)

    def test_dispute_then_auto_confirm(self):
        gid, _ = self.full_game()
        team_a, team_b = self.p._teams(self.p._game(gid))
        self.p.report(team_a[0], gid, [(6, 0), (6, 0)], NOW)
        out = self.p.dispute(team_b[0], gid)
        self.assertIn("admin", [to for to, _ in out])
        self.p.report(team_a[0], gid, [(6, 4), (7, 5)], NOW)
        self.assertEqual(self.p.auto_confirm(NOW + timedelta(hours=1)), [])
        self.assertTrue(self.p.auto_confirm(NOW + timedelta(hours=25)))
        self.assertEqual(self.p._game(gid)["status"], "done")

    def test_level_cannot_be_changed_after_playing(self):
        gid, _ = self.full_game()
        team_a, team_b = self.p._teams(self.p._game(gid))
        self.p.report(team_a[0], gid, [(6, 4), (6, 4)], NOW)
        self.p.confirm(team_b[0], gid, NOW)
        with self.assertRaises(PadelError):
            self.p.register("a", "a", "M1")

    def test_fake_m3_gets_removed(self):
        for i, mu in enumerate([1690, 1680, 1670, 1660, 1650, 1640, 1630]):
            veteran(self.p, f"v{i}", mu, ("C-M3",))
        self.p.register("ego", "Ego", "M3")
        self.p.request_join("ego", "C-M3", NOW)
        now = NOW
        for day in range(20):
            if not self.p._is_member("ego", "C-M3"):
                break
            now += timedelta(days=1)
            gid = self.p.create_game("admin", "C-M3", now)
            self.p.sign_up("ego", gid, now)
            for i in range(3):
                self.p.sign_up(f"v{(day + i) % 7}", gid, now)
            team_a, team_b = self.p._teams(self.p._game(gid))
            ego_team, other = (team_a, team_b) if "ego" in team_a else (team_b, team_a)
            partner = [x for x in ego_team if x != "ego"][0]
            self.p.report(partner, gid, [(2, 6), (3, 6)], now)  # a equipa do ego perde
            out = self.p.confirm(other[0], gid, now)
        self.assertFalse(self.p._is_member("ego", "C-M3"))
        self.assertLess(day, 8)
        # o admin foi avisado para o tirar do grupo de WhatsApp
        self.assertTrue(any(to == "admin" and "Ego" in msg for to, msg in out))

    def test_club_that_inflates_levels_loses_vouching(self):
        for i in range(6):
            self.p.register(f"n{i}", f"n{i}", "M5")
            self.p.vouch("admin", f"n{i}", "M3")
            # depois de muitos jogos ficou claro que era M5
            self.p.db.execute("UPDATE players SET mu = 1200, rd = 50 WHERE phone = ?", (f"n{i}",))
            self.p._resolve_vouch(f"n{i}", Rating(1200, 50))
        self.assertFalse(self.p.club_is_trusted(self.club))
        self.p.register("x", "x", "M5")
        msg = self.p.vouch("admin", "x", "M3")
        self.assertIn("suspensas", msg)
        self.assertEqual(levels.level_for(self.p.get_player("x").rating.mu), "M5")


class BotTests(unittest.TestCase):
    def test_conversation(self):
        p = Padel()
        club = p.create_club("Clube", "admin")
        p.create_group("C-M3", club, "M3", "https://chat.whatsapp.com/x")
        bot = Bot(p)
        self.assertIn("Bem-vindo", bot.handle("911", "registar Ana Silva M3", NOW)[0][1])
        self.assertIn("chat.whatsapp.com", bot.handle("911", "ENTRAR c-m3", NOW)[0][1])
        self.assertIn("criado", bot.handle("admin", "NOVOJOGO C-M3 2026-03-02 19:00 Campo 2", NOW)[0][1])
        self.assertIn("#1", bot.handle("911", "JOGOS", NOW)[0][1])
        self.assertIn("1/4", bot.handle("911", "JOGAR 1", NOW)[0][1])
        self.assertIn("⚠️", bot.handle("911", "JOGAR 1", NOW)[0][1])
        self.assertIn("Não percebi", bot.handle("911", "JOGAR abc", NOW)[0][1])
        self.assertIn("M3", bot.handle("911", "NIVEL", NOW)[0][1])

    def test_parse_sets(self):
        self.assertEqual(parse_sets("6-3 4-6 10-8"), [(6, 3), (4, 6), (10, 8)])
        with self.assertRaises(PadelError):
            parse_sets("6:3")


if __name__ == "__main__":
    unittest.main()
