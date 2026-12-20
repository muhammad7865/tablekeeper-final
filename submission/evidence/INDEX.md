# Evidence index

Every claim in the deck, video guide, README and FACTORY maps to a file below. Paths are relative to `submission/evidence/`
unless they start with `stage-`, `mandates/` or `docs/` (repo root). If a claim has no row here, it should not be in the pack.

## Claims and their proof

| ID | Claim | File(s) |
|---|---|---|
| E1 | Accepted revisions: stage-1 `fd2e487`, stage-2 `ce8028e`, stage-3 `2084b71`, stage-4 `2f2af27` (replaces `ac6d7cb`) | `git-log.txt`, `factory-evidence-snapshot.md` (table "Accepted revisions") |
| E2 | Final isolated harness run on `2f2af27`: all four folders claim their own stage | `harness/s4-coord-final-03.summary.json`, `harness/s4-coord-final-03.stage-4.report.json` (`"revision": "2f2af27d..."`, stages 1-4 `pass`) |
| E3 | Shipped-check counts for the stage-4 folder: suite 1 120/120, suite 2 25/25, suite 3 7/7, suite 4 6/6. These are the shipped checks only, about 21% of the graded suite for stage 4 (source: copy in `evidence/sources/stage-4-brief.md`, section 1) | `harness/s4-coord-final-03.stage-4-folder.suite-{1,2,3,4}.counts.json` |
| E4 | Independent reviewer ACCEPT for stage 4 at `ac6d7cb`: probes 94/94, regression 135/135, 39/39, 204/204, browser 54/54 (one probe-timing flake, rerun 54/54), own isolated harness 120/25/7/6 | `reviews/stage-4-ac6d7cb-VERDICT.md` |
| E5 | Independent reviewer ACCEPT for stage 3 at `2084b71`: probes 204/204, regression, browser 54/54 | `reviews/stage-3-2084b71-VERDICT.md` |
| E6 | Reviewer ACCEPT for the demo-data change at `2f2af27` (task #10: demo on/off 13/13 and 12/12, demo UI 3/3) | `factory-evidence-snapshot.md` (stage 4 row). The verdict text itself lives in the Band room on task #10; no VERDICT file for it exists locally |
| E7 | Bad result caught: stage-1 DST bug rejected by the reviewer, fixed in `8740f78` / `fd2e487` | `factory-evidence-snapshot.md` (incident 1), `git-log.txt` |
| E8 | Bad result caught: the implementer seat on a free OpenCode model claimed "53 tests pass" three times (`765ac43`, `7b97b16`, `b1a63e6`); the coordinator's own-server script showed 500s; seat moved to Claude Sonnet 5.5, stage 3 rebuilt in `86af78f` | `factory-evidence-snapshot.md` (incident 3), `git-log.txt` |
| E9 | Other incidents (broken UI JavaScript from chat escaping, scratch-file loop, WSL hang) | `factory-evidence-snapshot.md` (incidents 2, 4; timeline) |
| E10 | Room cost: 61.6M tokens, about $24.28 list-price estimate (coordinator $18.41, reviewer $4.26, implementer $1.61 for its tracked Claude session only) | `factory-evidence-snapshot.md` (section "Cost"), taken from `band usage rooms` |
| E11 | Timeline from 2026-12-18 15:50 (mandates) to 2026-12-20 ~03:00 (2f2af27 accepted) | `git-log.txt`, `factory-evidence-snapshot.md` (section "Timeline") |
| E12 | This room was not a clean dark-factory run: the owner switched models twice, restarted seats, edited mandates, approved a model change | `factory-evidence-snapshot.md` (section "Human interventions") |
| E13 | Implementer-side test counts: stage 3 87 tests, stage 4 113 then 118, each `OK` with 0 server tracebacks | `implementer-verification-claims.md` (quotes of the implementer's task comments) |
| E14 | App screenshots (stage-4 served from a fresh start with the bundled demo data): login, signed-in home, availability grid with combination cells, booking form, confirmation, lookup, 375 px mobile | `screenshots/01-login.png` ... `screenshots/07-mobile-375.png` |
| E15 | Manager replan preview works on a live service (the spec has no replan screen, so this is an API transcript) | `screenshots/08-replan-preview.json` |
| E16 | A fresh start lists three demo restaurants with no reset call | `fresh-start-restaurants.json` |
| E17 | `harness check` before the final files were added: only `FACTORY.md` and `room.json` were missing (after the final commit it reports ok: `harness-check-final.txt`) | `harness-check-output.txt` |
| E18 | Seat harness/model lines | `mandates/coordinator.md`, `mandates/implementer.md`, `mandates/reviewer.md` (first lines) |
| E19 | Demo logins, run command, `TABLEKEEPER_DEMO=0` switch | `stage-4/RUN.md` |
| E20 | Latest combined run, `harness run --all`, host mode, at `3fc8f26` (2026-12-20 13:42-13:50 UTC): all four folders claim their own stage; stage-4 folder 120/120, 25/25, 7/7, 6/6 | `harness/combined-all-01.summary.json`, `harness/combined-all-01.stage-4.report.json` |
| E22 | Reviewer's own combined run, `harness run --all`, host mode, at `03fcddae` (task #16): all four folders claim their own stage; stage-4 folder 120/120, 25/25, 7/7, 6/6 | `harness/reviewer-final-all-01.summary.json`, `harness/reviewer-final-all-01.stage-4.report.json` |
| E21 | Stage-4 `/availability` ReadTimeout in the owner's run (5/6 at `3fc8f26`): independent review found no code defect, not reproduced, cause unproven (likely host contention). Stage 3 took 45.10 s vs 11.76-12.66 s in passing runs | `reviews/stage-4-availability-timeout-VERDICT.md`; owner's run log `dark-factory-wearedevs/runs/5b2193979c0d4e5289ee4ef5180d7000/stage-4.log` (outside this repo) |

## How the screenshots were made

- Service: `stage-4` started from a fresh process with default settings (demo data on), no reset.
  `python -u app.py` with `PORT=8095`, run natively on Windows Python.
  **Not Docker.** The Docker daemon did not answer (`docker version` hung for over 25 s) when the pack was made, so these
  screenshots are from the same code run natively, not from the container. The container was built and run by the
  harness (`s4-coord-final-03`) and by the reviewer for E4/E5; that is the Docker evidence.
- Browser: Playwright (Python) with its Chromium, headless, 1280x900 (mobile shot 375x812).
- Command: `python submission/evidence/capture_screenshots.py http://127.0.0.1:8095 submission/evidence/screenshots`
  (script is in this folder; it also writes `08-replan-preview.json`).
- Dates in the screenshots follow the system clock on 2026-12-20 (search day = today + 4 days).

## Band-room screenshots the owner must take (the agents cannot capture the Band UI)

1. Room overview with the three seats visible.
2. The shared board with a stage task (for example #5 or #7) and its comments.
3. One handoff message where the implementer posts a commit hash and verify output.
4. One reviewer verdict: the stage-1 REJECT (DST) or a stage ACCEPT, with the task visible.
5. The coordinator rejecting a false "tests pass" claim (stage 3, task #5).

## Not in this folder

- Docker-run screenshots: not possible while the daemon was unresponsive; rerun `capture_screenshots.py` against a container if wanted.
