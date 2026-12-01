#!/usr/bin/env bash
# usage-guard — stop named background Claude Code sessions when the account's 5-hour usage
# reaches a threshold, so one priority session (often on another machine) keeps the headroom.
#
# Source of truth: ~/.cache/claude-usage/five_hour.json, written by canary/canary_statusline.py
# on every statusline refresh of any session on this machine (account-wide number).
#
# Sessions are matched by name. They must be started as
#     claude [flags] -n <slug> -- "<first prompt>"
# so `claude .* -n <slug> --` finds them and never matches this script's own argv.
#
# Usage: usage-guard.sh [--at 90] <slug> [<slug> …]
#        (run detached: setsid -f nohup usage-guard.sh --at 95 build-a build-b >/dev/null 2>&1)
set -u
AT=90
[ "${1:-}" = "--at" ] && { AT="${2:?--at needs a number}"; shift 2; }
[ $# -ge 1 ] || { echo "usage: usage-guard.sh [--at N] <slug>…" >&2; exit 2; }
F="$HOME/.cache/claude-usage/five_hour.json"
LOG="$HOME/.cache/claude-usage/guard.log"
STALE=900   # ignore a usage reading older than 15 min (no session has refreshed it)
mkdir -p "$(dirname "$F")"
log(){ echo "$(date +%F_%T) $*" >> "$LOG"; }
pids_for(){ pgrep -f "claude .* -n $1 --" ; }
log "armed at ${AT}% for: $*"
while :; do
  alive=0; for s in "$@"; do [ -n "$(pids_for "$s")" ] && alive=1; done
  [ $alive -eq 0 ] && { log "all sessions gone, guard exits"; exit 0; }
  if [ -f "$F" ]; then
    read -r p ts < <(jq -r '"\(.used_percentage) \(.ts)"' "$F" 2>/dev/null)
    now=$(date +%s)
    if [ -n "${p:-}" ] && [ "${p%.*}" != "null" ] && [ $(( now - ${ts%.*} )) -lt $STALE ] \
       && awk -v p="$p" -v a="$AT" 'BEGIN{exit !(p>=a)}'; then
      for s in "$@"; do
        for pid in $(pids_for "$s"); do kill -TERM "$pid" 2>/dev/null && log "5h ${p}% ≥ ${AT}% → TERM $s pid $pid"; done
      done
      sleep 10
      for s in "$@"; do for pid in $(pids_for "$s"); do kill -KILL "$pid" 2>/dev/null && log "KILL $s pid $pid"; done; done
      command -v notify-send >/dev/null && notify-send -u critical "Usage guard" "5h usage ${p}% — stopped: $*"
      log "done, guard exits"; exit 0
    fi
  fi
  sleep 60
done
