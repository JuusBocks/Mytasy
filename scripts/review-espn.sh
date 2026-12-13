#!/bin/sh
# Usage: review-espn.sh SEASON LEAGUE TEAM /absolute/private/run-directory
# Provide ESPN_S2 and ESPN_SWID through the scheduler's secret store.
set -eu
umask 077
if [ "$#" -ne 4 ]; then
  printf 'Usage: %s SEASON LEAGUE TEAM ABSOLUTE_PRIVATE_RUN_DIR\n' "$0" >&2
  exit 2
fi
for n in "$1" "$2" "$3"; do
  case "$n" in ''|*[!0-9]*) printf 'Season, league and team must be integers.\n' >&2; exit 2;; esac
done
case "$4" in /*) ;; *) printf 'Run directory must be an absolute path.\n' >&2; exit 2;; esac
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
out=$4
mkdir -p "$out"
tmp=$(mktemp -d "$out/.review.XXXXXX")
cleanup() { rm -f -- "$tmp/snapshot.json"; rmdir -- "$tmp"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$repo"
python_bin=${PYTHON:-python3}
"$python_bin" -m mytasy.collector --season "$1" --league "$2" --team "$3" \
  --timezone "${MYTASY_TIMEZONE:-America/New_York}" > "$tmp/snapshot.json"
# Return a fresh briefing only on success; no old result is automatically resent.
"$python_bin" -m mytasy --snapshot "$tmp/snapshot.json"
