# agent-harness

Small, boring tools that make coding agents (Claude Code, with Codex as a second builder) **stop
when the work is actually done, ask before data leaves the machine, and stay on the task they were
given.** All of it runs through Claude Code's hook and statusline interfaces: no model calls in the
hot path, no daemon. Each piece is one file you can read in a few minutes.

I run these every day on two Linux machines, with up to six agent sessions in parallel. The numbers
below come from their own logs.

> Built with AI assistance (Claude Code and Codex), designed and operated by me. Every design choice
> below is one I made after something broke, and I can explain each one.

| Piece | Hook | What it stops |
|---|---|---|
| [`hooks/gates-stop.sh`](hooks/gates-stop.sh) | `Stop` | The agent saying "done" while checks are still unrun |
| [`hooks/egress-guard.py`](hooks/egress-guard.py) | `PreToolUse` (Bash) | Data leaving the machine without a human seeing it |
| [`canary/`](canary/) | `UserPromptSubmit` + statusline | A long session drifting away from what it was asked to do |
| [`design-critic/`](design-critic/) | called by the builder | One model grading its own UI work |
| [`skills/tandem/`](skills/tandem/SKILL.md) | skill | Endless build/fix loops between two agents |
| [`usage-guard/`](usage-guard/usage-guard.sh) | watcher | Background agents using up the shared rate limit before the priority session can |

---

## 1. Gates: "done" means the checks ran

**Problem.** Agents end their turn with "all set!" when the build, the tests or the one edge case
you cared about were never run. Reminders in the prompt don't fix this: by the end of a long session
they've lost weight against everything else in context.

**Approach.** Before a multi-file task starts, the agent writes a `GATES.md` in the project root.
Each line is a checkbox, a **runnable** check command and the expected result
([example](examples/GATES.md)). A 13-line `Stop` hook counts open `- [ ]` boxes and returns
`{"decision": "block"}` with instructions until every box is `[x]` (ran and passed) or `[~]` (not
relevant, with a one-line reason). The check is a `grep`, so it costs no tokens and can't be talked
out of it.

**Why a file and not a prompt.** The file sits outside the context window, so it survives
compaction, and a human can read it to see what "done" meant. It also became the contract for the
tandem loop (below), where the gates are fixed before any code is written.

**In use** on multi-file builds since September 2026, including this repo (its own
`GATES.md` is git-ignored; the tests below are gate G3).

## 2. Egress guard: a tripwire, not a sandbox

**Problem.** With auto-approve on, an agent can `git push`, `scp` a folder, `curl -d` a file to a
webhook or run another agent CLI that sends code to a third party, all inside a long chain of
ordinary commands.

**Approach.** A `PreToolUse` hook on Bash classifies the command and turns anything that **sends**
data off the machine into a permission prompt (`permissionDecision: "ask"`). Downloads, local copies
and LAN/localhost destinations pass silently.

- **Command position.** A tool name only counts at the start of a command (after `|`, `;`, `&&`,
  `(` or a wrapper like `sudo`, `xargs`, `timeout`, `find -exec`). Quoted strings are blanked first.
  Version 1 matched anywhere and prompted on `grep -rn 'curl -X POST' docs/`; version 2 fixed that
  class of false positive.
- **Re-execution.** Strings the shell will run again (`bash -c '…'`, `eval "…"`) are scanned again
  as commands, so quoting alone can't hide a push.
- **Audit log.** Every match is written to `~/.cache/egress-guard/log` (mode 600) as JSON lines,
  with `Authorization`/`token=`/`key=` values masked.
- **Stated limit.** Deliberate obfuscation (`base64 -d | sh`, variable indirection) is out of
  scope. It catches accidents, not attackers; the sandbox is a separate layer.

**Numbers.** In the first 11 days of the audit log it asked 15 times: 6 remote copies, 5 agent-CLI
calls, 3 `curl` uploads, 1 raw socket, 1 inline Python POST. The test suite holds 16 commands that
must prompt, 8 that must not, and 3 LAN destinations that must pass but still be logged. Writing
those tests found a real bug: `Authorization: Bearer <token>` masked the word "Bearer" and logged
the token. It is fixed here.

## 3. Canary: objective capture + drift statusline

**Problem.** With several terminals open you lose track of what each one is doing, and long
sessions wander off from the original request without anyone noticing.

