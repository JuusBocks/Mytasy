"""Schedule, matchup and waiver evaluation. No platform writes."""

from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from math import isfinite, sqrt
from random import Random

from .lineup_optimizer import optimize

from .projection import ACTIVE, project, scoring_weights, season_windows


UTIL, BENCH, IR = 11, 12, 13


def indexed(mapping):
    return {int(k): v for k, v in mapping.items()}


def freshness(snapshot, now, max_age=15):
    collected = datetime.fromisoformat(snapshot["started_at"])
    finished = datetime.fromisoformat(snapshot["retrieved_at"])
    age = (now - collected).total_seconds()
    return {
        "age_seconds": round(age), "max_age_seconds": max_age * 60,
        "fresh": collected <= finished <= now and age <= max_age * 60,
        "market_complete": snapshot["market_complete"], "roster_gaps": snapshot["daily_gaps"],
    }


def league_slots(settings):
    roster = settings["rosterSettings"]
    if roster["lineupLocktimeType"] != "INDIVIDUAL_GAME":
        raise ValueError("Unsupported lineup lock rule")
    if roster.get("lineupSlotStatLimits"):
        raise ValueError("Games-played slot limits require an explicit limits model")
    counts = indexed(roster["lineupSlotCounts"])
    if any(n < 0 or (n and not 0 <= s <= IR) for s, n in counts.items()):
        raise ValueError("Unsupported roster slot configuration")
    slots = tuple(s for s, n in sorted(counts.items()) if 0 <= s <= UTIL for _ in range(n))
    if not slots:
        raise ValueError("Missing active scoring slots")
    return slots, counts


