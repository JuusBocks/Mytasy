"""Adaptive minutes and per-minute production estimates for ESPN points leagues."""

from dataclasses import dataclass
from math import exp, isfinite, sqrt


MINUTES = "40"
GAMES = "42"
STARTS = "41"
ACTIVE = {"ACTIVE", "NORMAL", "AVAILABLE"}
TRADITIONAL_STATS = {
    "0": "points", "1": "blocks", "2": "steals", "3": "assists", "6": "rebounds",
    "9": "personal_fouls", "11": "turnovers", "13": "field_goals_made",
    "14": "field_goals_attempted", "15": "free_throws_made", "16": "free_throws_attempted",
    "17": "three_pointers_made", "18": "three_pointers_attempted", "37": "double_doubles",
    "38": "triple_doubles", "40": "minutes", "41": "games_started", "42": "games_played",
}
HEALTH = {"ACTIVE": 0.98, "NORMAL": 0.98, "AVAILABLE": 0.99, "PROBABLE": 0.85,
          "QUESTIONABLE": 0.55, "DAY_TO_DAY": 0.55, "DTD": 0.55, "DOUBTFUL": 0.15,
          "OUT": 0.0, "INJURY_RESERVE": 0.0, "INJURED_RESERVE": 0.0, "SUSPENDED": 0.0}


def scoring_weights(scoring):
    if scoring.get("scoringType") != "H2H_POINTS":
        raise ValueError("This model supports head-to-head points leagues")
    if scoring.get("scoringEnhancementType", "NONE") != "NONE":
        raise ValueError("Nonlinear fantasy scoring is unsupported")
    weights = {}
    for item in scoring["scoringItems"]:
        key = str(item["statId"])
        points = float(item["points"])
        if item.get("pointsOverrides") or key in weights or not isfinite(points):
            raise ValueError("Unsupported or invalid scoring rule")
        weights[key] = points
    if not weights:
        raise ValueError("No verified ESPN scoring rules")
    return weights


def fantasy_points(stats, weights):
    return sum(weight * stats.get(stat_id, 0.0) for stat_id, weight in weights.items())


def stat_line(raw):
    line = {name: raw[stat] for stat, name in TRADITIONAL_STATS.items() if stat in raw}
    fga, fta = raw.get("14", 0), raw.get("16", 0)
    if fga > 0 and "13" in raw and "17" in raw:
        line["effective_field_goal_pct"] = round((raw["13"] + 0.5 * raw["17"]) / fga, 4)
    if fga + 0.44 * fta > 0 and "0" in raw:
        line["estimated_true_shooting_pct"] = round(raw["0"] / (2 * (fga + 0.44 * fta)), 4)
    return line


def season_windows(player, season, weights):
    split_names = {0: "season_to_date", 1: "espn_last_7_days", 2: "espn_last_15_days", 3: "espn_last_30_days"}
    results = {}
    for item in player["stats"]:
        if item.get("statSourceId") != 0 or item.get("scoringPeriodId") != 0:
            continue
        split = item.get("statSplitTypeId")
        if item.get("seasonId") == season and split in split_names:
            name = split_names[split]
        elif item.get("seasonId") == season - 1 and split == 0:
            name = "previous_season"
        else:
            continue
        raw = item.get("stats", {})
        if raw.get(GAMES, 0) < 1:
            continue
        line = stat_line(raw)
        fantasy = fantasy_points(raw, weights)
        line["fantasy_points_per_game"] = round(fantasy / raw[GAMES], 2)
        if raw.get(MINUTES, 0) > 0:
            line["fantasy_points_per_minute"] = round(fantasy / raw[MINUTES], 4)
        results[name] = {"season": item["seasonId"], "source": "ESPN FBA v3 player stats", "totals": line}
    return results


@dataclass(frozen=True)
class Sample:
    games: int = 0
    minutes: float = 0.0
    points: float = 0.0
    starts: int = 0

    @property
    def mpg(self):
        return self.minutes / self.games if self.games else 0.0

    @property
    def rate(self):
        return self.points / self.minutes if self.minutes else 0.0

    def without(self, newer):
        if newer.games > self.games or newer.minutes > self.minutes:
            return Sample()
        return Sample(self.games - newer.games, self.minutes - newer.minutes,
                      self.points - newer.points, max(0, self.starts - newer.starts))


def samples(player, season, weights):
    out = {}
    for stat in player["stats"]:
        if stat.get("statSourceId") != 0 or stat.get("scoringPeriodId") != 0:
            continue
        if stat.get("seasonId") not in (season, season - 1):
            continue
        raw = stat.get("stats", {})
        try:
            gp = int(raw.get(GAMES, 0))
            mins = float(raw.get(MINUTES, 0))
            score = fantasy_points(raw, weights)
            starts = int(raw.get(STARTS, 0))
        except (TypeError, ValueError):
            continue
        if gp > 0 and mins > 0 and isfinite(mins) and isfinite(score):
            out[(stat["seasonId"], stat["statSplitTypeId"])] = Sample(gp, mins, score, starts)
    return out


