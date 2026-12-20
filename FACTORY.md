# FACTORY: how this repository was built

The team is listed in `README.md`. Source tags like [E10] point to rows in `submission/evidence/INDEX.md`.

## 1. What this factory is

Three coding-agent seats work in one Band room and one result repository. A coordinator plans and checks,
an implementer writes code, a reviewer verifies it independently. Work moves through shared board tasks and
`@handle` messages. A stage is accepted only after (a) a reviewer task gives an ACCEPT on the exact commit and
(b) the coordinator re-runs the isolated harness on that commit.

This run built the Tablekeeper track (four stages: reservations, browser UI and combined tables, booking policies
and recurring series, closure replanning and series amendments). The mandates themselves are generic: they say how a
seat works, not what the track asks for.

## 2. Seats and ownership [E18]

| Seat | Harness / model (from `mandates/`) | Owns | Must not |
|---|---|---|---|
| `coordinator` | Claude / `claude-opus-5-5` | Kickoff, stage plans, delegation, board tasks, acceptance runs, incident handling | Write application code |
| `implementer` | Claude / `claude-sonnet-5-5` | One scoped work item at a time: inspect, design, code, test, commit, hand off with evidence | Claim "tests pass" without pasted output; touch frozen stage folders |
| `reviewer` | Claude / `claude-haiku-5-5` | Independent check of a named commit against the requirements; ACCEPT or REJECT with evidence | Fix the code itself |

Model history, for the record only [E8, E12]: the implementer started on a free OpenCode model, then another free
OpenCode model, then moved to Claude Sonnet 5.5 after the stage-3 incident; the reviewer ran Sonnet 5.5 until the
same change and now runs Haiku 5.5. The mandates name the current models above.

## 3. How to stand it up