class Matchup:
    def __init__(self, snapshot, now):
        if snapshot["schema"] != 1:
            raise ValueError("Unsupported snapshot schema")
        self.snapshot = snapshot
        self.now_ms = now.timestamp() * 1000
        self.my_team = snapshot["team_id"]
        self.current = snapshot["current_period"]
        self.end = snapshot["matchup_end"]
        self.scores = indexed(snapshot["scores"])
        self.opponent, = set(self.scores) - {self.my_team}
        self.players = indexed(snapshot["players"])
        self.schedule = {d: indexed(x) for d, x in indexed(snapshot["schedule"]).items()}
        self.game_days = {g["id"]: d for d, teams in self.schedule.items() for games in teams.values() for g in games}
        self.rosters = {
            d: {t: indexed(roster) for t, roster in indexed(teams).items()}
            for d, teams in indexed(snapshot["daily_rosters"]).items()
        }
        self.slots, self.counts = league_slots(snapshot["settings"])
        self.regular_capacity = len(self.slots) + self.counts.get(BENCH, 0)
        for teams in self.rosters.values():
            for roster in teams.values():
                occupied = Counter(entry["slot"] for entry in roster.values())
                # ESPN can leave an extra regular player on the bench when a
                # scoring slot is empty on a future date. Validate combined
                # regular capacity, plus each scoring slot and actual IR.
                invalid_slot = any(n > self.counts.get(slot, 0) for slot, n in occupied.items() if slot != BENCH)
                if invalid_slot or len(roster) - occupied[IR] > self.regular_capacity:
                    raise ValueError("ESPN roster slots do not match the league configuration")
        self.weights = scoring_weights(snapshot["settings"]["scoringSettings"])
        self.models = {}
        self.today_models = {}
        for pid, player in self.players.items():
            baseline = {k: v for k, v in player.items() if k != "injury_evidence"} if "injury_evidence" in player else player
            prediction = project(baseline, snapshot["season"], self.weights)
            if prediction is not None:
                self.models[pid] = prediction
                if "injury_evidence" in player:
                    self.today_models[pid] = project(player, snapshot["season"], self.weights)
        self.teams = {t["id"]: t for t in snapshot["standings"]}
        self.current_roster = self.rosters[self.current][self.my_team]
        self.week_days = tuple(range(self.current, (self.end or self.current) + 1))
        self.in_progress = any(g["start_ms"] and g["start_ms"] <= self.now_ms and not g["official"]
                               for team in self.schedule.get(self.current, {}).values() for g in team)
        self.incomplete_schedule = any(g["uncertain"] or not g["lockable"]
                                       for d in self.week_days for team in self.schedule.get(d, {}).values()
                                       for g in team)
        self.model_gaps = {
            pid for d in self.week_days for roster in self.rosters.get(d, {}).values()
            for pid, entry in roster.items() if entry["slot"] != IR
            and self.games(d, pid) and (pid not in self.models or self.model_for(d, pid).health in {"UNKNOWN", "CONFLICTING"})
        }

    def games(self, day, pid):
        games = self.schedule.get(day, {}).get(self.players[pid]["nba_team"], ())
        return tuple(g for g in games if g["lockable"] and not g["uncertain"]
                     and g["start_ms"] > self.now_ms and not g["official"])

    def model_for(self, day, pid):
        return self.today_models.get(pid, self.models.get(pid)) if day == self.current else self.models.get(pid)

    def game_model(self, pid, game_id):
        return self.model_for(self.game_days[game_id], pid)

    def total(self, team_id):
        score = self.scores[team_id]
        value = score.get("totalPointsLive", score.get("totalPoints"))
        if not isinstance(value, (float, int)) or not isfinite(value):
            raise ValueError("Missing current matchup score")
        return float(value)

    @lru_cache(maxsize=32768)
    def daily_plan(self, day, team, include=None, exclude=None, optimize_slots=True):
        roster = self.rosters.get(day, {}).get(team)
        if roster is None:
            return (), {}
        includes = include if isinstance(include, tuple) else (() if include is None else (include,))
        excludes = set(exclude if isinstance(exclude, tuple) else (() if exclude is None else (exclude,)))
        eligible = []
        for pid, entry in roster.items():
            if entry["slot"] == IR or pid in excludes:
                continue
            games = self.games(day, pid)
            p = self.model_for(day, pid)
            locked = entry["locked"] or (
                day == self.current and any(g["start_ms"] and g["start_ms"] <= self.now_ms
                                            for g in self.schedule.get(day, {}).get(self.players[pid]["nba_team"], ()))
            )
            if not games and not locked:
                continue
            eligible.append((pid, entry["slot"], locked, len(games) * p.mean if p else 0.0))
        for pid in includes:
            # A later ESPN lineup can already contain the hypothetical addition.
            # Keep its saved eligibility and lock instead of adding a second copy.
            if pid in excludes or (pid in roster and roster[pid]["slot"] != IR):
                continue
            games = self.games(day, pid)
            if games and pid in self.models:
                eligible.append((pid, BENCH, False, len(games) * self.model_for(day, pid).mean))
        candidates = tuple(eligible)
        if optimize_slots:
            assignments = self.assignment(candidates)
        else:
            assignments = {}
            used = Counter()
            for pid, slot, _, _ in candidates:
                if slot not in self.slots:
                    continue
                used[slot] += 1
                label = f"{slot}#{used[slot]}" if self.counts[slot] > 1 else slot
                assignments[label] = pid
        draws = tuple((pid, g["id"]) for pid in assignments.values() if pid in self.models
                      for g in self.games(day, pid))
        return draws, assignments

    @lru_cache(maxsize=16384)
    def assignment(self, candidates):
        options = [{"id": pid, "current_slot": slot, "locked": locked,
                    "points": score, "eligible": self.players[pid]["eligibility"]}
                   for pid, slot, locked, score in candidates if score > 0 or locked]
        return {slot: p for slot, p in optimize(options, self.slots)["slots"].items() if p is not None}

    def lineup(self, team, include=None, exclude=None, optimize_slots=True, days=None):
        horizon = self.week_days if days is None else days
        return tuple(game for day in horizon for game in
                     self.daily_plan(day, team, include, exclude, optimize_slots)[0])

    def expected(self, schedule):
        return sum(self.game_model(pid, gid).mean for pid, gid in schedule)

    def described_games(self, lineup):
        return len(lineup), round(self.expected(lineup), 2)

    def limits(self):
        config = self.snapshot["settings"]["acquisitionSettings"]
        team = self.teams[self.my_team]
        counter = team["transactions"]
        matchup_totals = counter.get("matchupAcquisitionTotals")
        used = matchup_totals.get(str(self.snapshot["matchup"]), 0) if isinstance(matchup_totals, dict) else None
        limit = config.get("matchupAcquisitionLimit")
        matchup_remaining = max(0, int(limit) - int(used)) if isinstance(limit, (float, int)) and limit >= 0 and used is not None else None
        season_limit = config.get("acquisitionLimit")
        season_remaining = (max(0, int(season_limit) - int(counter["acquisitions"]))
                            if isinstance(season_limit, (float, int)) and season_limit >= 0 and "acquisitions" in counter else None)
        remaining = min(x for x in (matchup_remaining, season_remaining) if x is not None) if (
            matchup_remaining is not None or season_remaining is not None) else None
        verified = (isinstance(limit, (float, int)) and (limit < 0 or used is not None) and
                    isinstance(season_limit, (float, int)) and (season_limit < 0 or "acquisitions" in counter))
        budget = config.get("acquisitionBudget")
        return {"remaining_at_matchup_cap": matchup_remaining, "remaining_at_season_cap": season_remaining,
                "remaining": remaining, "limits_verified": verified, "faab": budget - counter["acquisitionBudgetSpent"]
                if config.get("isUsingAcquisitionBudget") and isinstance(budget, (float, int))
                and "acquisitionBudgetSpent" in counter else None,
                "waiver_rank": team.get("waiver_rank"), "waiver_days": config.get("waiverProcessDays", []),
                "waiver_hour": config.get("waiverProcessHour"), "waiver_hours": config.get("waiverHours"),
                "matchup_cap_is_per_scoring_period": config.get("matchupLimitPerScoringPeriod")}

    def ir_preflight(self, fresh, protected=()):
        """Read-only gate; exact IR candidates use the separate approval adapter."""
        day, roster = self.current, self.current_roster
        games = [g for group in self.schedule.get(day, {}).values() for g in group]
        known = [g["start_ms"] for g in games if g["lockable"] and not g["uncertain"] and g["start_ms"]]
        first = min(known, default=None)
        known_lock = (first is not None and
                      all(g["lockable"] and not g["uncertain"] and g["start_ms"] for g in games) and
                      self.snapshot["settings"]["rosterSettings"]["rosterLocktimeType"] == "FIRSTGAME_SCORINGPERIOD")
        occupied = Counter(entry["slot"] for entry in roster.values())
        protected = set(protected)
        candidates = []
        for pid, entry in roster.items():
            player = self.players[pid]
            own_games = self.schedule.get(day, {}).get(player["nba_team"], ())
            if entry["slot"] != IR or player["health"] not in ACTIVE or not own_games:
                continue
            live = self.model_for(day, pid)
            vacancy = len(roster) - occupied[IR] < self.regular_capacity
            eligible = set(player["eligibility"])
            destinations = [slot for slot in sorted(set(self.slots))
                            if slot in eligible and occupied[slot] < self.counts.get(slot, 0)]
            if BENCH in eligible and occupied[BENCH] < self.counts.get(BENCH, 0):
                destinations.append(BENCH)
            out = sorted(other for other, saved in roster.items()
                         if other not in protected and saved["slot"] != IR and not saved["locked"]
                         and self.players[other]["health"] == "OUT"
                         and IR in self.players[other]["eligibility"])
            target = None
            status = "blocked"
            if first is not None and first <= self.now_ms:
                status, reason = "locked", "The first NBA game has already started."
            elif not fresh or day in self.snapshot["daily_gaps"]:
                reason = "Refresh ESPN; current roster evidence is stale or incomplete."
            elif not known_lock:
                reason = "The first NBA game lock could not be verified."
            elif (self.snapshot["transaction_period"] != day or self.teams[self.my_team].get("locked") is not False
                  or entry["locked"]):
                reason = "ESPN does not show today's roster as editable."
            elif live and live.health not in ACTIVE:
                reason = "Availability evidence conflicts with ESPN Active; recheck before moving."
            elif not vacancy:
                reason = ("No regular roster vacancy. Check whether ESPN permits an IR swap with " +
                          ", ".join(self.players[other]["name"] for other in out) +
                          "; do not drop anyone automatically." if out else
                          "No regular roster vacancy or unlocked IR-eligible OUT player.")
            elif not destinations:
                reason = "The open roster space is not in a position this player can occupy."
            else:
                status, target = "manual_review", destinations[0]
                reason = "Confirm this open slot in ESPN Manage IR. No acquisition or drop is needed."
            api_plan = None
            if (first is not None and first > self.now_ms + 120_000 and fresh and known_lock
                    and day not in self.snapshot["daily_gaps"]
                    and self.snapshot["transaction_period"] == day
                    and self.teams[self.my_team].get("locked") is False
                    and not entry["locked"] and player.get("injured") is False
                    and (not live or live.health in ACTIVE) and BENCH in eligible):
                moves = []
                legal = vacancy and occupied[BENCH] < self.counts.get(BENCH, 0)
                if not legal and occupied[IR] < self.counts.get(IR, 0):
                    bench_out = [other for other in out if roster[other]["slot"] == BENCH
                                 and self.players[other].get("injured") is True]
                    if bench_out:
                        moves.append({"player_id": bench_out[0], "from": BENCH, "to": IR})
                        legal = True
                if legal:
                    moves.append({"player_id": pid, "from": IR, "to": BENCH})
                    api_plan = {"kind": "ir_reactivation", "league_id": self.snapshot["league_id"],
                                "season": self.snapshot["season"], "team_id": self.my_team,
                                "period": day, "moves": moves, "drops": []}
                    status = "approval_candidate"
                    target = BENCH
                    reason = "Exact no-drop IR plan is available. Run fresh container preflight and obtain Telegram approval."
            candidates.append({"player_id": pid, "player": player["name"], "health": player["health"],
                               "status": status, "reason": reason, "destination_slot": target,
                               "out_to_review": out, "cost_adds": 0, "api_plan": api_plan,
                               "first_lock": datetime.fromtimestamp(first / 1000, timezone.utc).isoformat()
                               if known_lock else None})
        return sorted(candidates, key=lambda item: item["player_id"])

    def market_analysis(self, hold, protected, limit=6):
        team = self.my_team
        roster = self.current_roster
        active = [pid for pid, e in roster.items() if e["slot"] != IR]
        vacancy = len(active) < self.regular_capacity
        untouchable = {
            pid for pid in sorted(active, key=lambda p: self.models[p].baseline if p in self.models else -1,
                                  reverse=True)[:max(1, len(active) // 3)]
        } | set(protected)
        movable = [pid for pid in active if not roster[pid]["locked"]]
        available_drops = [pid for pid in movable
                           if self.players[pid]["droppable"] and pid not in untouchable]
        inactive_ir = [pid for pid, entry in roster.items()
                       if entry["slot"] == IR and pid in self.models and self.models[pid].health in ACTIVE]
        eligible_ir = [pid for pid in movable if self.players[pid]["health"] == "OUT"
                       and IR in self.players[pid]["eligibility"]]
        ir_space = self.counts.get(IR, 0) - sum(e["slot"] == IR for e in roster.values())
        # An OUT player may free a lineup spot without a release. Exact placement is advisory.
        drop_options = [(None, "vacancy")] if vacancy else (
            [(pid, "move_to_ir") for pid in eligible_ir] if ir_space > 0 else [])
        if not vacancy:
            drop_options += [(pid, "drop") for pid in available_drops]
        waivers = []
        candidates = []
        baseline = self.expected(hold)
        nba_guards = [pid for pid in active if any(s in self.players[pid]["eligibility"] for s in (0, 1, 5))]
        active_centers = [pid for pid in active if 4 in self.players[pid]["eligibility"]]
        limits = self.limits()
        team_open = self.teams[team].get("locked") is False
        first_nba_game = min((g["start_ms"] for games in self.schedule.get(self.current, {}).values()
                              for g in games if g["lockable"] and g["start_ms"]), default=None)
        roster_lock = self.snapshot["settings"]["rosterSettings"]["rosterLocktimeType"]
        add_today = roster_lock == "FIRSTGAME_SCORINGPERIOD" and (
            first_nba_game is None or first_nba_game > self.now_ms) and self.snapshot["transaction_period"] == self.current
        change_from = self.current if add_today else self.current + 1
        unchanged_games = tuple(g for d in self.week_days if d < change_from
                                for g in self.daily_plan(d, team)[0])
        editable_days = tuple(d for d in self.week_days if d >= change_from)
        for pid in [*self.snapshot["market_ids"], *inactive_ir]:
            p = self.model_for(change_from, pid)
            if p is None or p.mean <= 0 or p.health not in ACTIVE:
                continue
            is_ir = pid in inactive_ir
            state = self.players[pid]["pool_status"]
            if not is_ir and state == "WAIVERS":
                waivers.append((p.mean, pid))
                continue
            if not is_ir and (state != "FREEAGENT" or pid in roster):
                continue
            if not any(self.games(d, pid) for d in editable_days):
                continue
            best = None
            for displaced, mechanism in drop_options:
                if mechanism == "drop" and displaced in active_centers and len(active_centers) == 1 and (
                    4 not in self.players[pid]["eligibility"]
                ):
                    continue
                if mechanism == "drop" and displaced in nba_guards and len(nba_guards) == 1 and not (
                        set(self.players[pid]["eligibility"]) & {0, 1, 5}):
                    continue
                new = unchanged_games + self.lineup(team, pid, displaced, days=editable_days)
                delta = self.expected(new) - baseline
                if delta <= 0:
                    continue
                outgoing = self.models.get(displaced)
                long_term_proxy = p.mean - outgoing.mean if outgoing and mechanism == "drop" else None
                if mechanism == "drop" and (outgoing is None or outgoing.health not in ACTIVE):
                    continue
                # Hold through a temporary schedule gap when the outbound player
                # projects materially better per game over a longer sample.
                if long_term_proxy is not None and outgoing.games >= 10 and long_term_proxy < -5.0:
                    continue
                tail_days = tuple(d for d in sorted(self.rosters) if self.end < d <= self.end + 7)
                tail_games = self.lineup(team, pid, displaced, days=tail_days)
                tail_delta = (round(self.expected(tail_games) - self.expected(self.lineup(team, days=tail_days)), 2)
                              if tail_days else None)
                candidate = {"kind": "activate_ir" if is_ir else "add", "in": pid, "out": displaced,
                             "mechanism": mechanism, "expected_delta": round(delta, 2),
                             "new_scoring_games": sum(i == pid for i, _ in new),
                             "per_game_value_change": round(long_term_proxy, 2) if long_term_proxy is not None else None,
                             "next_week_captured_delta": tail_delta,
                             "next_week_roster_dates_available": len(tail_days),
                             "cost_adds": 0 if is_ir else 1, "games": new,
                             "can_consider_now": team_open and add_today and (
                                 is_ir or (limits["limits_verified"] and (
                                     limits["remaining"] is None or limits["remaining"] > 0))),
                             "first_usable_period": next((d for d in editable_days
                                                          if any(i == pid for i, _ in self.daily_plan(d, team, pid, displaced)[0])), None)}
                if best is None or (delta, mechanism != "drop") > (best["expected_delta"], best["mechanism"] != "drop"):
                    best = candidate
            if best is not None:
                candidates.append(best)
        candidates.sort(key=lambda a: (-a["expected_delta"], a["cost_adds"], a["in"]))
        return candidates[:limit], [pid for _, pid in sorted(waivers, key=lambda x: (-x[0], x[1]))[:limit]]


def simulate(models, scenarios, opponent, current_margin, iterations=10_000, seed=2027):
    if not 100 <= iterations <= 100_000:
        raise ValueError("Simulation iterations must be between 100 and 100,000")
    rng = Random(seed)
    observations = sorted(set(opponent).union(*(set(v) for v in scenarios.values())))
    game_ids = sorted({g for _, g in observations})
    wins = Counter()
    ties = Counter()
    for _ in range(iterations):
        shocks = {gid: rng.gauss(0, 0.08) for gid in game_ids}
        draws = {(pid, gid): models.get((pid, gid), models[pid]).draw(rng, shocks[gid]) for pid, gid in observations}
        margin = current_margin - sum(draws[g] for g in opponent)
        for case, games in scenarios.items():
            final = margin + sum(draws[g] for g in games)
            wins[case] += final > 0
            ties[case] += final == 0
    return {case: {"win_probability": round(wins[case] / iterations, 5),
                   "tie_probability": round(ties[case] / iterations, 5)} for case in scenarios}


def report(snapshot, *, now=None, iterations=10_000, seed=2027, max_age=15, protected=(), mode="ADVISOR"):
    now = now or datetime.now(timezone.utc)
    fresh = freshness(snapshot, now, max_age)
    m = Matchup(snapshot, now)
    ir_preflight = m.ir_preflight(fresh["fresh"], protected)
    saved = m.lineup(m.my_team, optimize_slots=False)
    hold = m.lineup(m.my_team)
    opponent = m.lineup(m.opponent)
    issues = []
    if not fresh["fresh"]:
        issues.append("Stale or clock-inconsistent ESPN snapshot")
    if m.end is None:
        issues.append("ESPN matchup boundary could not be verified")
    if set(snapshot["daily_gaps"]).intersection(m.week_days):
        issues.append("Missing date-specific lineup data")
    if m.in_progress:
        issues.append("Live games are in progress and remaining production is not modeled")
    if m.incomplete_schedule:
        issues.append("Schedule contains unconfirmed or non-lockable fixtures")
    if m.model_gaps:
        issues.append("Current game-day roster includes players without a validated projection")
    critical = list(issues)
    if not snapshot["market_complete"]:
        issues.append("Free-agent and waiver crawl was incomplete")
    choices, waiver_watch = m.market_analysis(hold, set(protected)) if (
        mode != "OBSERVE" and fresh["fresh"] and snapshot["market_complete"] and not critical
    ) else ([], [])
    cases = {"saved": saved, "hold": hold}
    for index, choice in enumerate(choices[:3]):
        cases[f"candidate_{index + 1}"] = choice["games"]
    simulation_models = {**m.models, **{(pid, gid): m.game_model(pid, gid)
                                      for schedule in (*cases.values(), opponent) for pid, gid in schedule
                                      if pid in m.today_models}}
    sims = simulate(simulation_models, cases, opponent, m.total(m.my_team) - m.total(m.opponent),
                    iterations, seed) if not critical else {}
    for index, choice in enumerate(choices):
        key = f"candidate_{index + 1}"
        choice.pop("games")
        choice["in_name"] = m.players[choice["in"]]["name"]
        choice["out_name"] = m.players[choice["out"]]["name"] if choice["out"] is not None else None
        choice["win_probability_delta_pp"] = round(
            100 * (sims[key]["win_probability"] - sims["hold"]["win_probability"]), 2
        ) if key in sims else None
        choice["status"] = "Recommended" if choice["can_consider_now"] else "Watch"
        choice["evidence"] = list(m.models[choice["in"]].evidence)
        choice["requires_drop_approval"] = choice["mechanism"] == "drop"
        choice["execution_state"] = "Advisory only"
    actionable = [a for a in choices if a["status"] == "Recommended" and
                  a["expected_delta"] >= 5 and (a["next_week_captured_delta"] is None or
                  a["next_week_captured_delta"] + a["expected_delta"] > 0)]
    chosen = actionable[0] if actionable else None
    schedule = []
    for day in m.week_days:
        draws, assignments = m.daily_plan(day, m.my_team)
        # Only report players with an actual scoring opportunity or a locked slot.
        schedule.append({"period": day, "saved_expected": round(m.expected(m.daily_plan(day, m.my_team,
                                                        optimize_slots=False)[0]), 2),
                         "expected": round(m.expected(draws), 2), "scheduled_starts": len(draws),
                         "slots": {str(slot): m.players[pid]["name"] for slot, pid in assignments.items()},
                         "slot_player_ids": {str(slot): pid for slot, pid in assignments.items()}})
    watched = sorted((pid for pid in snapshot["market_ids"] if pid in m.models
                      and m.players[pid]["pool_status"] == "FREEAGENT" and m.models[pid].health in ACTIVE
                      and m.models[pid].recent_games >= 3), key=lambda pid: (-m.models[pid].breakout, pid))
    outlook_ids = set(m.current_roster) | {a["in"] for a in choices}
    forecasts = {}
    actuals = {}
    for row in snapshot.get("actuals", []):
        actuals.setdefault(row["player"], []).append(row)
    for pid in sorted(outlook_ids.intersection(m.models)):
        from_day = m.current
        game_days = {d: len(m.games(d, pid)) for d in range(from_day, snapshot["season_end"] + 1)}
        first_day = next((d for d, count in game_days.items() if count), None)
        p = m.model_for(first_day, pid)
        observed_games = sorted(actuals.get(pid, ()), key=lambda game: game["period"])
        completed = {n: {"games": n, "fantasy_points_per_game": round(
            sum(g["points"] for g in observed_games[-n:]) / n, 2),
            "minutes_per_game": round(sum(g["minutes"] for g in observed_games[-n:]) / n, 2)}
                     for n in (3, 5, 7, 10, 15) if len(observed_games) >= n}
        frequencies = {n: sum(k for d, k in game_days.items() if d < from_day + n)
                       for n in (1, 3, 7, 14, 30)}
        forecasts[pid] = {"name": m.players[pid]["name"], "expected_minutes": round(p.minutes, 2),
                          "next_game_period": first_day,
                          "next_game_expected": round(p.mean, 2) if first_day is not None else None,
                          "play_probability": p.play_probability if first_day is not None else None,
                          "confidence": "provisional" if p.games >= 12 and p.health in ACTIVE else "low",
                          "scheduled_games": frequencies,
                          "expected_points_before_lineup_constraints": {
                              n: round(sum(k * m.model_for(d, pid).mean for d, k in game_days.items() if d < from_day + n), 2)
                              for n in frequencies},
                          "rest_of_season_scheduled_games": sum(game_days.values()),
                          "stat_windows": season_windows(m.players[pid], snapshot["season"], m.weights),
                          "observed_game_windows": completed, "source_retrieved_at": snapshot["retrieved_at"],
                          "health": p.health, "role_evidence": list(p.evidence),
                          **p.interval(Random(seed + pid))}
    from .competitors import analyze as peer_analysis
    try:
        peers = peer_analysis(snapshot, m, now)
    except (TypeError,ValueError,KeyError,AttributeError,OverflowError):
        peers = {"status":"Unavailable","reason":"Peer acquisition evidence incomplete"}
    return {"schema": 1, "mode": mode, "source": snapshot["source"], "retrieved_at": snapshot["retrieved_at"],
            "as_of": now.isoformat(), "season": snapshot["season"], "league_id": snapshot["league_id"],
            "team_id": m.my_team, "timezone": snapshot["league_timezone"],
            "matchup": snapshot["matchup"], "matchup_end": m.end, "freshness": fresh, "issues": issues,
            "team": m.teams[m.my_team], "opponent": m.teams[m.opponent], "standings": snapshot["standings"],
            "season_context": {"regular_matchups": snapshot["regular_matchups"],
                               "playoff_team_count": snapshot["settings"].get("scheduleSettings", {}).get("playoffTeamCount"),
                               "playoff_matchup_weeks": snapshot["settings"].get("scheduleSettings", {}).get("playoffMatchupPeriodLength"),
                               "playoff_probability": None, "championship_probability": None},
            "scores": {m.my_team: m.total(m.my_team), m.opponent: m.total(m.opponent)},
            "projected_totals_optimized": None if critical else {
                m.my_team: round(m.total(m.my_team)+m.expected(hold), 2),
                m.opponent: round(m.total(m.opponent)+m.expected(opponent), 2)},
            "scoring_weights": m.weights, "acquisitions": m.limits(), "competitor_activity": peers, "lineup": schedule,
            "simulation": {"iterations": iterations, "seed": seed,
                           "cases": sims, "opponent_assumption": "Optimized current roster, no additional opponent transactions",
                           "assumptions": "Uncalibrated minutes, availability and per-game variance; shared game shock",
                           "maximum_sampling_error_pp_95": round(100 * 1.96 * 0.5 / sqrt(iterations), 2) if sims else None},
            "forecast": forecasts, "hold": {"status": "Available", "remaining_expected_points": round(m.expected(hold), 2)},
            "decision": {"action": chosen["kind"] if chosen else "HOLD", "candidate": chosen["in"] if chosen else None,
                         "reason": "An advisory candidate clears the estimated gain threshold and still needs live transaction validation" if chosen else
                         "No eligible acquisition or IR move clears the advisory threshold with available evidence"},
            "recommendations": choices,
            "ir_preflight": ir_preflight,
            "injury_evidence": snapshot.get("injury_evidence", []),
            "ir": [{"player": m.players[pid]["name"], "health": m.players[pid]["health"]}
                   for pid, e in m.current_roster.items() if e["slot"] == IR],
            "waiver_watch": [m.players[pid]["name"] for pid in waiver_watch],
            "breakout_watch": [{"player": m.players[pid]["name"], "score": m.models[pid].breakout,
                                "regression_risk": m.models[pid].regression_risk, "evidence": list(m.models[pid].evidence)}
                               for pid in watched[:5] if m.models[pid].breakout >= 40],
            "executed": []}
