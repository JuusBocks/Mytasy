"""Run a read-only review from a local snapshot or historical demo."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from .analysis import report
from .demo import NOW, fixture
from .explain import explain

MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024


def briefing(snapshot, review):
    """Minimized shape: no team/league IDs, names, cookies or raw data."""
    mine, opponent = review['team']['id'], review['opponent']['id']
    period = snapshot['current_period']
    times = [game['start_ms'] for games in snapshot['schedule'].get(
        str(period), snapshot['schedule'].get(period, {})).values() for game in games
        if game.get('lockable') and not game.get('uncertain') and
        type(game.get('start_ms')) is int]
    observed = datetime.fromisoformat(review['as_of'])
    upcoming = [ms for ms in times if ms > observed.timestamp() * 1000]
    lock = datetime.fromtimestamp(min(upcoming)/1000, timezone.utc).isoformat() if upcoming else None
    action = review['decision']['action']
    fresh = review['freshness']['fresh']
    decision = ('BLOCKED' if not fresh else
                'HOLD' if action == 'HOLD' else 'RECOMMENDATION_ONLY')
    peer = review.get('competitor_activity') or {}
    counts = peer.get('league_top_season_adds') or []
    activity = {
        'status': peer.get('status', 'Unavailable'),
        'own_season_adds': (peer.get('own') or {}).get('season_adds'),
        'opponent_season_adds': (peer.get('opponent') or {}).get('season_adds'),
        'highest_league_count': max((t['season_adds'] for t in counts if t.get('season_adds') is not None), default=None),
        'own_remaining_acquisitions': peer.get('own_remaining'),
        'recent_peer_move_count': len(peer.get('recent_peer_moves') or []),
    }
    return {
        'schema': 1, 'source': 'ESPN NBA H2H points', 'observed_at': review['as_of'],
        'score': {'ours': review['scores'][mine], 'opponent': review['scores'][opponent]},
        'next_reported_league_game_utc': lock,
        'snapshot_retrieved_at': review['retrieved_at'],
        'decision': decision,
        'reason': (review['decision']['reason'] if fresh else 'The snapshot is stale or clock-inconsistent.'),
        'evidence_gap_count': len(review['issues']), 'recommendation_count': len(review['recommendations']),
        'acquisition_activity': activity,
        'live_write_supported': False, 'action_taken': False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--demo', action='store_true', help='Use a fixed, fictional matchup')
    source.add_argument('--snapshot', type=Path, help='Read a locally stored collector snapshot')
    parser.add_argument('--format', choices=('brief', 'report'), default='brief',
                        help='Brief omits team identifiers. Full reports are private.')
    parser.add_argument('--pretty', action='store_true',
                        help='Pretty-print JSON for humans; default is compact for scheduled handoffs.')
    parser.add_argument('--explain-with', choices=('openai', 'claude'),
                        help='Opt in to an external, potentially billed model request')
    parser.add_argument('--model', help='Model ID from the selected provider')
    args = parser.parse_args(argv)
    if bool(args.model) != bool(args.explain_with) or (args.explain_with and args.format != 'brief'):
        parser.error('Explanations require both --explain-with and --model and use only brief output.')
    try:
        if args.demo:
            snapshot, now = fixture(), NOW
        else:
            with args.snapshot.open('rb') as f:
                raw = f.read(MAX_SNAPSHOT_BYTES + 1)
            if len(raw) > MAX_SNAPSHOT_BYTES:
                raise ValueError('Snapshot is too large.')
            snapshot, now = json.loads(raw), datetime.now(timezone.utc)
        if not isinstance(snapshot, dict) or snapshot.get('schema') != 1:
            raise ValueError('Unsupported snapshot schema.')
        outcome = report(snapshot, now=now, iterations=400)
        result = outcome if args.format == 'report' else briefing(snapshot, outcome)
        if args.explain_with:
            try:
                result['explanation'] = explain(result, args.explain_with, args.model)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                result['explanation_status'] = 'unavailable'
        json.dump(result, sys.stdout, allow_nan=False, **({'indent': 2} if args.pretty else {'separators': (',', ':')}))
        print()
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        print(f'Review blocked ({type(exc).__name__}). Verify your inputs.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
