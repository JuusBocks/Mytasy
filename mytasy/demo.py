"""Entirely synthetic example for local and CI checks."""

import copy
from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc)
SCORING = {"scoringType": "H2H_POINTS", "scoringItems": [
    {"statId": 0, "points": 2}, {"statId": 11, "points": -3}
]}


def player(pid, team, points, minutes, *, status="ACTIVE", pool="ONTEAM", late=None, eligible=(0, 1, 11, 12)):
    def sample(games, mpg, ppg, split):
        return {"seasonId": 2027, "statSourceId": 0, "statSplitTypeId": split,
                "scoringPeriodId": 0, "stats": {"40": games * mpg, "42": games, "0": games * ppg / 2}}
    rows = [sample(20, minutes, points, 0)]
    if late:
        rows += [sample(3, late[0], late[1], 1), sample(7, late[0], late[1], 2)]
    return {"id": pid, "name": f"Player {pid}", "nba_team": team, "eligibility": list(eligible),
            "health": status, "injured": False, "droppable": True, "pool_status": pool, "stats": rows}


def fixture():
    players = {1: player(1, 1, 32, 32), 2: player(2, 2, 20, 28),
               3: player(3, 3, 30, 30), 4: player(4, 4, 24, 28),
               5: player(5, 5, 35, 30, pool="FREEAGENT"),
               6: player(6, 6, 50, 35, pool="WAIVERS"),
               7: player(7, 5, 40, 30, status="OUT", pool="FREEAGENT")}
    def at(period, team):
        tip = NOW + timedelta(days=period - 49, hours=5)
        return [{"id": period * 100 + team, "start_ms": int(tip.timestamp()*1000),
                 "lockable": True, "official": False, "uncertain": False}]
    mine = {1: {"slot": 0,"locked": False}, 2: {"slot": 12,"locked": False}}
    opp = {3: {"slot": 0,"locked": False}, 4: {"slot": 12,"locked": False}}
    return {"schema": 1, "season": 2027, "league_id": 88, "team_id": 10, "league_timezone": "America/New_York",
            "source": "ESPN test fixture", "started_at": NOW.isoformat(), "retrieved_at": NOW.isoformat(),
            "current_period": 49, "matchup": 8, "matchup_end": 50, "season_end": 55, "regular_matchups": 19,
            "market_complete": True, "daily_gaps": [], "transaction_period": 49,
            "settings": {"scoringSettings": SCORING,
                         "rosterSettings": {"lineupSlotCounts": {"0": 1, "12": 1},
                                            "lineupLocktimeType": "INDIVIDUAL_GAME",
                                            "rosterLocktimeType": "FIRSTGAME_SCORINGPERIOD"},
                         "acquisitionSettings": {"matchupAcquisitionLimit": 1, "acquisitionLimit": -1}},
            "scores": {10: {"totalPointsLive": 20}, 20: {"totalPointsLive": 21}},
            "standings": [{"id": k, "name": str(k), "locked": False, "record": {"wins": 1, "losses": 0},
                           "transactions": {"matchupAcquisitionTotals": {}, "acquisitions": 2 if k == 10 else 8, "acquisitionBudgetSpent": 0}} for k in (10, 20)],
            "daily_rosters": {49: {10: copy.deepcopy(mine), 20: copy.deepcopy(opp)},
                              50: {10: copy.deepcopy(mine), 20: copy.deepcopy(opp)}},
            "schedule": {49: {t: at(49, t) for t in (2, 3, 5, 6)}, 50: {t: at(50, t) for t in (1, 4, 5, 6)}},
            "players": players, "market_ids": [5, 6, 7],
            "competitor_activity": {"events": [
                {"id": "fictional-transaction", "team_id": 20, "kind": "FREEAGENT",
                 "transaction_time": (NOW-timedelta(hours=1)).isoformat(), "time_basis": "proposedDate",
                 "period": 49, "adds": [3], "drops": [7]}],
                "returned_events": 1, "truncated": False, "incomplete_rows": 0,
                "queried_periods": list(range(43,50)), "missing_periods": [],
                "scope": "Fictional demo transactions; no real league or player data."}}
