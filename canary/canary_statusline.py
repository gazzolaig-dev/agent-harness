#!/usr/bin/env python3
"""Canary statusline for Claude Code (v3).

Two lines, zero tokens, refreshed by Claude Code on every event:

  [HOSTNAME] ▍NAME what this terminal is doing · ▰▰▰▰▱ LOCKED 42% · gates 3/5
  context ▰▰▰▱▱▱▱▱▱▱ 34% · 5h 23% · $0.42 · Fable 5.1 // api-client

Line 1 = WHAT this terminal is doing: the session name (from `/rename` or the
auto title) or, failing that, the canary objective (the session's first prompt),
plus the drift meter against that objective, plus open GATES.md boxes.
Line 2 = CONSUMPTION: context window used (yellow ≥ 70 %, red ≥ 85 %, since
that is where compaction / token overconsumption starts), 5-hour rate-limit
share, estimated cost, model // project.

States: LOCKED (tracking), DRIFTING (wandering), LOST (off-objective),
CALIBRATING (not enough signal yet), STANDBY (no objective yet).
The hostname tag matters when the same synced tree runs on several machines:
it tells you which box a terminal is on.

Side effect: the account's 5-hour usage share is written to
~/.cache/claude-usage/five_hour.json so watchers (usage-guard.sh) can act on it.
"""
import json
import os
import re
import socket
import sys
from pathlib import Path

VAULT = Path(os.environ.get("CANARY_VAULT", Path.home() / ".local/share/canary-vault"))

STOPWORDS = set(
    """the and for with this that from have will your what when where which
    about into then than they them there here just like also been being would
    could should make take need want using used uses use file files code with
    claude please system machine build search keep track""".split()
)

# Palette — pink wordmark, orange for the model, warm text,
# alarm colors only where the signal degrades.
PINK = "\033[38;2;255;46;110m"     # #ff2e6e
ORANGE = "\033[38;2;255;122;46m"   # #ff7a2e
TEXT = "\033[38;2;217;210;204m"    # #d9d2cc
LABEL = "\033[38;2;143;135;152m"   # #8f8798
DIM = "\033[38;2;94;88;104m"       # #5e5868
YELLOW = "\033[38;2;255;194;77m"   # #ffc24d
RED = "\033[38;2;255;79;102m"      # #ff4f66
RESET = "\033[0m"

SEP = f" {DIM}·{RESET} "
NAME_MAX = 56


