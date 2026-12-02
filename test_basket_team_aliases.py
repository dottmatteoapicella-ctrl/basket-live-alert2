import ast
from collections import Counter
from datetime import datetime, timedelta, timezone
import basket_moviodds
import json
import math
import re
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import Mock

tree = ast.parse(Path(__file__).with_name("basket_alert.py").read_text(encoding="utf-8"))
functions = {
    "team_key", "current_quarter", "supported_odds_sports", "valid_favorite_prices",
    "normalize", "diagnose_missing_odds", "recovery_dates", "parse_time",
    "store_hoops_games", "find_prematch_favorite",
}
constants = {"TEAM_ALIASES", "HOOPS_LEAGUES", "HOOPS_BOOKMAKERS", "MAX_START_DIFFERENCE_HOURS"}
nodes = [
    node for node in tree.body
    if (isinstance(node, ast.FunctionDef) and node.name in functions)
    or (isinstance(node, ast.Assign) and any(
        isinstance(target, ast.Name) and target.id in constants for target in node.targets
    ))
]
scope = {
    "basket_moviodds": basket_moviodds, "math": math, "re": re, "unicodedata": unicodedata,
    "Counter": Counter, "json": json, "datetime": datetime, "timedelta": timedelta,
    "timezone": timezone, "save_state": Mock(),
    "ODDS_SPORTS": ("basketball_nba", "basketball_ncaab", "basketball_wncaab"),
}
exec(compile(ast.Module(body=nodes, type_ignores=[]), "<team_key>", "exec"), scope)
team_key = scope["team_key"]

class TeamAliasesTest(unittest.TestCase):
    def test_verified_pair(self):
        self.assertEqual(team_key("Besiktas"), team_key("Beşiktaş J.K."))
        self.assertEqual(team_key("Paris"), team_key("Paris Basketball"))

    def test_euroleague_variants(self):
        self.assertEqual(team_key("Bayern"), team_key("FC Bayern München"))
        self.assertEqual(team_key("Crvena Zvezda Meridianbet"), team_key("Red Star Belgrade"))
        self.assertEqual(team_key("Virtus Bologna"), team_key("Virtus Segafredo Bologna"))

    def test_womens_labels(self):
        self.assertEqual(team_key("Panathinaikos W"), team_key("Panathinaikos Women"))
        self.assertNotEqual(team_key("Panathinaikos W"), team_key("Panathinaikos"))

    def test_distinct_teams(self):
        self.assertNotEqual(team_key("Besiktas"), team_key("Besiktas Women"))
        self.assertNotEqual(team_key("Paris"), team_key("Paris 2"))

class CoverageTest(unittest.TestCase):
    def test_extra_and_gender(self):
        supported = scope["supported_odds_sports"]
        state = {"odds_extra": ["basketball_eurocup", "basketball_italy_lega_basket"]}
        self.assertIn("basketball_eurocup", supported("Europe: Eurocup", state))
        self.assertEqual(supported("Europe: Eurocup Women", state), {"hoops_eurocup_women"})
        self.assertNotIn("basketball_italy_lega_basket", supported("Italy: Serie A2", state))
        self.assertNotIn("basketball_nba", supported("USA: NBA G League", state))
        self.assertEqual(team_key("SL Benfica Women"), team_key("Benfica W"))
        self.assertEqual(team_key("ZKK Student Niš Women"), team_key("Student Nis W"))
        self.assertNotEqual(team_key("Benfica"), team_key("Benfica W"))

    def test_cached_rotated_league(self):
        supported = scope["supported_odds_sports"]
        state = {"odds_extra": [], "odds_games": {"event": {"sport": "basketball_eurocup"}}}
        self.assertIn("basketball_eurocup", supported("Europe: Eurocup", state))
        self.assertNotIn("basketball_eurocup", supported("Europe: Eurocup Women", state))

    def test_fiba_tauihi_candidates(self):
        supported = scope["supported_odds_sports"]
        state = {"odds_extra": ["basketball_fiba_world_cup_qualifiers", "basketball_new_zealand_tauihi"]}
        self.assertIn("basketball_fiba_world_cup_qualifiers", supported("Australasia: World Cup - Qualification - Second Round", state))
        self.assertNotIn("basketball_fiba_world_cup_qualifiers", supported("World Cup", state))
        self.assertIn("basketball_new_zealand_tauihi", supported("New Zealand: Tauihi Women", state))
        self.assertNotIn("basketball_new_zealand_tauihi", supported("New Zealand: NBL", state))

class ProviderDiagnosticsTest(unittest.TestCase):
    def test_moviodds_only_coverage(self):
        diagnose = scope["diagnose_missing_odds"]
        match = {"league_name": "Turkey: Tb2l"}
        state = {"odds_games": {}, "moviodds_games": {"x": {"league": "turkiyetb2l"}}}
        self.assertEqual(diagnose(match, state)["reason"], "moviodds_quote_presenti_ma_matching_non_valido")
        state["moviodds_games"] = {}
        self.assertEqual(diagnose(match, state)["reason"], "campionato_non_coperto_dalle_quote_configurate")

