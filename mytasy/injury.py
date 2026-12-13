"""Optional authoritative injury observations keyed by ESPN player ID."""

from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit

from .projection import HEALTH


def normalized_health(value):
    return (value or "UNKNOWN").upper().replace("-", "_").replace(" ", "_")


def official_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    return parsed.scheme == "https" and (host == "nba.com" or host.endswith(".nba.com"))


def apply_observations(snapshot, observations, now):
    """Retain ESPN's slot eligibility while applying newer participation evidence."""
    selected = {}
    for item in observations:
        status = normalized_health(item["status"])
        observed = datetime.fromisoformat(item["published_at"])
        if observed.tzinfo is None or status not in HEALTH or not official_url(item["source"]):
            raise ValueError("Invalid authoritative injury observation")
        if not 0 <= (now - observed).total_seconds() <= 12 * 3600:
            continue
        if item["season"] != snapshot["season"] or item["period"] != snapshot["current_period"]:
            continue
        pid = int(item["player_id"])
        if pid not in selected or observed > selected[pid][0]:
            selected[pid] = observed, item
        elif observed == selected[pid][0] and status != normalized_health(selected[pid][1]["status"]):
            raise ValueError(f"Conflicting official injury reports for player {pid}")
    data = deepcopy(snapshot)
    data["injury_evidence"] = []
    for key, player in data["players"].items():
        if int(key) not in selected:
            continue
        observed, item = selected[int(key)]
        status = normalized_health(item["status"])
        evidence = {"player": player["name"], "player_id": int(key), "status": status,
                    "source": item["source"], "published_at": observed.isoformat(),
                    "season": item["season"], "period": item["period"], "freshness": "current"}
        if "minutes_cap" in item:
            cap = float(item["minutes_cap"])
            if not 0 < cap <= 48:
                raise ValueError("Invalid injury minutes cap")
            evidence["minutes_cap"] = cap
        # Source disagreement stays visible. Never override ESPN's fantasy IR eligibility.
        player["injury_evidence"] = evidence
        data["injury_evidence"].append(evidence)
    return data