def meter(frac, color, cells=5):
    frac = max(0.0, min(1.0, frac))
    filled = max(0, min(cells, -(-int(frac * 100) // (100 // cells))))
    return f"{color}{'▰' * filled}{DIM}{'▱' * (cells - filled)}{RESET}"


def keywords(text):
    return {
        w
        for w in re.findall(r"[a-zA-Z_][a-zA-Z0-9_-]{3,}", text.lower())
        if w not in STOPWORDS
    }


def recent_texts(transcript_path, n=12):
    texts = []
    try:
        lines = Path(transcript_path).read_text().splitlines()[-200:]
    except Exception:
        return texts
    for line in lines:
        try:
            entry = json.loads(line)
        except Exception:
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    texts.append(block.get("text") or "")
    return texts[-n:]


def machine_tag():
    return (socket.gethostname().split(".")[0] or "?").upper()


def objective_body(sid):
    files = sorted(VAULT.glob(f"objectives/*-{sid}.md")) if sid else []
    if not files:
        return ""
    return files[0].read_text().split("---", 2)[-1]


def objective_snippet(body):
    return next(
        (
            line.strip()
            for line in body.splitlines()
            if line.strip() and not line.startswith(("#", "Log:"))
        ),
        "",
    )


def clip(s, n):
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def gates(cwd):
    if not cwd:
        return ""
    g = Path(cwd) / "GATES.md"
    if not g.exists():
        return ""
    try:
        lines = g.read_text().splitlines()
    except Exception:
        return ""
    open_ = sum(1 for l in lines if re.match(r"^\s*- \[ \]", l))
    total = sum(1 for l in lines if re.match(r"^\s*- \[[ x~]\]", l))
    if total == 0:
        return ""
    color = ORANGE if open_ == 0 else YELLOW
    return f"{LABEL}gates{RESET} {color}{total - open_}/{total}{RESET}"


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    sid = (data.get("session_id") or "")[:8]
    model = (data.get("model") or {}).get("display_name") or ""
    cwd = (data.get("workspace") or {}).get("current_dir") or data.get("cwd") or ""
    project = Path(cwd).name if cwd else ""

    # ---- line 1: WHAT this terminal is doing -------------------------------
    body = objective_body(sid)
    session_name = (data.get("session_name") or "").strip()
    if session_name:
        name = f"{TEXT}{clip(session_name, NAME_MAX)}{RESET}"
    elif body:
        name = f"{TEXT}{clip(objective_snippet(body), NAME_MAX)}{RESET}"
    else:
        name = f"{LABEL}STANDBY{RESET} {DIM}awaiting objective{RESET}"

    if not body:
        sig = ""
    else:
        objective_kw = keywords(body)
        recent_kw = keywords(" ".join(recent_texts(data.get("transcript_path") or "")))
        if not objective_kw or len(recent_kw) < 5:
            sig = f"{meter(0.0, DIM)} {LABEL}CALIBRATING{RESET}"
        else:
            overlap = len(objective_kw & recent_kw) / len(objective_kw)
            pct = f"{DIM}{int(overlap * 100)}%{RESET}"
            # meter saturates at the LOCKED range (~30 %)
            if overlap >= 0.25:
                sig = f"{meter(overlap / 0.30, ORANGE)} {TEXT}LOCKED{RESET} {pct}"
            elif overlap >= 0.10:
                sig = f"{meter(overlap / 0.30, YELLOW)} {YELLOW}DRIFTING{RESET} {pct}"
            else:
                sig = f"{meter(overlap / 0.30, RED)} {RED}LOST{RESET} {pct}"

    parts1 = [f"{DIM}[{RESET}{PINK}{machine_tag()}{RESET}{DIM}]{RESET} {PINK}▍{RESET}{name}"]
    if sig:
        parts1.append(sig)
    g = gates(cwd)
    if g:
        parts1.append(g)
    print(SEP.join(parts1))

    # ---- line 2: CONSUMPTION -----------------------------------------------
    ctx = data.get("context_window") or {}
    used = ctx.get("used_percentage")
    if used is None:
        ctx_part = f"{LABEL}context{RESET} {meter(0.0, DIM, 10)} {DIM}—{RESET}"
    else:
        used = float(used)
        color = RED if used >= 85 else YELLOW if used >= 70 else ORANGE
        warn = f" {RED}OVERCONSUMING{RESET}" if used >= 85 else ""
        ctx_part = f"{LABEL}context{RESET} {meter(used / 100, color, 10)} {color}{int(used)}%{RESET}{warn}"
    parts2 = [ctx_part]

    rl = (data.get("rate_limits") or {}).get("five_hour") or {}
    if rl.get("used_percentage") is not None:
        p = float(rl["used_percentage"])
        # Persist for watchers (usage-guard.sh): machine-local ~/.cache, account-wide number.
        try:
            import time
            out = Path.home() / ".cache" / "claude-usage" / "five_hour.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp")
            tmp.write_text(json.dumps({"used_percentage": p, "resets_at": rl.get("resets_at"), "ts": time.time()}))
            tmp.replace(out)
        except Exception:
            pass
        color = RED if p >= 85 else YELLOW if p >= 60 else LABEL
        parts2.append(f"{LABEL}5h{RESET} {color}{int(p)}%{RESET}")

    cost = (data.get("cost") or {}).get("total_cost_usd")
    if cost is not None:
        parts2.append(f"{DIM}${float(cost):.2f}{RESET}")

    if model or project:
        parts2.append(f"{ORANGE}{model}{RESET} {DIM}//{RESET} {LABEL}{project}{RESET}")
    print(SEP.join(parts2))


if __name__ == "__main__":
    main()
