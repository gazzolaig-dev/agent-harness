#!/usr/bin/env bash
# design-critic — a second model reviews one design round of a repo, headless and read-only.
# The builder agent calls it after every round; the verdict lands in <repo>/design-review/round-<n>.md
# and one line is appended to <repo>/design-review/LOG.md.
#
# Usage: design-critic.sh <repo> <round> [focus note…]
#
# Isolation (why each flag is there):
#   - cwd is a scratch dir OUTSIDE the project tree and --setting-sources "" → the nested
#     `claude -p` does not load the parent's hooks/settings (a nested session that inherits a
#     UserPromptSubmit or Stop hook can recurse or block forever).
#   - CLAUDE* env vars are stripped for the same reason.
#   - --tools "Read,Glob,Grep" → the critic can look but cannot edit or run anything.
#   - --no-session-persistence → reviews don't pollute the session list.
# Env: CRITIC_MODEL (default fable), DESIGN_CRITIC_TEMPLATE (default CRITIC.md next to this
#      script), CRITIC_EXTRA_DIRS (colon-separated read-only dirs, e.g. a skills library).
set -u
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
repo="$(readlink -f "${1:?usage: design-critic.sh <repo> <round> [focus]}")"; round="${2:?round}"; shift 2; focus="${*:-none}"
[ -d "$repo" ] || { echo "no such repo: $repo" >&2; exit 2; }
case "$round" in ''|*[!0-9]*) echo "round must be a number: $round" >&2; exit 2;; esac
tpl="${DESIGN_CRITIC_TEMPLATE:-$here/CRITIC.md}"
[ -f "$tpl" ] || { echo "missing critic template: $tpl" >&2; exit 2; }
outdir="$repo/design-review"; mkdir -p "$outdir"
out="$outdir/round-$round.md"
shots="$outdir/shots/round-$round"
[ -d "$shots" ] || { echo "no screenshots at $shots — the builder must render shots first" >&2; exit 3; }
n=$(find "$shots" -name '*.png' | wc -l); [ "$n" -gt 0 ] || { echo "no .png in $shots" >&2; exit 3; }
run="${XDG_CACHE_HOME:-$HOME/.cache}/design-critic/run"; mkdir -p "$run"
for v in $(compgen -e | grep '^CLAUDE'); do unset "$v"; done
extra=(); IFS=: read -ra dirs <<< "${CRITIC_EXTRA_DIRS:-}"; for d in ${dirs[@]+"${dirs[@]}"}; do [ -d "$d" ] && extra+=(--add-dir "$d"); done
prev=$((round-1)); prompt="$(sed -e "s|{{REPO}}|$repo|g" -e "s|{{ROUND_PREV}}|$prev|g" -e "s|{{ROUND}}|$round|g" -e "s|{{FOCUS}}|$focus|g" "$tpl")"
echo "design-critic: $repo round $round ($n shots) → $out" >&2
( cd "$run" && claude -p --model "${CRITIC_MODEL:-fable}" --setting-sources "" --no-session-persistence \
    --tools "Read,Glob,Grep" --add-dir "$repo" ${extra[@]+"${extra[@]}"} -- "$prompt" < /dev/null ) > "$out" 2> "$outdir/round-$round.stderr"
rc=$?
if [ $rc -ne 0 ] || ! grep -q '^VERDICT:' "$out"; then
  echo "design-critic: FAILED rc=$rc (no VERDICT line); see $outdir/round-$round.stderr" >&2; exit 4
fi
grep -m1 '^VERDICT:' "$out" >&2
echo "$(date +%F_%T) $(basename "$repo") round=$round $(grep -m1 '^VERDICT:' "$out")" >> "$outdir/LOG.md"
exit 0
