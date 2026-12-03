---
name: tandem
description: Orchestrate the Claude↔Codex build loop — Claude plans and verifies, Codex (codex exec) builds and corrects — until all gates pass or hard loop limits hit. ONLY when the user explicitly asks for the loop ("/tandem", "codex loop", "have codex build it") — never auto-start it because a task looks big.
---

# Tandem — Claude orchestrates, Codex builds

**Activation is opt-in per task:** the loop runs only on tasks the user explicitly asks it for. A big or Codex-suited task is NOT a reason to start tandem on your own — build normally (or ask) unless the user invoked the loop.

Roles are strict: **Claude never writes implementation code** during a tandem run. Claude plans, specs, verifies, and directs. Codex builds and corrects. If the loop exhausts its limits, Claude reports and the user decides — Claude does not silently take over the coding.

Prerequisite: `codex login` completed (if `codex exec` fails with an auth error, stop and ask the user to run `! codex login`). Must run inside a git repo — if the project isn't one, ask before `git init`.

## Phase 0 — Plan (with the user)

1. Agree the objective with the user. Then write two files in the project root:
   - **`TANDEM.md`** — the spec Codex builds from: objective, constraints, stack, file layout expectations, explicit non-goals. Header carries loop state: `Round: 0/5`.
   - **`GATES.md`** — standard gates discipline: each gate is `- [ ]` + a *runnable* check command + expected result. These gates ARE the definition of done.
2. **Scope freeze:** gates are fixed at plan time. Mid-loop ideas (the user's or Claude's) go to a `## Next run` list in TANDEM.md, never into the current loop.
3. Snapshot for revertibility: `git checkout -b tandem/<slug>` (or commit a checkpoint if already on a work branch).

## Phase 1 — Build (Codex round 1)

```bash
cd <project> && codex exec --sandbox workspace-write \
  "Read TANDEM.md (spec) and GATES.md (definition of done) in this directory. Implement the spec so every gate command passes. Do not edit GATES.md or TANDEM.md. Run the gate commands yourself before finishing."
```
- Run with `run_in_background` — builds can be long; watch output as it streams.
- The egress guard will prompt (Codex phones OpenAI) — expected, never bypass. If prompts per round get tiresome, the user can allowlist `codex exec` in the guard config themselves.

## Phase 2 — Check (Claude, after every Codex round)

1. Run **every** gate command yourself. Never trust Codex's own claim that gates pass.
2. Review `git diff` for: scope creep, secrets/egress, gate-gaming (e.g. tests weakened, checks stubbed), and glaring quality issues.
3. Update GATES.md: tick `[x]` only for checks you ran and saw pass.
4. **All gates pass →** DONE: commit on the tandem branch, summarize for the user, archive TANDEM.md (delete GATES.md or leave fully ticked). Loop ends.
5. **Otherwise →** write `CORRECTIONS.md`: one entry per failing gate with the *observed* command output, plus review findings. Direct, specific instructions — Codex fixes faster with exact failure text than with vibes. Bump `Round: N/5` in TANDEM.md.

## Design tasks — the human is the main reviewer

When the objective is visual/design (UI look, layout, styling, branding, "make it pretty"), the review seat changes: **The user judges the visuals, not Claude and never Codex.** Machine-judged aesthetics burn tokens on guesses; the user's eye is free and authoritative.

- Split GATES.md at plan time: **mechanical gates** (build passes, lint, server starts, no console errors) keep runnable check commands and Claude verifies them as usual; **visual gates** are written `- [ ] Human approves: <screen/aspect>` and only the user's explicit word ticks them.
- Phase 2 for a design round: Claude checks the mechanical gates, then **stops and hands the result to the user** — exact command/URL to see it, or a screenshot. No CORRECTIONS.md about aesthetics is ever written from Claude's or Codex's own judgment.
- The user's feedback becomes CORRECTIONS.md (near-verbatim — their words beat paraphrase) and drives the next Codex round.
- Time waiting on the user is free: the round counter counts Codex passes only, and the stall/regression triggers are suspended while a round sits waiting for their review.

## Phase 3 — Correct (Codex rounds 2..5)

```bash
cd <project> && codex exec resume --last \
  "Read CORRECTIONS.md and fix every item. Re-run the gate commands from GATES.md yourself before finishing. Do not touch anything outside the correction scope."
```
`resume --last` keeps Codex's session context across rounds. Back to Phase 2.

## Hard loop limits — no silent extensions

| Limit | Value | Trigger |
|---|---|---|
| Max rounds | **5** Codex passes total (1 build + 4 corrections) | Counter in TANDEM.md header |
| Stall | **2** consecutive checks with zero newly-passing gates | Loop isn't converging |
| Regression | A previously-passing gate breaks and stays broken after **1** fix round | Codex is thrashing |

On any limit: **STOP**. Report to the user: gates passing/failing, rounds spent, a diagnosis (after round 3, persistent failures usually mean the *spec* is wrong, not the code), and options — (a) revise TANDEM.md and start a fresh loop, (b) the user grants N explicit extra rounds, (c) Claude finishes by hand (only on the user's explicit say-so), (d) abandon: `git checkout` back off the tandem branch.

Rationale for 5/2: convergent fixes land in rounds 1–3; rounds beyond that on a bad spec only burn Codex credits (each round costs real usage budget — surface the round counter in every status update).

## Ground rules

- Claude's check rounds are free-ish (this session); Codex rounds cost credits — never spend a round on something a check message could clarify.
- One tandem loop per project at a time. CORRECTIONS.md and TANDEM.md are loop-scoped scratch — clean them up when the loop ends.
- Gates discipline still applies to the session itself: the GATES.md written in Phase 0 doubles as the session's Stop-hook gate file. That is intentional — the session literally cannot claim "done" while gates are open.
