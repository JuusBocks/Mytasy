import copy
import json
from datetime import datetime, timedelta, timezone
import unittest
from mytasy.analysis import Matchup, report
from mytasy.collector import market_players
from mytasy.injury import apply_observations
from mytasy.projection import fantasy_points, project, scoring_weights
from mytasy.trades import evaluate_trade
from mytasy.demo import NOW, SCORING, player, fixture

class ModelingTests(unittest.TestCase):
    def test_custom_scoring_and_nonstandard_rules(self):
        self.assertEqual(fantasy_points({"0": 8, "11": 2}, scoring_weights(SCORING)), 10)
        with self.assertRaises(ValueError):
            scoring_weights({**SCORING, "scoringType": "H2H_CATEGORY"})

    def test_minutes_change_is_informative_but_regressed(self):
        p = project(player(1, 2, 25, 25, late=(34, 32)), 2027, scoring_weights(SCORING))
        self.assertGreater(p.minutes, 25)
        self.assertLess(p.minutes, 34)
        self.assertEqual(p.recent_games, 3)
        self.assertGreater(p.breakout, 0)

    def test_no_game_player_does_not_block_slot_and_simulation_repeats(self):
        data = fixture()
        one = report(data, now=NOW, iterations=300)
        two = report(data, now=NOW, iterations=300)
        self.assertEqual(one["simulation"], two["simulation"])
        self.assertEqual(one["lineup"][0]["slots"], {"0": "Player 2"})
        self.assertEqual(one["lineup"][0]["saved_expected"], 0)
        self.assertEqual(one["lineup"][1]["slots"], {"0": "Player 1"})
        recommendation = one["recommendations"][0]
        self.assertEqual((recommendation["in"], recommendation["out"]), (5, 2))
        self.assertGreater(recommendation["win_probability_delta_pp"], 0)
        self.assertEqual(one["waiver_watch"], ["Player 6"])
        self.assertEqual(one["executed"], [])

    def test_market_simulation_keeps_already_rostered_future_player_once(self):
        data = fixture()
        data["settings"]["rosterSettings"]["lineupSlotCounts"]["12"] = 2
        data["daily_rosters"][50][10][5] = {"slot": 12, "locked": False}
        plans, slots = Matchup(data, NOW).daily_plan(50, 10, include=5, exclude=2)
        self.assertEqual(slots, {0: 5})
        self.assertEqual([pid for pid, _ in plans], [5])
        self.assertEqual(report(data, now=NOW, iterations=100)["executed"], [])

    def test_repeated_util_and_bench_are_not_injured_reserve(self):
        data = fixture()
        data["settings"]["rosterSettings"]["lineupSlotCounts"] = {"0": 1, "11": 2, "12": 1, "13": 1}
        for day in (49, 50):
            roster = data["daily_rosters"][day][10]
            roster[5] = {"slot": 11, "locked": False}
            roster[6] = {"slot": 11, "locked": False}
            roster[7] = {"slot": 13, "locked": False}
        data["market_ids"] = []
        m = Matchup(data, NOW)
        self.assertEqual(m.regular_capacity, 4)
        self.assertEqual(m.daily_plan(49, 10, optimize_slots=False)[1], {"11#1": 5, "11#2": 6})
        self.assertEqual(set(m.daily_plan(49, 10)[1].values()), {2, 5, 6})
        first = report(data, now=NOW, iterations=100)
        self.assertEqual(first["ir"], [{"player": "Player 7", "health": "OUT"}])
        self.assertEqual(set(first["lineup"][0]["slots"]), {"0", "11#1", "11#2"})
        self.assertIsInstance(json.dumps(first, allow_nan=False), str)
        self.assertFalse(any(x["kind"] == "activate_ir" and x["in"] == 2 for x in first["recommendations"]))
        data["daily_rosters"][49][10][7]["slot"] = 14
        with self.assertRaisesRegex(ValueError, "slots do not match"):
            Matchup(data, NOW)

    def test_future_lineup_allows_flex_bench_with_open_scoring_slot(self):
        data = fixture()
        data["daily_rosters"][50][20][3]["slot"] = 12
        m = Matchup(data, NOW)
        self.assertEqual(m.daily_plan(50, 20)[1], {0: 4})

    def test_waiver_limit_and_configured_protection(self):
        data = fixture()
        data["standings"][0]["transactions"]["matchupAcquisitionTotals"] = {"8": 1}
        r = report(data, now=NOW, iterations=200)
        self.assertEqual(r["acquisitions"]["remaining"], 0)
        self.assertEqual(r["decision"]["action"], "HOLD")
        self.assertEqual(r["recommendations"][0]["status"], "Watch")
        self.assertEqual(report(data, now=NOW, iterations=200, protected=[2])["recommendations"], [])

    def test_stale_or_partial_data_does_not_promote_action(self):
        data = fixture()
        r = report(data, now=NOW + timedelta(minutes=16), iterations=200)
        self.assertFalse(r["freshness"]["fresh"])
        self.assertIsNone(r["projected_totals_optimized"])
        self.assertFalse(r["recommendations"])
        data["market_complete"] = False
        self.assertFalse(report(data, now=NOW, iterations=200)["recommendations"])

    def test_injury_evidence_only_applies_to_its_scoring_date(self):
        data = fixture()
        data["schedule"][50][2] = copy.deepcopy(data["schedule"][49][2])
        data["schedule"][50][2][0].update(id=5002, start_ms=int((NOW + timedelta(days=1,hours=5)).timestamp()*1000))
        observation = {"player_id": 2, "season": 2027, "period": 49, "status": "OUT",
                       "published_at": NOW.isoformat(), "source": "https://official.nba.com/example"}
        m = Matchup(apply_observations(data, [observation], NOW), NOW)
        self.assertEqual(m.model_for(49,2).mean, 0)
        self.assertGreater(m.model_for(50,2).mean, 0)
        with self.assertRaises(ValueError):
            apply_observations(data, [{**observation, "source": "https://nba.com.example.org/path"}], NOW)

    def test_trade_preserves_capacity_and_is_advisory(self):
        data = fixture()
        result = evaluate_trade(data, [3], [2], now=NOW, iterations=200)
        self.assertFalse(result["executed"])
        with self.assertRaises(ValueError):
            evaluate_trade(data, [3, 4], [2], now=NOW, iterations=200)

    def test_market_pagination_rejects_repeated_pages(self):
        class Stub:
            def get(self, *args, **kwargs):
                p = {"id": 9, "fullName": "Example", "proTeamId": 1, "eligibleSlots": [0]}
                return {"players": [{"id": 9, "status": "FREEAGENT", "player": p}]}
        records, complete = market_players(Stub(), 49, page_size=1)
        self.assertEqual(list(records), [9])
        self.assertFalse(complete)
