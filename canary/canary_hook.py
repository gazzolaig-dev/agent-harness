#!/usr/bin/env python3
"""Canary hook — runs on UserPromptSubmit.

First real prompt of a session becomes the objective note (the canary
baseline); every prompt is appended to the session log. No model involvement.
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

# Markdown vault (Obsidian-compatible). Override with CANARY_VAULT.
VAULT = Path(os.environ.get("CANARY_VAULT", Path.home() / ".local/share/canary-vault"))
OBJECTIVES = VAULT / "objectives"
LOGS = VAULT / "logs"


def main():
    # Headless helper sessions (e.g. `claude -p` run by another hook) set
    # CANARY_SKIP=1 so they don't create objective/log notes of their own.
    if os.environ.get("CANARY_SKIP"):
        return
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    session = data.get("session_id") or "unknown"
    sid = session[:8]
    prompt = (data.get("prompt") or "").strip()
    if not prompt:
        return
    cwd = data.get("cwd") or ""
    project = Path(cwd).name or "unknown"
    now = datetime.now()
    day = now.strftime("%Y-%m-%d")

    OBJECTIVES.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)

    has_objective = any(OBJECTIVES.glob(f"*-{sid}.md"))
    log = LOGS / f"{day}-{sid}-log.md"

    # Slash commands can't be an objective, but they do get logged.
    if not has_objective and not prompt.startswith("/"):
        (OBJECTIVES / f"{day}-{sid}.md").write_text(
            f"""---
title: Objective {sid}
session: {session}
created: {day}
cwd: {cwd}
type: objective
tags: [objective, {project}]
---

# Objective — {sid}

{prompt}

Log: [[{day}-{sid}-log]] · Project: [[{project}]]
"""
        )

    if not log.exists():
        log.write_text(
            f"""---
title: Log {sid}
session: {session}
created: {day}
type: log
tags: [log, {project}]
---

# Session log — {sid}

Objective: [[{day}-{sid}]] · Project: [[{project}]]

"""
        )
    with log.open("a") as f:
        one_line = " ".join(prompt.split())[:500]
        f.write(f"- **{now.strftime('%H:%M')}** {one_line}\n")


if __name__ == "__main__":
    main()