@dataclass(frozen=True)
class Projection:
    minutes: float
    rate: float
    play_probability: float
    sigma_minutes: float
    sigma_rate: float
    games: int
    recent_games: int
    baseline: float
    role_delta: float
    breakout: int
    regression_risk: int
    health: str
    evidence: tuple

    @property
    def mean(self):
        return self.play_probability * self.minutes * self.rate

    def draw(self, rng, game_shock):
        if rng.random() >= self.play_probability:
            return 0.0
        minutes = min(48.0, max(0.0, rng.gauss(self.minutes, self.sigma_minutes)))
        return minutes * (rng.gauss(self.rate, self.sigma_rate) + game_shock)

    def interval(self, rng, count=600):
        values = sorted(self.draw(rng, rng.gauss(0, 0.08)) for _ in range(count))
        return {name: round(values[int(q * (count - 1))], 2) for name, q in
                (("floor_p10", 0.1), ("median", 0.5), ("ceiling_p90", 0.9))}


def project(player, season, weights):
    grouped = samples(player, season, weights)
    year = grouped.get((season, 0), Sample())
    last_year = grouped.get((season - 1, 0), Sample())
    recent = grouped.get((season, 1), Sample())
    medium = grouped.get((season, 2), Sample())
    if recent.games > year.games or recent.minutes > year.minutes:
        recent = Sample()
    if medium.games < recent.games or medium.games > year.games or medium.minutes > year.minutes:
        medium = Sample()
    rest = year.without(medium if medium.games else recent)
    middle = medium.without(recent)
    if not year.games:
        return None
    # Pool disjoint samples. Opportunity can shift faster than per-minute skill.
    older_role = rest.mpg if rest.games >= 4 else middle.mpg or last_year.mpg or year.mpg
    delta = recent.mpg - older_role if recent.games else 0.0
    persistent = middle.games >= 3 and rest.games >= 4 and abs(middle.mpg - rest.mpg) >= 3 and (
        (middle.mpg - rest.mpg) * delta > 0
    )
    role_evidence = recent.games >= 3 and abs(delta) >= 4 and (persistent or abs(delta) >= 8)
    minutes_weights = (1.0 + min(abs(delta) / 6, 2) if role_evidence else 1.0,
                       1.0, 0.45 if role_evidence else 0.75, 0.25)
    rate_weights = (1.0, 1.0, 1.0, 0.4)
    windows = (recent, middle, rest, last_year)
    sample_counts = (recent.games, middle.games, rest.games, min(last_year.games, 12))
    weights_minutes = [n * w for n, w in zip(sample_counts, minutes_weights)]
    weights_rate = [n * w * row.mpg for n, w, row in zip(sample_counts, rate_weights, windows)]
    if not sum(weights_minutes) or not sum(weights_rate):
        return None
    minutes = sum(w * row.mpg for row, w in zip(windows, weights_minutes)) / sum(weights_minutes)
    rate = sum(w * row.rate for row, w in zip(windows, weights_rate)) / sum(weights_rate)
    health = (player.get("health") or "UNKNOWN").upper().replace("-", "_").replace(" ", "_")
    probability = HEALTH.get(health, 0.0)
    if player.get("injured") is True and health in ACTIVE:
        health, probability = "CONFLICTING", 0.0
    official = player.get("injury_evidence")
    if official:
        official_probability = HEALTH[official["status"]]
        if official_probability <= probability:
            health, probability = official["status"], official_probability
        if "minutes_cap" in official:
            minutes = min(minutes, official["minutes_cap"])
    sigma_minutes = max(3.0, minutes * 0.15) + abs(delta) * 0.25 + 4 / sqrt(year.games)
    sigma_rate = max(0.23, abs(rate) * 0.28)
    breakout = int(min(100, max(0, delta) * 7 * (1 - exp(-recent.games / 3)) + (18 if persistent and delta > 0 else 0)))
    prior_rate = rest.rate or last_year.rate or year.rate
    jump = max(0, recent.rate - prior_rate) if recent.games else 0
    regression = int(min(100, 30 / sqrt(max(1, recent.games)) + 50 * jump / max(0.5, abs(prior_rate))))
    evidence = (f"{year.games} season games", f"{recent.games} games in ESPN's shortest reported split",
                f"recent minutes change {delta:+.1f} versus the older sample",
                "persistent minutes shift" if role_evidence else "minutes regressed toward longer samples",
                f"availability estimate {health.lower()}")
    if official:
        evidence += (f'NBA injury evidence {official["status"].lower()} from {official["published_at"]}',)
    return Projection(minutes, rate, probability, sigma_minutes, sigma_rate, year.games,
                      recent.games, year.points / year.games, delta, breakout, regression, health, evidence)
