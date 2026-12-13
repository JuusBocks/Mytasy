"""Advisory points-league trade analysis for the current matchup opponent."""

from datetime import datetime, timezone

from .analysis import IR, Matchup, simulate


def evaluate_trade(snapshot, incoming, outgoing, *, my_replacement=None, opponent_replacement=None,
                   my_drop=None, opponent_drop=None, now=None, iterations=10_000, seed=2027):
    now = now or datetime.now(timezone.utc)
    m = Matchup(snapshot, now)
    if m.end is None or m.in_progress or m.incomplete_schedule or m.model_gaps or any(
        day in snapshot["daily_gaps"] for day in m.week_days
    ):
        raise ValueError("Trade simulation requires a complete, pregame matchup snapshot")
    incoming, outgoing = tuple(sorted(set(incoming))), tuple(sorted(set(outgoing)))
    if not incoming or not outgoing:
        raise ValueError("A trade must include players from both teams")
    my_roster = m.current_roster
    opp_roster = m.rosters[m.current][m.opponent]
    capacity = m.regular_capacity
    for send, receive, fill, drop, roster in (
        (outgoing, incoming, my_replacement, my_drop, my_roster),
        (incoming, outgoing, opponent_replacement, opponent_drop, opp_roster),
    ):
        if any(pid not in roster or roster[pid]["slot"] == IR for pid in send):
            raise ValueError("Trade players must be confirmed on the sending team's regular roster")
        if drop is not None and (drop not in roster or drop in send or roster[drop]["slot"] == IR):
            raise ValueError("Proposed roster cut does not open a regular roster slot")
        if fill is not None and (fill not in snapshot["market_ids"] or m.players[fill]["pool_status"] != "FREEAGENT"):
            raise ValueError("Replacement must be a currently confirmed free agent")
        final_count = sum(p["slot"] != IR for p in roster.values()) + len(receive) - len(send)
        final_count += int(fill is not None) - int(drop is not None)
        if final_count > capacity:
            raise ValueError("The receiving team needs to name a roster cut for the proposed trade")
    if my_replacement is not None and my_replacement == opponent_replacement:
        raise ValueError("Both teams cannot add the same replacement")
    # A hypothetical league trade cannot be assumed to clear before the next lock.
    # Estimate next scoring period onward conditional on completion.
    days = tuple(day for day in m.week_days if day > m.current)
    mine = m.lineup(m.my_team, days=days)
    opp = m.lineup(m.opponent, days=days)
    mine_after = m.lineup(m.my_team, incoming + ((my_replacement,) if my_replacement else ()),
                          outgoing + ((my_drop,) if my_drop else ()), days=days)
    opp_after = m.lineup(m.opponent, outgoing + ((opponent_replacement,) if opponent_replacement else ()),
                         incoming + ((opponent_drop,) if opponent_drop else ()), days=days)
    margin = m.total(m.my_team) - m.total(m.opponent) + m.expected(m.daily_plan(m.current, m.my_team)[0])
    margin -= m.expected(m.daily_plan(m.current, m.opponent)[0])
    sims_before = simulate(m.models, {"trade": mine}, opp, margin, iterations, seed)
    sims_after = simulate(m.models, {"trade": mine_after}, opp_after, margin, iterations, seed)
    return {"scope": "Advisory for current opponent; conditional on completion before next scoring period",
            "my_projected_points_delta": round(m.expected(mine_after)-m.expected(mine), 2),
            "opponent_projected_points_delta": round(m.expected(opp_after)-m.expected(opp), 2),
            "my_matchup_win_probability_before": sims_before["trade"]["win_probability"],
            "my_matchup_win_probability_after": sims_after["trade"]["win_probability"],
            "my_replacement": my_replacement, "opponent_replacement": opponent_replacement,
            "league_trade_rules": snapshot["settings"].get("tradeSettings", {}),
            "uncertainty": "Uncalibrated forecasts, assumed opponent lineups, no approval or processing-time estimate",
            "executed": False}
