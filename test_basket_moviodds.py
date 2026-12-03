import unittest
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import basket_moviodds as m
def parse(x): return datetime.fromisoformat(x) if x else None
def key(x): return ''.join(c for c in (x or '').lower() if c.isalnum())
class TestMovi(unittest.TestCase):
    def test_collection_and_matching(self):
        now=datetime(2026,11,27,12,tzinfo=timezone.utc)
        start=(now+timedelta(hours=1)).isoformat()
        row=dict(id=1,league="Greece Elite League",home="AS Anagennisi Petralonon",away="Kronos Ag.Dimitriou",in_play=False,kickoff_utc=start,polled_at=now.isoformat())
        row["quotes"]=[dict(group_name="Game",line="To Win",side=n,odds_dec=p,ts=now.isoformat()) for n,p in [(row["home"],1.5),(row["away"],2.5)]]
        records=m.collect({"matches":[row]},now,parse,key)
        self.assertEqual(len(records),1)
        match=dict(league_name="Greece: Elite League",start_at=start,home_team={"name":"Kronos Agiou Dimitriou"},away_team={"name":"Anagennisi"})
        state={"moviodds_games":records}
        self.assertEqual(m.favorite(match,state,parse,key)["favorite"],"away")
        state["moviodds_games"]["2"]=records["1"]
        self.assertIsNone(m.favorite(match,state,parse,key))
        for change in ({"in_play":True},{"league":"Ebasketball"},{"polled_at":(now-timedelta(hours=1)).isoformat()}):
            self.assertFalse(m.collect({"matches":[dict(row,**change)]},now,parse,key))
    @patch("basket_moviodds.requests.get")
    def test_disabled_and_spacing(self,get):
        now=datetime(2026,11,28,0,10,tzinfo=timezone.utc)
        state={"moviodds_last":(now-timedelta(hours=1)).isoformat()}
        m.refresh(state,now,parse,key,"key",False,lambda s:None)
        m.refresh(state,now,parse,key,"key",True,lambda s:None)
        get.assert_not_called()


class TestLiveOdds(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 3, 3, tzinfo=timezone.utc)
        start = (self.now - timedelta(hours=1)).isoformat()
        self.match = dict(league_name="USA: NBA", start_at=start,
                          home_team={"name": "Boston Celtics"}, away_team={"name": "Detroit Pistons"})
        self.row = dict(league="NBA", kickoff_utc=start, in_play=True, home="DET Pistons",
                        away="BOS Celtics", score="80-71", group_status={
                            "112": {"polled_at": self.now.isoformat(), "stale": False},
                        })
        self.row["quotes"] = [
            dict(group_id="112", group_name="Game", line="To Win", phase="inplay", side=side, odds_dec=price)
            for side, price in (("DET Pistons", 1.55), ("BOS Celtics", 2.6))
        ]

    def price(self, rows):
        return m.live_price({"matches": rows}, self.match, (71, 80), "away", self.now, parse, key, key)

    def test_exact_live_market_with_reversed_sides(self):
        self.assertEqual(self.price([self.row]), (1.55, self.now))

    def test_missing_ambiguous_stale_or_suspended_market_is_unavailable(self):
        self.assertIsNone(self.price([self.row, self.row]))
        for field, value in (("score", "71-80"), ("league", "NBA Summer League"),
                             ("group_status", {"112": {"polled_at": (self.now - timedelta(seconds=91)).isoformat()}})):
            with self.subTest(field=field):
                self.assertIsNone(self.price([dict(self.row, **{field: value})]))
        for change in ({"suspended": True}, {"phase": "prematch"}, {"line": "Line"}):
            with self.subTest(change=change):
                row = deepcopy(self.row)
                row["quotes"][0].update(change)
                self.assertIsNone(self.price([row]))

    @patch("basket_moviodds.requests.get")
    def test_live_budget_reserves_separately_and_stops_on_rate_limit(self, get):
        state = {"moviodds_budget": {"day": self.now.date().isoformat(), "requests": 8, "live_requests": 7}}
        get.return_value.status_code = 429
        self.assertEqual(m.fetch_live_board(state, self.now, "test", True, lambda _: None), {})
        self.assertEqual(m.fetch_live_board(state, self.now, "test", True, lambda _: None), {})
        get.assert_called_once()
        self.assertEqual(state["moviodds_budget"]["requests"], 8)
        self.assertEqual(state["moviodds_budget"]["live_requests"], 8)
        self.assertTrue(state["moviodds_budget"]["blocked"])
