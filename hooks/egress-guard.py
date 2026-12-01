#!/usr/bin/env python3
"""Egress guard: PreToolUse hook on Bash.

Detects commands that send data OFF this machine (uploads, deploys, pushes,
remote copies) and turns them into an explicit permission prompt. Approving
the prompt lets the original command proceed (the auto-retry). Local/LAN
traffic and plain downloads pass silently.

v2 matching (2026-09-10): a tool name only counts when it sits in COMMAND
POSITION — start of line/subshell, after | ; & ` ( or a wrapper such as
sudo/xargs/timeout/find -exec — and quoted strings are blanked out before
matching, so grep/sed/awk/tr patterns that merely MENTION nc/ftp/curl no
longer trip the guard. Strings the shell re-executes (sh -c '...',
eval "...") are re-scanned as commands, so quoting alone cannot hide a
real egress command. This guard is a tripwire for accidental egress, not
a sandbox: deliberately obfuscated commands (base64|sh, variable
indirection) were never reliably caught, in v1 or v2.
"""
import json
import re
import sys

try:
    payload = json.load(sys.stdin)
except Exception:
    sys.exit(0)

if payload.get("tool_name") != "Bash":
    sys.exit(0)

cmd = payload.get("tool_input", {}).get("command", "") or ""

# --- command-position anchor ----------------------------------------------
# A tool name is only an invocation if it follows a shell boundary,
# optionally via wrapper commands that pass through to another command.
WRAPPER = r"(?:sudo|doas|env|command|exec|nohup|nice|ionice|setsid|stdbuf|strace|ltrace|time|timeout|xargs|watch)"
CMD_POS = (
    r"(?:^|[|;&`(\n]\s*|-exec(?:dir)?\s+)"
    r"(?:" + WRAPPER + r"\s+(?:-\S+\s+|\w+=\S*\s+|\d\S*\s+)*)*"
)

QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")

# --- egress detectors ------------------------------------------------------
# (label, tool-name regex, payload regex or None, payload surface)
# The tool name must match at CMD_POS in the quote-stripped command.
# The payload regex (extra evidence like flags/destinations) is checked on
# "stripped" text normally, or "raw" when the evidence may be inside quotes
# (rsync/scp destinations, s3:// URLs, inline python/node code).
RULES = [
    ("curl upload", r"curl",
     r"curl\b[^|;&]*(\s-X\s*(POST|PUT|PATCH)\b|\s-(d|F|T)\b|--(data|data-binary|data-raw|data-urlencode|form|upload-file|json)\b)", "stripped"),
    ("wget upload", r"wget",
     r"wget\b[^|;&]*(--post-(data|file)\b|--method[= ](post|put))", "stripped"),
    ("remote copy", r"scp|sftp", None, ""),
    ("remote copy", r"rsync", r"rsync\b[^|;&]*(\S+@\S+:|::)", "raw"),
    ("raw socket", r"nc|ncat|netcat|socat|telnet|ftp", None, ""),
    ("git push", r"git", r"git\b[^|;&]*\b(push|send-email)\b", "stripped"),
    ("package publish", r"npm|yarn|pnpm|cargo|gem|flit",
     r"(npm|yarn|pnpm|cargo|gem|flit)\b[^|;&]*\bpublish\b", "stripped"),
    ("package publish", r"twine", r"twine\b[^|;&]*\bupload\b", "stripped"),
    ("deploy CLI", r"vercel|netlify|wrangler|railway|surge", None, ""),
    ("deploy CLI", r"fly|flyctl|firebase|sam|cdk|terraform|pulumi",
     r"(fly|flyctl|firebase|sam|cdk|terraform|pulumi)\b[^|;&]*\b(deploy|apply|up)\b", "stripped"),
    ("github write", r"gh",
     r"gh\b[^|;&]*\b(pr\s+create|release\s+(create|upload)|gist\s+create|repo\s+create)\b|gh\s+api\b[^|;&]*-(X|-method)[= ]*(POST|PUT|PATCH|DELETE)", "stripped"),
    ("cloud storage", r"aws|gsutil|rclone",
     r"aws\s+s3\b[^|;&]*\b(cp|sync|mv)\b[^|;&]*s3://|gsutil\b[^|;&]*\b(cp|rsync|mv)\b[^|;&]*gs://|rclone\b[^|;&]*\b(copy|sync|move|copyto)\b[^|;&]*\s\S+:", "raw"),
    ("AI agent egress", r"codex",
     r"codex\b(?!(\s+-\S+)*\s+(login|logout|--version|--help|help)\b)", "stripped"),
    ("mail", r"sendmail|mailx?|mutt|msmtp", None, ""),
    ("inline http post", r"python[0-9.]*|node",
     r"(python[0-9.]*\s+-c|node\s+(-e|--eval))\b.*(requests\.(post|put|patch)|\.post\(|urlopen\([^)]*data|XMLHttpRequest|fetch\()", "raw"),
]

