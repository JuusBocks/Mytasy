"""Portable read-only daily acquisition budget reconciliation for ESPN scoring periods."""
from math import isfinite

def whole(v):
    if type(v) not in (int,float) or not isfinite(v) or v!=int(v) or v<0:
        raise ValueError("Non-integral or missing counter")
    return int(v)

def calculate_daily(*, rows, queried_periods, matchup_periods, current_period, team_id, weekly_count):
    """Use provider period context and reconcile executed ADD event counts with weekly counter.
    Any missing day, conflicting duplicate, nonmatching count or unverified chronology is held.
    """
    held={"verified":False,"used_today":None,"used_matchup":None,"reason":"incomplete daily acquisition evidence"}
    try:
        current=whole(current_period);team=whole(team_id);weekly=whole(weekly_count)
        periods=sorted(set(whole(x) for x in matchup_periods))
        queried={whole(x) for x in queried_periods}
        if not periods or periods[-1]!=current or periods!=list(range(periods[0],current+1)) or not set(periods)<=queried:
            return held
        events={};pending=False
        for tx in rows:
            if tx.get("teamId")!=team:continue
            period=tx.get("scoringPeriodId")
            if type(period) is not int:
                if tx.get("type") in ("FREEAGENT","WAIVER"):return held
                continue
            if period not in periods:continue
            kind=tx.get("type");status=tx.get("status")
            if kind not in ("FREEAGENT","WAIVER"):continue
            if status=="PENDING":pending=True;continue
            if status!="EXECUTED":continue
            eid=tx.get("id")
            if not isinstance(eid,str) or not eid:return held
            add=[item for item in tx.get("items",[]) if item.get("type")=="ADD"]
            if not add or any(i.get("toTeamId")!=team or type(i.get("playerId")) is not int for i in add):return held
            value=(period,tuple(sorted(i["playerId"] for i in add)))
            if len(set(value[1]))!=len(value[1]):return held
            if eid in events and events[eid]!=value:return held
            events[eid]=value
        week=sum(len(x[1]) for x in events.values());today=sum(len(x[1]) for x in events.values() if x[0]==current)
        if week!=weekly or pending:return {**held,"reason":"weekly counter mismatch or unresolved acquisition"}
        return {"verified":True,"used_today":today,"used_matchup":week,"reason":"all required periods returned and counter reconciled"}
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):return held

def remaining(config,counter,matchup,daily):
    """Return finite effective cap only when authoritative count is complete."""
    out={"remaining":None,"limits_verified":False,"remaining_at_matchup_cap":None,"remaining_at_season_cap":None,
         "remaining_at_daily_cap":None,"daily_used":None,"weekly_used":None}
    try:
        raw=config["matchupAcquisitionLimit"];season_raw=config["acquisitionLimit"]
        cap=None if raw==-1 else whole(raw);season_cap=None if season_raw==-1 else whole(season_raw)
        totals=counter["matchupAcquisitionTotals"];week=whole(totals.get(str(matchup),0))
        out["weekly_used"]=week
        if season_cap is not None:out["remaining_at_season_cap"]=max(0,season_cap-whole(counter["acquisitions"]))
        if cap is not None:
            if config.get("matchupLimitPerScoringPeriod") is True:
                if not isinstance(daily,dict) or daily.get("verified") is not True or daily.get("used_matchup")!=week:return out
                today=whole(daily["used_today"])
                if today>week:return out
                out["daily_used"]=today
                out["remaining_at_daily_cap"]=max(0,cap-today)
            else:out["remaining_at_matchup_cap"]=max(0,cap-week)
        vals=[out[k] for k in ("remaining_at_daily_cap","remaining_at_matchup_cap","remaining_at_season_cap") if out[k] is not None]
        out["remaining"]=min(vals) if vals else None
        out["limits_verified"]=True
        return out
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):return out
