from datetime import timedelta
import copy
from pathlib import Path
import tempfile
import unittest
import json

from mytasy.demo import fixture, NOW
from mytasy.analysis import report
from mytasy.competitors import compact_transactions, collect_peer_players


def txn(eid,days=0,kind="FREEAGENT",status="EXECUTED",period=49):
    return {"id":eid,"type":kind,"status":status,"teamId":20,"scoringPeriodId":period,
            "proposedDate":int((NOW-timedelta(days=days,hours=1)).timestamp()*1000),
            "items":[{"type":"ADD","playerId":5},{"type":"DROP","playerId":4}],
            "memberName":"not for report"}

class Competitors(unittest.TestCase):
    def test_real_shape_weekly_dedup_and_no_unexecuted_or_future(self):
        rows=[txn("a"),txn("a"),txn("b",5,"WAIVER"),txn("old",8),
              txn("future",-1),txn("pending",status="PENDING"),txn("trade",kind="TRADE"),
              txn("lineup",kind="FUTURE_ROSTER"),txn("3",2,period=51)]
        result=compact_transactions(rows,49,NOW)
        self.assertEqual({r["id"] for r in result["events"]},{"a","b","3"})
        self.assertEqual(result["returned_events"],3)
        self.assertNotIn("memberName",json.dumps(result));self.assertNotIn("not for report",json.dumps(result))
        self.assertEqual(result["events"][0]["time_basis"],"proposedDate")
    def test_process_timestamp_precedes_proposal(self):
        row=txn("a",9);row["processDate"]=int((NOW-timedelta(hours=1)).timestamp()*1000)
        self.assertEqual(compact_transactions([row],49,NOW)["events"][0]["time_basis"],"processDate")
    def test_no_transaction_id_never_guesses(self):
        r=txn("a");r.pop("id")
        result=compact_transactions([r],49,NOW);self.assertEqual(result["events"],[])
        self.assertEqual(result["incomplete_rows"],1)
    def test_cap_and_coverage(self):
        result=compact_transactions([txn(str(i)) for i in range(24)],49,NOW)
        self.assertEqual(len(result["events"]),20);self.assertTrue(result["truncated"])
    def test_projection_additive_does_not_change_optimizer(self):
        data=fixture()
        before=report(data,now=NOW,iterations=100)
        data["competitor_activity"]=compact_transactions([txn("a")],49,NOW)
        after=report(data,now=NOW,iterations=100)
        activity=after.pop("competitor_activity");before.pop("competitor_activity")
        self.assertEqual(before,after)
        self.assertEqual(len(activity["recent_peer_moves"]),1)
        move=activity["recent_peer_moves"][0];self.assertTrue(move["current_opponent"])
        self.assertIn("projected_ppg",move["adds"][0]);self.assertIn("possible_motives",move)
        self.assertIn("never retroactive proof",activity["source"])
    def test_unknown_player_is_explicit_not_invented(self):
        data=fixture();r=txn("a");r["items"][0]["playerId"]=999
        data["competitor_activity"]=compact_transactions([r],49,NOW)
        out=report(data,now=NOW,iterations=100)["competitor_activity"]["recent_peer_moves"][0]
        self.assertEqual(out["adds"][0]["id"],999);self.assertNotIn("projected_ppg",out["adds"][0])
    def test_missing_feed_counts_preserved(self):
        data=fixture();data.pop("competitor_activity",None);data["standings"][0]["transactions"]["acquisitions"]=5
        out=report(data,now=NOW,iterations=100)["competitor_activity"]
        self.assertEqual(out["status"],"Unavailable")
        self.assertEqual(out["own"]["season_adds"],5)
    def test_only_involved_current_league_players(self):
        rows=compact_transactions([txn("a")],49,NOW)
        base={"teams":[{"roster":{"entries":[{"playerId":p,"playerPoolEntry":{"player":{"id":p}}} for p in (5,6,7)]}}]}
        players=collect_peer_players(base,rows,lambda p,state:p)
        self.assertEqual(set(players),{5})
    def test_additional_history_bounded_and_validated(self):
        from mytasy.collector import peer_history
        from datetime import datetime,timezone
        class ESPN:
            def __init__(self):self.calls=[]
            def get(self,views,period,advisory):
                self.calls.append((views,period,advisory))
                return {"id":88 if period!=47 else 111,"seasonId":2027,"transactions":[]}
        api=ESPN();r,_=peer_history(api,2027,88,49,datetime.now(timezone.utc),{"teams":[]},[],[49])
        self.assertEqual(len(api.calls),6)
        self.assertEqual([x[1] for x in api.calls],[48,47,46,45,44,43])
        self.assertTrue(all(x[2] for x in api.calls))
        self.assertEqual(r["missing_periods"],[47])
    def test_additional_history_timeout_gives_partial_not_core_failure(self):
        from mytasy.collector import peer_history
        from datetime import datetime, timezone
        class ESPN:
            def get(self,*args,**kwargs):raise TimeoutError
        r,p=peer_history(ESPN(),2027,88,49,datetime.now(timezone.utc),{"teams":[]},[],[49])
        self.assertEqual(r["queried_periods"],[49]);self.assertEqual(len(r["missing_periods"]),6)
        self.assertEqual(p,{})
    def test_optional_history_skips_if_core_consumed_budget(self):
        from mytasy.collector import peer_history
        from datetime import datetime,timezone
        class ESPN:
            def get(self,*args,**kwargs):raise AssertionError("must not call")
        r,p=peer_history(ESPN(),2027,88,49,datetime.now(timezone.utc)-timedelta(seconds=106),{"teams":[]},[],[49])
        self.assertEqual(r["queried_periods"],[49]);self.assertEqual(len(r["missing_periods"]),6)
