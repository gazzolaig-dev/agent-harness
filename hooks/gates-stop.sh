#!/usr/bin/env bash
# Stop hook: block ending the turn while GATES.md in the session's project
# has unchecked gates (unlazy-style acceptance ledger). Zero-token file scan.
input=$(cat)
dir=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null)
[ -z "$dir" ] && dir="$PWD"
f="$dir/GATES.md"
[ -f "$f" ] || exit 0
open=$(grep -cE '^[[:space:]]*[-*] \[ \]' "$f")
[ "$open" -gt 0 ] || exit 0
jq -n --arg n "$open" --arg f "$f" \
  '{decision: "block",
    reason: ("GATES.md has \($n) unchecked gate(s): \($f). For each open gate, run its CHECK command and mark it [x] only if the check actually passes. If a gate is not relevant to the current request, mark it [~] with a one-line note instead of [x]. Do not stop until every box is [x] or [~].")}'