class HoopsOddsTest(unittest.TestCase):
    def test_full_game_and_legacy_quotes_reach_favorite_matching(self):
        now = datetime(2026, 12, 2, 20, tzinfo=timezone.utc)
        start = (now + timedelta(hours=1)).isoformat()
        captured = (now - timedelta(minutes=5)).isoformat()
        prices = {"home": 1.5, "away": 2.5}
        game = {
            "game_id": 1, "competition": "Europe - Eurocup Women",
            "home": "Benfica Women", "away": "Panathinaikos Women", "start_time": start,
        }
        match = {
            "start_at": start, "league_name": "Europe: Eurocup Women",
            "home_team": {"name": "Panathinaikos W"}, "away_team": {"name": "SL Benfica W"},
        }
        for book, provider, periods in (
            ("betway", {"captured_at": captured}, {"ft": {"betway": {"moneyline": prices}}}),
            ("pinnacle", {"captured_at": captured, "moneyline": prices}, {}),
        ):
            with self.subTest(book=book):
                state = {"odds_games": {}}
                row = dict(game, providers={book: provider}, periods=periods)
                scope["store_hoops_games"](state, now, row["competition"], "hoops_eurocup_women", [row])
                self.assertEqual(state["odds_games"]["hoops:1"]["bookmaker"], book)
                self.assertEqual(scope["find_prematch_favorite"](match, state), {
                    "favorite": "away", "prices": {"home": 2.5, "away": 1.5}, "source": "hoopsapi",
                })

    def test_rejects_late_unverified_and_quarter_only_odds(self):
        now = datetime(2026, 12, 2, 20, tzinfo=timezone.utc)
        start = (now + timedelta(hours=1)).isoformat()
        market = {"moneyline": {"home": 1.5, "away": 2.5}}
        for timestamp, period in ((start, "ft"), (None, "ft"), (now.isoformat(), "q4")):
            with self.subTest(timestamp=timestamp, period=period):
                row = {
                    "competition": "NBA", "home": "Boston Celtics", "away": "Chicago Bulls",
                    "start_time": start, "providers": {"betway": {"captured_at": timestamp}},
                    "periods": {period: {"betway": market}},
                }
                state = {"odds_games": {}}
                scope["store_hoops_games"](state, now, "NBA", "hoops_nba", [row])
                self.assertEqual(state["odds_games"], {})


class FavoriteMatchingTest(unittest.TestCase):
    def test_all_equally_ranked_candidates_must_agree(self):
        fixture = {
            "home": "Boston Celtics", "away": "Chicago Bulls",
            "start": "2026-12-03T01:00:00Z", "captured_at": "2026-12-03T00:00:00Z",
        }
        match = {
            "league_name": "USA: NBA", "start_at": fixture["start"],
            "home_team": {"name": fixture["home"]}, "away_team": {"name": fixture["away"]},
        }
        a = dict(fixture, sport="basketball_nba", favorite="home", prices={"home": 1.8, "away": 2.1})
        b = dict(fixture, sport="hoops_nba", favorite="away", prices={"home": 2.1, "away": 1.8})
        find = scope["find_prematch_favorite"]
        self.assertEqual(find(match, {"odds_games": {"one": a, "two": a}})["favorite"], "home")
        self.assertIsNone(find(match, {"odds_games": {"one": a, "two": a, "three": b}}))


class RecoveryDatesTest(unittest.TestCase):
    def test_midnight_and_legacy(self):
        parse = lambda value: datetime.fromisoformat(value) if value else None
        rows = [{"match_start": "2026-11-26T23:30:00+00:00", "created_at": "2026-11-27T00:10:00+00:00"},
                {"created_at": "2026-11-27T01:00:00+00:00"}]
        self.assertEqual(scope["recovery_dates"](rows, parse), ["2026-11-26", "2026-11-27"])

class QuarterTest(unittest.TestCase):
    def test_explicit_quarters(self):
        q = scope["current_quarter"]
        self.assertEqual(q({"live": {"quarter": 3}}), 3)
        self.assertEqual(q({"current_period": "Quarter 2"}), 2)
        self.assertEqual(q({"status_code": "Q4"}), 4)
        self.assertIsNone(q({"status": "Live"}))
        self.assertIsNone(q({"status": "Halftime"}))
        self.assertIsNone(q({"status": "OT"}))
        self.assertEqual(q({"live": {"period": {"name": "Period 3"}}}), 3)
        self.assertIsNone(q({"live": {"quarter": 3}, "status_code": "Q4"}))
        self.assertIsNone(q({"live": {"quarter": 2}, "status": "Halftime"}))
        for status in ("Intermission", "OT2", "2nd overtime"):
            self.assertIsNone(q({"live": {"period": "4"}, "status": status}))

class FavoritePricesTest(unittest.TestCase):
    def test_valid(self):
        valid = scope["valid_favorite_prices"]
        self.assertTrue(valid("home", {"home": 1.4, "away": 3.2}))
        self.assertTrue(valid("away", {"home": 3.2, "away": 1.4}))
    def test_invalid(self):
        valid = scope["valid_favorite_prices"]
        for prices in (None, {}, {"home": 1, "away": 2}, {"home": 2, "away": 2}, {"home": float("nan"), "away": 2}, {"home": 3, "away": 2}):
            self.assertFalse(valid("home", prices))

if __name__ == "__main__":
    unittest.main()
