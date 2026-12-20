# Stage 4 independent review: VERDICT ACCEPT

Commit: ac6d7cb36db9952e3554d26d83ac6c4f45615049 (main; feat(stage-4) on top of f125635)
Folder: stage-4/ in C:\Users\Orbit\Desktop\tablekeeper-final
Method: `git archive` of the exact commit into review-s4-ac6d7cb; four images built with docker from that copy (stage-4, stage-1, stage-2, stage-3); run with only `-e PORT` on 8091-8094.

## Checks
- Frozen folders: stage-1 vs fd2e487, stage-2 vs ce8028e, stage-3 vs 2084b71 — all `git diff` empty.
- My Stage 4 probes (s4_probes.py, 94/94 after fixing 6 probe bugs found on first run; see below): replan auth/validation/limits, considered set, accepted-terms capacity, no_feasible_plan, planning_limit (6 ok, 7 rejected), preview side-effect freedom, replay, apply errors and order, reassigned history, series repair with exceptions, other-restaurant closure, concurrent applies, series amend validation/stale/eligibility/no-op/precedence/atomicity/replay/concurrency, upgrade from real stage-1/2/3 exports (series with cancelled and exception members).
- Tie-break spot check: caps (2,2,2), party 2 closed on t_1 → assigned t_2 (rank 1). Pass.
- Stage-1 probes: 135/135 on stage-4 (and 135/135 on stage-1).
- Stage-2 API probes: 39/39 on stage-4.
- Stage-3 probes: 204/204 on stage-4.
- Browser regression (Chromium): 53/54 on the first run, 54/54 on a rerun. The one failure, "login wrong -> auth-error", is a fixed 700 ms wait in the probe. A control run on the stage-3 container also showed timing failures on the same probe, so I treat it as probe timing, not a stage-4 defect.
- Own isolated harness, `--stage 4 --mode isolated`, from WSL: stage 1 120/120, stage 2 25/25, stage 3 7/7, stage 4 6/6. Highest contiguous stage 4.

## Probe bugs found and fixed (all were probe errors, not service defects)
1. Availability check was inverted: booking A still occupies t_1, so t_1 must be unavailable.
2. PATCH-into-closed-table used a party of 6 on a cap-2 table, so the server correctly returned 422 party_exceeds_capacity first. Now uses a party-2 booking.
3. Move-into-closed-table targeted a date outside the closure.
4. Used an invalid date 2099-06-50.
5. Replay of an amend sent a different body (an extra unknown field). The server correctly returned 409 idempotency_key_reuse. Replay now sends an identical body.
6. Cancelling an occurrence bumps the series revision (spec: "Cancellation increments the series revision once"), so the probe's expected_revision was stale. Now reads the current revision.

## Findings
None at Critical, High, Medium or Low.

## Not verified
- The full graded suite (the harness runs shipped checks only).
- Planner outputs on large random inputs; only the limits and a few hand-built cases were checked.
- Browser probe timing flake is not fixed in the probe.