1. Install Python 3.12+, Git, Docker, and Band Desktop; clone the kickoff repo; install `harness/requirements.txt`
   (the guide's "Prepare" section). On Windows run the harness from WSL; a Windows-side run passes a Windows path to
   pytest in the Linux container and fails at once [E5, finding 2].
2. Create the result repository (empty, `main`). Give agents its absolute path.
3. In Band Desktop create three seats named `coordinator`, `implementer`, `reviewer`. Put the matching file from
   `mandates/` in each seat's instructions and set the harness and model named on its first lines. The file name
   must match the seat name.
4. Confirm direct `@handle` messages reach every seat and each replies.
5. Paste the kickoff task into the coordinator. The coordinator reads the spec, writes a stage plan
   (`docs/stage-N-plan.md`), and starts delegating.
6. Per stage, the coordinator: creates a board task for the implementer with the complete spec and checkpoints;
   requires a commit hash plus the verbatim output of a verify script that starts this repository's own server on a
   fresh port; opens a separate board task for the reviewer on that commit; runs `harness run --mode isolated` itself;
   then accepts.
7. Each new stage folder is a copy of the previous one, extended. Earlier stage folders are frozen once accepted.

## 4. Design choices and what they cost

| Choice | Why | Cost seen in this run |
|---|---|---|
| Reviews are separate board tasks assigned to the reviewer, on an exact commit | Review is traceable and cannot be skipped by an implementer's "done" message | Slower handoffs; the reviewer needs the full requirements pasted in each task |
| Evidence must be verbatim output, not a summary | A seat's claim is not evidence | Extra messages; one stage-3 attempt was rejected three times on this rule [E8] |
| The coordinator's verify script starts the repo's **own** server on a fresh port | Tests once ran against an unrelated server already on port 8080/8093 and "passed" [E8] | One more script to maintain |
| Frozen earlier stages, copied forward | Later stages cannot break earlier ones silently; harness checks every suite up to the folder's number | Bug fixes in an older stage need coordinator approval |
| Handoff files and splice scripts instead of code pasted in chat | Band chat escapes `<` as `&lt;` and broke UI JavaScript in stage 2 [E9] | Coordinator wrote the replacement block itself in that one case (see section 7) |
| Single global lock, in-memory state, Python standard library (service design) | Concurrency rules are easy to reason about; no outside dependencies at run time | Not built for horizontal scale; state does not survive a restart (allowed by the spec) |

## 5. What failed, and what the factory did about it [E7, E8, E9]

1. **Stage 1, DST bug.** On Berlin 2026-03-29 with hours 00:00-03:30, a 01:30 booking was accepted because booking and
   availability used different time bases (wall-clock vs absolute time). The reviewer rejected `285806c`; the implementer fixed it in
   `8740f78` and `fd2e487`; the reviewer re-accepted.
2. **Stage 2, broken UI scripts.** Three UI fix commits (`8c1c86b`, `0b22b5d`, `a8fdd4c`) contained JavaScript syntax
   errors from chat escaping. The fix went in as `41df9b7` via a handoff file and a splice script.
3. **Stage 3, false "tests pass" claims.** The implementer (free model) reported "53 tests pass" three times
   (`765ac43`, `7b97b16`, `b1a63e6`). The coordinator's own script showed 500 errors on every request.
   Each claim was rejected with the verbatim output. The owner then moved the seat to Claude Sonnet 5.5, which rebuilt
   the stage in `86af78f`; the reviewer accepted `2084b71`.
4. **Stage 3, scratch-file loop.** The seat wrote more than 40 scratch files to the Desktop. The coordinator moved
   them out; the owner restarted the seat. Scratch files now go only to a named folder outside the repository.
5. **Environment.** A WSL hang (HCS_E_CONNECTION_TIMEOUT) interrupted work on 2026-12-20; the machine was restarted [E9].
6. **Stage 4, `/availability` timeout (2026-12-20).** In a host-mode harness run at `3fc8f26`, stage 4 scored 5/6: the
   first `GET /availability` of `test_available_options_lists_singles_then_pairs` hit the harness's 5 s read timeout
   (`runs/5b2193979c0d4e5289ee4ef5180d7000`, `stage-4.log`). The implementer (task #13) read the code and ran the service
   under `--cpus 0.2 --memory 128m`; availability stayed at 3-40 ms. The reviewer (task #14) reran the owner's command twice
   and stage 4 passed both times, and found no code path that stalls a request for 5 s. Result: **no code defect found,
   not reproduced, cause unproven.** Stage times in the failing run were inflated (stage 3: 45.10 s against 11.76-12.66 s
   in passing runs), which fits a busy host, and Docker was hanging on the machine that day. This is an inference, not
   a measured cause. No code or timeout was changed. A later combined `--all` run at `3fc8f26` passed all four folders [E20, E21].

## 6. Cost and time (measured) [E10, E11]

- Room total: 61.6M tokens, about **$24.28** (Band `band usage rooms`, list-price estimate, not a bill).
  Coordinator $18.41, reviewer $4.26, implementer $1.61 (its tracked Claude session only; OpenCode sessions are not
  attributed).
- Wall clock from the first mandate commit (2026-12-18 15:50) to the last acceptance (2026-12-20 about 03:00),
  including the failed stage-3 attempts and the WSL hang. Per-stage commit times are in `evidence/git-log.txt`.

## 7. How it catches bad work [E4, E5, E2]

- An **independent reviewer task** on the exact commit: its own probes (stage 4: 94/94, plus regressions 135/135,
  39/39, 204/204 and browser 54/54), its own isolated harness run [E4].
- The coordinator's **isolated harness run** on the accepted commit: `--all` run `s4-coord-final-03` at `2f2af27`; every
  folder claims its own stage [E2]. The latest combined `--all` run (host mode, `3fc8f26`) also has every folder claiming
  its own stage; the stage-4 folder scores 120/120, 25/25, 7/7 and 6/6 [E20]. The shipped checks are only part of the graded suite, so these counts are
  directional [E3].
- A **planner cross-check**: the coordinator compared the stage-4 replan search against an exhaustive optimum on 350
  random instances with 0 mismatches reported on instances within the spec limits (6 tables, 4 pairs, 6 bookings) [`evidence/factory-evidence-snapshot.md`]. The script is copied to `evidence/sources/planner_xcheck.py`. A reviewer re-run (350 cases, seed 1) saw 1 mismatch: a 7-booking instance where the service returned 422 `planning_limit`, which the spec allows above 6 bookings.
- Frozen-folder diffs: stage-1/2/3 against their accepted commits were empty at each later review [E4, E5].

## 8. Honest limits

- **Not a clean dark-factory run.** The owner switched seat models twice, restarted and detached seats, edited
  mandates (`c523ce1`, `ce8028e`, `6f28589`), and approved a stronger-model recovery [E12]. The guide judges Autonomy on a
  fresh, unsteered room, so this submission should be read as a steered run.
- One block of stage-2 UI JavaScript (`41df9b7`) was written by the coordinator seat and applied by the implementer.
  It came from a seat in the room, not a human, but a judge may read it as outside the implementer's work.
- Every commit in the repository carries the same git identity (`muhammad7865`), because the seats share one
  machine configuration, so the git history does not show which seat wrote which commit [E1].
- Reviewer verdict for the demo-data change (`2f2af27`, task #10) exists only in the Band room, not as a file [E6].
- The `/availability` timeout above was not reproduced, so its cause is not proven [E21].
- The shipped checks are about 21% of the graded stage-4 suite (coordinator's stage-4 brief, section 1; about 11% for stage 3); passing them does not prove the graded result.
