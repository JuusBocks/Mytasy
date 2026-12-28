"""Read-only ESPN collector. Run locally on a trusted scheduler."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from urllib.request import HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ESPN:
    def __init__(self, season, league, cookie):
        host = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons"
        self.season_url = f"{host}/{season}"
        self.league_url = f"{self.season_url}/segments/0/leagues/{league}"
        self.cookie = cookie
        self.opener = build_opener(NoRedirect)
        self.cache = {}
        self.next_request = 0.0
        self.failed = 0

    def get(self, views, *, season_level=False, period=None, matchup=None, filters=None, advisory=False):
        url = self.season_url if season_level else self.league_url
        params = [("view", view) for view in views]
        if period is not None:
            params.append(("scoringPeriodId", period))
        if matchup is not None:
            params.append(("matchupPeriodId", matchup))
        url += "?" + urlencode(params)
        filter_json = json.dumps(filters, sort_keys=True) if filters else ""
        key = url, filter_json
        if key in self.cache:
            return self.cache[key]
        if self.failed >= 3:
            raise RuntimeError("ESPN read circuit open")
        headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0",
                   "Cache-Control": "no-cache, no-store"}
        if not season_level:
            headers["Cookie"] = self.cookie
        if filter_json:
            headers["X-Fantasy-Filter"] = filter_json
        # Optional competitor-only probes must not retry or alter the main collector's circuit.
        if advisory:
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + 0.15
            req = Request(url, headers=headers)
            with self.opener.open(req, timeout=3) as result:
                data = json.load(result)
            if not isinstance(data, dict):
                raise ValueError("Unexpected ESPN advisory response")
            self.cache[key] = data
            return data
        for attempt in range(3):
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + 0.15
            try:
                req = Request(url, headers=headers)
                with self.opener.open(req, timeout=12) as result:
                    data = json.load(result)
                if not isinstance(data, dict):
                    raise ValueError("Unexpected ESPN response")
                self.failed = 0
                self.cache[key] = data
                return data
            except HTTPError as err:
                if err.code in (401, 403):
                    self.failed = 3
                    raise
                if err.code not in (429, 500, 502, 503, 504):
                    raise
                delay = err.headers.get("Retry-After", "")
                if delay.isdecimal() and int(delay) > 30:
                    self.failed = 3
                    raise
            except (TimeoutError, URLError):
                delay = ""
            self.failed += 1
            if attempt == 2 or self.failed >= 3:
                raise RuntimeError("ESPN read unavailable after retries")
            time.sleep(max(2 ** attempt, int(delay) if delay.isdecimal() else 0))
        raise AssertionError("Unreachable retry state")


def player_record(player, state=None):
    return {
        "id": int(player["id"]), "name": player["fullName"],
        "nba_team": int(player["proTeamId"]), "eligibility": player["eligibleSlots"],
        "health": player.get("injuryStatus"), "injured": player.get("injured"),
        "droppable": player.get("droppable") is True, "pool_status": state,
        "stats": [{k: v for k, v in row.items() if k in {
            "seasonId", "statSourceId", "statSplitTypeId", "scoringPeriodId",
            "appliedAverage", "appliedTotal", "stats",
        }} for row in player.get("stats", []) if row.get("statSourceId") == 0],
    }


def market_players(espn, day, page_size=100):
    ids = set()
    records = {}
    for offset in range(0, 2000, page_size):
        filters = {"players": {
            "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
            "limit": page_size, "offset": offset,
            "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
        }}
        page = espn.get(["kona_player_info"], period=day, filters=filters)["players"]
        page_ids = {int(entry["id"]) for entry in page}
        if len(page_ids) != len(page) or ids.intersection(page_ids):
            return records, False
        ids.update(page_ids)
        for entry in page:
            player = player_record(entry["player"], entry["status"])
            records[player["id"]] = player
        if len(page) < page_size:
            return records, True
    return records, False


def roster_for(league, team_ids, players):
    rosters = {}
    for team in league["teams"]:
        if team["id"] not in team_ids:
            continue
        roster = {}
        for entry in team["roster"]["entries"]:
            pool = entry["playerPoolEntry"]
            player = player_record(pool["player"], pool.get("status"))
            if player["id"] != int(entry["playerId"]) or player["id"] in roster:
                raise ValueError("ESPN roster identity mismatch")
            players.setdefault(player["id"], player)
            roster[player["id"]] = {"slot": int(entry["lineupSlotId"]),
                                   "locked": bool(pool.get("lineupLocked", False))}
        rosters[int(team["id"])] = roster
    if set(rosters) != team_ids:
        raise ValueError("Expected team roster missing")
    return rosters


def normalize_schedule(data, start, end):
    schedule = {}
    for team in data["settings"]["proTeams"]:
        for period, games in team["proGamesByScoringPeriod"].items():
            day = int(period)
            if start <= day <= end:
                schedule.setdefault(day, {})[int(team["id"])] = [
                    {"id": int(game["id"]), "start_ms": game.get("date"),
                     "official": game.get("statsOfficial") is True,
                     "lockable": game.get("validForLocking") is True,
                     "uncertain": game.get("startTimeTBD") is True or not game.get("date")}
                    for game in games
                ]
    return schedule


def normalized_transaction(row):
    return {"team": row.get("teamId"), "type": row.get("type"),
            "status": row.get("status"), "period": row.get("scoringPeriodId"),
            "players": [[item.get("type"), item.get("playerId")] for item in row.get("items", [])]}


def historical_actuals(espn, season, current, daily_matchup, schedule, lookback, weights):
    from .projection import fantasy_points, stat_line

    actuals = []
    gaps = []
    for day in range(max(1, current - lookback), current):
        games = {g["id"]: g for group in schedule.get(day, {}).values() for g in group}
        if not games:
            continue
        if day not in daily_matchup or not all(g["official"] for g in games.values()):
            gaps.append(day)
            continue
        try:
            data = espn.get(["mBoxscore"], period=day, matchup=daily_matchup[day])
            if int(data["scoringPeriodId"]) != day:
                raise ValueError("Historical scoring period mismatch")
            players = {}
            for matchup in data["schedule"]:
                if matchup["matchupPeriodId"] != daily_matchup[day]:
                    continue
                for side in ("home", "away"):
                    team = matchup.get(side, {})
                    for entry in team.get("rosterForCurrentScoringPeriod", {}).get("entries", []):
                        pid = int(entry["playerId"])
                        player = entry["playerPoolEntry"]["player"]
                        if player["id"] != pid:
                            raise ValueError("Historical player identity mismatch")
                        for row in player["stats"]:
                            if (row.get("seasonId"), row.get("statSourceId"), row.get("scoringPeriodId")) != (
                                season, 0, day
                            ) or row.get("statSplitTypeId") != 5:
                                continue
                            stats = row["stats"]
                            if stats.get("40", 0) <= 0:
                                continue
                            actual = {"period": day, "player": pid, "points": fantasy_points(stats, weights),
                                      "minutes": stats["40"], "source": "ESPN FBA v3 mBoxscore",
                                      "traditional": stat_line(stats)}
                            if pid in players and players[pid] != actual:
                                raise ValueError("Conflicting historical points for a player")
                            players[pid] = actual
            if not players:
                raise ValueError("No completed player observations")
            actuals.extend(players.values())
        except (HTTPError, RuntimeError, ValueError, KeyError, TypeError):
            gaps.append(day)
    return actuals, gaps


def peer_history(espn, season, league_id, current, started, base, peer_rows, peer_periods):
    """Optional bounded history; preserve the completed core scan when evidence is missing."""
    from .competitors import compact_transactions, collect_peer_players
    required = set(range(max(1,current-6),current+1))
    for day in sorted(required-set(peer_periods), reverse=True):
        if (datetime.now(timezone.utc)-started).total_seconds() > 105:
            break
        try:
            more = espn.get(["mTransactions2"], period=day, advisory=True)
            if (more.get("id"),more.get("seasonId")) != (league_id, season):
                continue
            peer_rows.extend(more["transactions"])
            peer_periods.append(day)
        except (HTTPError,URLError,TimeoutError,RuntimeError,ValueError,KeyError,OSError,TypeError):
            break
    if not peer_periods:
        return None, {}
    activity = compact_transactions(peer_rows,current,datetime.now(timezone.utc))
    activity["queried_periods"] = sorted(peer_periods)
    activity["missing_periods"] = sorted(required-set(peer_periods))
    return activity, collect_peer_players(base,activity,player_record)


def collect(espn, season, league_id, team_id, market=True, horizon=14, league_timezone="America/New_York", lookback=7):
    from .projection import scoring_weights

    started = datetime.now(timezone.utc)
    base = espn.get(["mTeam", "mSettings", "mRoster", "mMatchupScore", "mStandings"])
    if base["id"] != league_id or base["seasonId"] != season:
        raise ValueError("Unexpected ESPN league or season")
    current = int(base["scoringPeriodId"])
    status = base["status"]
    matchup = int(status["currentMatchupPeriod"])
    opponents = [g for g in base["schedule"] if g["matchupPeriodId"] == matchup
                 and team_id in {g.get(side, {}).get("teamId") for side in ("home", "away")}]
    if len(opponents) != 1 or not all(side in opponents[0] for side in ("home", "away")):
        raise ValueError("Expected one current head-to-head matchup")
    game = opponents[0]
    side_data = {game[side]["teamId"]: {
        k: v for k, v in game[side].items()
        if k in {"teamId", "totalPoints", "totalPointsLive", "pointsByScoringPeriod"}
    } for side in ("home", "away")}
    peers = set(side_data)
    plans = {}
    players = {}
    pro = espn.get(["proTeamSchedules_wl"], season_level=True)
    selection = {k: v for k, v in base["settings"].items() if k.endswith("Settings")}
    if "size" in base["settings"]:
        selection["size"] = base["settings"]["size"]
    season_end = int(status["finalScoringPeriod"])
    schedule = normalize_schedule(pro, 1, season_end)
    count = int(selection["scheduleSettings"]["matchupPeriodCount"])
    dates = {}
    for row in base["schedule"]:
        for side in ("home", "away"):
            entry = row.get(side, {})
            for period in entry.get("pointsByScoringPeriod", {}):
                dates.setdefault(int(period), int(row["matchupPeriodId"]))
    # ESPN matchupPeriods gives weekly units, not daily scoring period IDs.
    # Infer the next boundary only from a completed regular matchup of equal length.
    previous = sorted(day for day, m in dates.items() if m == matchup - 1)
    played = sorted(day for day, m in dates.items() if m == matchup)
    schedule_modes = selection["scheduleSettings"].get("matchupPeriods", {})
    previous_units = schedule_modes.get(str(matchup - 1), [])
    current_units = schedule_modes.get(str(matchup), [])
    boundary = None
    if matchup <= count and current_units and len(previous_units) == len(current_units) and previous and played:
        if previous == list(range(previous[0], previous[-1] + 1)) and played[0] == previous[-1] + 1:
            boundary = played[0] + len(previous) - 1
    last = min(season_end, max(current + horizon - 1, boundary or current))
    plans[current] = roster_for(base, peers, players)
    daily_gaps = []
    for day in range(current + 1, last + 1):
        if day not in schedule:
            continue
        try:
            daily = espn.get(["mRoster", "mTeam"], period=day)
            if daily["id"] != league_id or daily["scoringPeriodId"] != day:
                raise ValueError("ESPN did not return requested date")
            plans[day] = roster_for(daily, peers, players)
        except (HTTPError, RuntimeError, ValueError, KeyError):
            daily_gaps.append(day)
    free, complete = ({}, False)
    if market:
        try:
            free, complete = market_players(espn, current)
        except (HTTPError, RuntimeError, ValueError, KeyError):
            pass
    for pid, player in free.items():
        players.setdefault(pid, player)
    transactions = []
    competitor_activity = None
    competitor_players = {}
    peer_rows = []
    peer_periods = []
    try:
        updates = espn.get(["mTransactions2"], period=current)
        transactions = [normalized_transaction(x) for x in updates["transactions"]]
        if (updates.get("id"), updates.get("seasonId")) == (league_id, season):
            peer_rows.extend(updates["transactions"])
            peer_periods.append(current)
    except (HTTPError, RuntimeError, ValueError, KeyError):
        pass
    expected = [team for team in base["teams"] if team["id"] == team_id]
    if len(expected) != 1:
        raise ValueError("ESPN team identity mismatch")
    standings = [{"id": x["id"], "name": x["name"], "rank": x.get("rankCalculatedFinal"),
                  "record": x["record"]["overall"], "transactions": x.get("transactionCounter", {}),
                  "waiver_rank": x.get("waiverRank"), "locked": x.get("isTransactionLocked"),
                  "eliminated": x.get("eliminated"), "playoff_seed": x.get("playoffSeed")}
                 for x in base["teams"]]
    weights = scoring_weights(selection["scoringSettings"])
    actuals, history_gaps = historical_actuals(espn, season, current, dates, schedule, lookback, weights)
    # Existing core evidence is finished first; peer history failures must not block it.
    if market:
        try:
            competitor_activity, competitor_players = peer_history(espn,season,league_id,current,started,base,peer_rows,peer_periods)
        except (TypeError,ValueError,KeyError,AttributeError,OverflowError):
            competitor_activity, competitor_players = None, {}
    # Daily acquisition limits use actual scoring-period transactions, not weekly totals.
    from .acquisition_cap import calculate_daily
    current_totals = expected[0].get("transactionCounter",{}).get("matchupAcquisitionTotals",{})
    acquisition_history = {"verified":False,"reason":"Current matchup boundaries unknown"}
    if boundary is not None and previous and played and min(played)==previous[-1]+1 and min(played)<=current<=boundary:
        acquisition_history = calculate_daily(rows=peer_rows, queried_periods=peer_periods,
            matchup_periods=range(min(played),current+1), current_period=current, team_id=team_id,
            weekly_count=current_totals.get(str(matchup),0) if isinstance(current_totals,dict) else None)
    return {"schema": 1, "season": season, "league_id": league_id, "team_id": team_id,
            "league_timezone": league_timezone,
            "source": "ESPN FBA v3", "started_at": started.isoformat(),
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "current_period": current, "matchup": matchup, "regular_matchups": count,
            "matchup_end": boundary, "matchup_end_basis": "adjacent regular scoring periods" if boundary else None,
            "season_end": season_end, "league_active": status["isActive"],
            "transaction_period": status.get("transactionScoringPeriod"),
            "settings": selection, "standings": standings, "scores": side_data,
            "daily_rosters": plans, "schedule": schedule, "players": players,
            "market_ids": sorted(free), "market_complete": complete, "daily_gaps": daily_gaps,
            "transactions": transactions, "acquisition_history": acquisition_history, "competitor_activity": competitor_activity, "competitor_players": competitor_players, "market_requested": market, "actuals": actuals,
            "history_gaps": history_gaps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--league", type=int, required=True)
    parser.add_argument("--team", type=int, required=True)
    parser.add_argument("--horizon", type=int, choices=range(1, 31), default=7)
    parser.add_argument("--no-market", action="store_true")
    parser.add_argument("--lookback", type=int, choices=range(0, 16), default=7)
    parser.add_argument("--timezone", default="America/New_York")
    args = parser.parse_args()
    try:
        s2 = os.environ.get("ESPN_S2") or Path("/run/secrets/espn_s2").read_text().strip()
        swid = os.environ.get("ESPN_SWID") or Path("/run/secrets/swid").read_text().strip()
        if not s2 or not swid:
            raise ValueError("Empty ESPN credentials")
        espn = ESPN(args.season, args.league, f"espn_s2={s2}; SWID={swid}")
        data = collect(espn, args.season, args.league, args.team, not args.no_market, args.horizon,
                       args.timezone, args.lookback)
    except (OSError, ValueError, KeyError, RuntimeError) as err:
        print(f"ESPN collection blocked ({type(err).__name__}"
              + (f" HTTP {err.code}" if isinstance(err, HTTPError) else "") + ")", file=sys.stderr)
        return 1
    json.dump(data, sys.stdout, allow_nan=False, separators=(",", ":"))
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