**Approach.** A `UserPromptSubmit` hook saves the **first real prompt** of every session as its
objective (a markdown note, Obsidian-compatible) and logs every later prompt with a timestamp.
The statusline compares keywords of that objective with the last ~12 transcript messages and shows
`LOCKED` (≥ 25 % overlap), `DRIFTING` (10–25 %) or `LOST` (< 10 %). It's a crude heuristic, on
purpose: zero tokens, it refreshes on every event, and it's a hint for the human, not a decision.

```
[HOSTNAME] ▍Add retry logic to the upload client · ▰▰▰▰▱ LOCKED 31% · gates 3/5
context ▰▰▰▱▱▱▱▱▱▱ 34% · 5h 23% · $0.42 · Opus // api-client
```

Line 2 is consumption: context window (yellow at 70 %, red at 85 %, where compaction starts to
hurt), the account's 5-hour rate-limit share and session cost. The statusline also writes that
5-hour share to `~/.cache/claude-usage/five_hour.json`, which `usage-guard` reads.

**Numbers.** 577 sessions captured since 27 Aug 2026.

## 4. Design critic: a different model grades the UI

**Problem.** A model reviewing its own UI tends to approve it, and agent-built pages share a
recognisable look: purple gradients, three feature cards, invented "10,000+ users" counters.

**Approach.** After each design round the builder (Opus) renders screenshots and calls
`design-critic.sh <repo> <round>`. That runs a **different** model (Fable) headless with
**read-only tools** (`Read,Glob,Grep`), no inherited settings or hooks and no session persistence.
It reads the brief, the brand contract, every screenshot, the code and its own previous review, then
prints a fixed-format verdict: `PASS` only with zero blockers and zero majors. The
[rubric](design-critic/CRITIC.md) lists 16 researched "vibe-coded" tells; an invented number or
fake testimonial is always a blocker.

**Why the isolation.** This came from an incident. A nested `claude -p`, run from a project
directory by another tool, picked up the global gates `Stop` hook and started editing the parent
project's `GATES.md` and README. The critic now runs from a scratch directory with
`--setting-sources ""`, the `CLAUDE*` env vars stripped and only read tools, so it can look but
can't touch anything.

**Numbers.** 38 critic rounds across 9 design loops (product sites, brand kits, one desktop tool).
All 9 reached `PASS`; the first `PASS` came at round 2–5 (median 3).

## 5. Tandem: Claude plans and verifies, Codex builds, with hard limits

**Problem.** Two agents in a build/fix loop can run forever, and the builder will happily report
its own tests as passing.

**Approach** ([skill](skills/tandem/SKILL.md)). Claude writes the spec and the `GATES.md`, then
**never writes implementation code**. Codex builds. After every Codex round Claude runs every gate
command itself, reviews the diff for gate-gaming (weakened tests, stubbed checks) and writes
`CORRECTIONS.md` with the exact failing output. Gates are frozen at plan time; new ideas go to a
"next run" list.

| Limit | Value |
|---|---|
| Max rounds | 5 Codex passes (1 build + 4 corrections) |
| Stall | 2 checks in a row with no newly passing gate |
| Regression | a gate that passed breaks and stays broken after 1 fix round |

On any limit it stops and reports. After round 3, persistent failures usually mean the spec is
wrong, not the code. For visual work the human is the reviewer and no agent's opinion of the
aesthetics ticks a gate.

## 6. Usage guard

**Problem.** Background build sessions and one priority session share one 5-hour rate limit. The
background ones can use it all up before the session that matters gets its turn.

**Approach.** `usage-guard.sh --at 95 slug-a slug-b` watches the usage file written by the canary
statusline. At the threshold it sends `TERM` (then `KILL`) to those named sessions only, logs it and
exits. A reading older than 15 minutes is ignored rather than trusted.

**Numbers.** Armed 4 times across 2 nights of parallel builds (13 and 20 Nov 2026). It fired all 4
times (at 94–99 % of the window) and stopped 11 sessions. The priority session was never on its
list, so it never touched it.

---

## Install

```bash
git clone https://github.com/gazzolaig-dev/agent-harness ~/agent-harness
# then merge examples/settings.json into ~/.claude/settings.json
```

Requirements: Claude Code, `bash`, `jq`, Python 3.10+. Optional: `codex` CLI (tandem), `notify-send`
(usage guard). Canary notes go to `~/.local/share/canary-vault` (override with `CANARY_VAULT`).

## Tests

```bash
uvx pytest -q tests     # 37 tests: each hook runs as a subprocess with the JSON Claude Code sends
```

## License

MIT
