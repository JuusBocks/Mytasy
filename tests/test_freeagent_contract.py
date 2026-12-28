"""Synthetic evidence only; no accounts, auth, POST or browser use."""
import unittest
from mytasy.freeagent_contract import preview
from mytasy.acquisition_cap import calculate_daily,remaining
class Contract(unittest.TestCase):
    def test_minimal_pair(self):
        result=preview(league_id=1,season=2027,team_id=2,period=20,add_player_id=3,drop_player_id=4)
        self.assertTrue(result["preview_only"])
        self.assertEqual(result["body"]["items"],[{"playerId":3,"type":"ADD","toTeamId":2},{"playerId":4,"type":"DROP","fromTeamId":2}])
        self.assertNotIn("bidAmount",result["body"]);self.assertNotIn("memberId",result["body"])
    def test_unsupported_proposal(self):
        config=dict(league_id=1,season=2027,team_id=2,period=20,add_player_id=3,drop_player_id=4)
        with self.assertRaises(ValueError):preview(**config,bid=1)
        with self.assertRaises(ValueError):preview(**{**config,"drop_player_id":3})
    def test_already_spent_today_but_not_tomorrow(self):
        cfg={"matchupAcquisitionLimit":1.0,"matchupLimitPerScoringPeriod":True,"acquisitionLimit":-1}
        counter={"matchupAcquisitionTotals":{"3":1},"acquisitions":1}
        tx={"teamId":2,"type":"FREEAGENT","id":"synthetic","status":"EXECUTED","scoringPeriodId":20,"items":[{"type":"ADD","playerId":3,"toTeamId":2}]}
        for day,want in [(20,0),(21,1)]:
            periods=list(range(20,day+1))
            daily=calculate_daily(rows=[tx],queried_periods=periods,matchup_periods=periods,
                           current_period=day,team_id=2,weekly_count=1)
            self.assertEqual(remaining(cfg,counter,3,daily)["remaining"],want)
    def test_unknown_history_never_zero(self):
        cfg={"matchupAcquisitionLimit":1.0,"matchupLimitPerScoringPeriod":True,"acquisitionLimit":-1}
        self.assertFalse(remaining(cfg,{"matchupAcquisitionTotals":{"3":1}},3,None)["limits_verified"])