# hosts considered "this machine / this network" — never prompt for these
PRIVATE_HOST = re.compile(
    r"^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|::1|10\.\d+\.\d+\.\d+"
    r"|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+"
    r"|[\w-]+\.(local|lan|internal|home\.arpa))$",
    re.I,
)


def hosts_in(command: str):
    found = re.findall(r"https?://([^/\s:'\"]+)", command)
    found += [m.split(":")[0].split("@")[-1] for m in re.findall(r"\b[\w.-]+@([\w.-]+):", command)]
    return found


def shell_payloads(text: str):
    """Quoted strings the shell will re-execute as commands."""
    out = []
    for m in re.finditer(r"\b(?:ba|z|da|a|k)?sh\b[^|;&`]*?-c\s+(?:'([^']*)'|\"([^\"]*)\")", text):
        out.append(m.group(1) or m.group(2) or "")
    for m in re.finditer(r"\beval\s+(?:'([^']*)'|\"([^\"]*)\")", text):
        out.append(m.group(1) or m.group(2) or "")
    return out


def scan(text: str, depth: int = 0):
    if depth > 3 or not text.strip():
        return []
    stripped = QUOTED.sub(" q ", text)
    found = []
    for label, names, extra, surface in RULES:
        if not re.search(CMD_POS + r"(?:" + names + r")\b", stripped, re.I | re.M):
            continue
        if extra is not None:
            hay = text if surface == "raw" else stripped
            if not re.search(extra, hay, re.I):
                continue
        found.append(label)
    for sub in shell_payloads(text):
        found += scan(sub, depth + 1)
    return found


# --- audit log ---------------------------------------------------------------
# Append-only JSON lines in ~/.cache/egress-guard/log (dir 700, file 600) for every
# command the detectors matched: "ask" (prompt shown) or "pass-local" (LAN/localhost).
# The hook only sees its own decision, not the user's answer. Never prints (stdout is the
# hook response), never raises. Obvious secrets in the command are masked.
def log(decision, matches, hosts):
    try:
        import os, time
        d = os.path.expanduser("~/.cache/egress-guard")
        os.makedirs(d, mode=0o700, exist_ok=True)
        c = re.sub(r"(?i)(authorization:\s*(?:bearer\s+|basic\s+|token\s+)?|bearer\s+|token=|x-api-key:\s*|password=|passwd=|secret=|key=)[^\s'\"&]+", r"\1<masked>", cmd)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "decision": decision, "matches": matches,
               "hosts": sorted(set(hosts)), "session": payload.get("session_id", ""),
               "cwd": payload.get("cwd", ""), "command": c[:600]}
        fd = os.open(os.path.join(d, "log"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


matches = list(dict.fromkeys(scan(cmd)))
if not matches:
    sys.exit(0)

hosts = hosts_in(cmd)
# only skip the prompt when we can SEE a host and every host is local/LAN
if hosts and all(PRIVATE_HOST.match(h) for h in hosts):
    log("pass-local", matches, hosts)
    sys.exit(0)

log("ask", matches, hosts)
dest = ", ".join(sorted(set(hosts))) if hosts else "destination not identifiable from command"
reason = (
    f"EGRESS GUARD — this command sends data off your machine "
    f"[{'; '.join(matches)}] → {dest}. Approve to run it, deny to block."
)
print(json.dumps({
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": reason,
    }
}))
