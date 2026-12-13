"""Pure lineup optimizer; no network, secrets, or write operations.

Inputs must be validated by the caller. IR players are excluded and locked
players keep their exact existing slots. Scores represent expected fantasy
points for this scoring day, not season totals.
"""
from functools import lru_cache
from math import isfinite
from collections import Counter

def optimize(players, slots):
    counts = Counter(slots)
    instances = [(slot, i) for slot in dict.fromkeys(slots) for i in range(counts[slot])]
    if len({p['id'] for p in players}) != len(players):
        raise ValueError('Duplicate player ID')
    for p in players:
        if not isfinite(p['points']):
            raise ValueError('Non-finite projection')
    candidates = [p for p in players if not p.get('injured_reserve', False)]
    fixed = {}
    for p in candidates:
        if p.get('locked') and p['current_slot'] in counts:
            instance = next((s for s in instances if s[0] == p['current_slot'] and s not in fixed), None)
            if instance is None: raise ValueError('Too many locked players in slot')
            fixed[instance] = p
    available = [p for p in candidates if not p.get('locked')]
    remaining = [s for s in instances if s not in fixed]

    @lru_cache(None)
    def solve(i, used):
        if i == len(remaining):
            return (0.0, 0, 0, ())
        slot = remaining[i][0]
        best_score, best_kept, best_filled, best_assignment = solve(i + 1, used)
        best_assignment = (None,) + best_assignment
        for n, p in enumerate(available):
            if used & (1 << n) or slot not in p['eligible']:
                continue
            future, kept, filled, assignment = solve(i + 1, used | (1 << n))
            score = p['points'] + future
            candidate = (score, kept + int(p['current_slot'] == slot), filled + 1)
            if candidate > (best_score, best_kept, best_filled):
                best_score, best_kept, best_filled, best_assignment = *candidate, (p['id'],) + assignment
        return best_score, best_kept, best_filled, best_assignment

    score, _, _, assignment = solve(0, 0)
    def label(instance):
        slot, index = instance
        return slot if counts[slot] == 1 else f'{slot}#{index + 1}'
    return {'slots': {**{label(s):p['id'] for s,p in fixed.items()}, **{label(s):p for s,p in zip(remaining, assignment)}},
            'points': score + sum(p['points'] for p in fixed.values())}
