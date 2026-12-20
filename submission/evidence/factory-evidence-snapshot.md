# Factory evidence pack (source material for FACTORY.md and README.md)

The coordinator seat compiled these facts on 2026-12-19 from git, the Band room `8f4d51ff-8553-4511-bf68-09f850fe0a9b`, `band usage`, and harness output under `C:\Users\Orbit\Desktop\band-checks\`.

This file is not FACTORY.md. The participant guide asks the team to write `FACTORY.md` and `README.md` themselves.

## Seats

These come from the `mandates/` files at HEAD. Seat models were changed during the run, and git records each change.

| Seat | Final harness / model (mandate) | Earlier |
|---|---|---|
| coordinator | Claude / claude-opus-5-5 | — |
| implementer | Claude / Sonnet 5.5 | OpenCode: free deepseek model, then opencode/nemotron-3.5-lightning-free (commit c523ce1), then Claude Sonnet 5.5 (commit 6f28589) |
| reviewer | Claude / Haiku 5.5 | Claude Sonnet 5.5 until commit 6f28589 |

The guide asks for the harness name exactly as Band shows it (for example `Claude Code`) and the exact model id. `harness check` currently accepts the mandates as written.

## Accepted revisions and the checks behind them

Each stage is accepted at one commit, after an independent reviewer board task and the coordinator's own isolated harness run.

| Stage | Commit | Reviewer task / verdict | Coordinator final isolated run |
|---|---|---|---|
| 1 | fd2e487 | #3 ACCEPT; an earlier review rejected 285806c (DST closing-time bug), fixed in 8740f78 and fd2e487 | s1-coord-final-01: 120/120 |
| 2 | ce8028e | #3 ACCEPT at e46e99c; #4 ACCEPT at ce8028e (browser 54/54, API 39/39) | s2-coord-final-02 |
| 3 | 2084b71 | #6 ACCEPT (probes 204/204, regression 135/135 and 39/39, browser 54/54) | s3-coord-final-01: stage-1/2/3 claim 1/2/3 |
| 4 | 2f2af27 (supersedes ac6d7cb) | #8 ACCEPT at ac6d7cb (probes 94/94, regression 135/135, 39/39 and 204/204, browser 54/54); #10 ACCEPT at 2f2af27 (demo data at startup, demo on/off 13/13 and 12/12, demo UI 3/3, all regressions pass) | s4-coord-final-01 at ac6d7cb and s4-coord-final-03 at 2f2af27: stage-1/2/3/4 claim 1/2/3/4; stage-4 suites 120/120, 25/25, 7/7, 6/6 |

For stage 4, the coordinator also cross-checked the planner. It compared the service against an exhaustive optimum on 350 random instances (`band-checks\coord-planner-check\planner_xcheck.py`) and found 0 mismatches.

## How the factory caught bad work (real incidents)

1. **Stage 1, review rejection.** The reviewer rejected 285806c. On Berlin 2026-03-29, with hours 00:00–03:30, a 01:30 booking was accepted because the booking path used wall-clock time while the availability path used absolute time. The implementer fixed it in 8740f78 and fd2e487, and the reviewer re-accepted.
2. **Stage 2, broken UI edits.** The implementer's UI fix commits 8c1c86b, 0b22b5d and a8fdd4c contained JavaScript syntax errors. The root cause was that Band chat escapes `<` as `&lt;`, so code pasted from chat was corrupted. The factory adapted by passing handoff files plus a splice script instead, and the fix landed as 41df9b7.
3. **Stage 3, false "tests pass" claims.** On the free OpenCode model, the implementer claimed "53 tests pass" three times (765ac43, 7b97b16, b1a63e6). The coordinator's own server-plus-tests script (`s3-verify.sh`) showed 500s on every request (`NameError` and `KeyError`). The cause of the false passes was that the tests ran against an unrelated server already listening on 8080/8093. The coordinator rejected each claim with verbatim output. The owner then switched the implementer to Claude Sonnet 5.5, which rebuilt stage-3 correctly (86af78f).
4. **Stage 3, implementer loop.** The implementer wrote more than 40 scratch and "done" files to the Desktop. The coordinator moved them to `band-checks\implementer-scratch-s3\`, and the owner restarted the seat.
5. **Rule adopted after this run:** only verbatim output from the coordinator's verify script counts as test evidence.

## Human interventions in this run (relevant to the Autonomy criterion)

This room is a development run. It is not a clean dark-factory run. The owner intervened as follows:
- switched seat models twice;
- restarted and detached seats;
- asked for status;
- edited mandates (commits c523ce1, ce8028e and 6f28589);
- approved a "Stronger model" recovery choice.

Coordinator-side choices that a judge may read as non-band input:
- For the stage-2 UI fix, the coordinator wrote the exact replacement JavaScript block (`band-checks\handoff\s2-combo-block.js`) and a splice script, and the implementer applied them. Under "hand-built code does not count", that code came from the coordinator seat. It was still a seat in the room, not a human.

The guide says the judged run should be a fresh room and a fresh result repository, where each stage's dispatch is the only human input.

## Cost (Band `band usage rooms`, list-price estimates, not a bill)

Room 8f4d51ff…: 61.6M tokens, about $24.28 in total.

| Seat | Estimate |
|---|---|
| coordinator | $18.41 |
| reviewer | $4.26 |
| implementer | $1.61 |

The implementer figure covers only its tracked Claude session. Its OpenCode sessions are not attributed.

## Timeline (local time, from git, 2026-12-18/19)

| Time | Event |
|---|---|
| 12-18 15:50 | Mandates |
| 12-19 02:05 | Stage 1 brief |
| 02:28 | Stage 1 implementation |
| 02:45 | Stage 1 accepted |
| 03:07 | Stage 2 brief |
| 03:34 | Stage 2 implementation |
| 14:55 | Stage 2 fix |
| 04:58 | ce8028e commit (cherry-picked, so its date precedes 14:55) |
| 15:16 | Stage 3 brief |
| 16:16–16:36 | Failed stage-3 attempts |
| 17:07 | Model change |
| 17:43 | Stage 3 implementation |
| 17:44 | Stage 3 accepted |
| 18:49 | Stage 4 brief |
| 19:06 | Stage 4 implementation |
| ~21:45 (approximate, from the coordinator's notes; git commit time of ac6d7cb is 19:06) | Stage 4 accepted (ac6d7cb) |
| 22:4x | Demo data at startup (2f2af27), after the owner reported an empty UI |
| 12-20 ~01:30 | WSL hung (HCS_E_CONNECTION_TIMEOUT); the owner restarted the machine |
| 12-20 ~03:00 | 2f2af27 accepted (#10 and s4-coord-final-03) |

## Still required before submission (from `harness check`)

| Item | Status |
|---|---|
| `FACTORY.md` | Missing |
| `room.json` | Missing. The owner must download it from the Band console (Open in Band, then Download, then Download full session) and save it unchanged |
| `README.md` | A placeholder: a single UTF-16 line, `# tablekeeper-final` |
