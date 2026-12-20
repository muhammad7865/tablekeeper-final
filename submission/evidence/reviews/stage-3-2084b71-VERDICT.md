# Stage 3 independent review: VERDICT ACCEPT

Commit: 2084b715b97d420aeffeda158b4149d8c45f2278 (main; feature 86af78f; RUN.md 2084b71)
Folder: stage-3/ in C:\Users\Orbit\Desktop\tablekeeper-final
Method: `git archive` of the exact commit into this folder; the stage-3, stage-1 and stage-2 images were built with docker and run with only `-e PORT`.

## Checks
- Frozen folders: `git diff fd2e487 -- stage-1` and `git diff ce8028e -- stage-2` are both empty.
- My stage-3 probe suite (s3_probes.py, after two reviewer fixes): 204/204. Includes imports of real stage-1 and stage-2 exports, series adoption on imports, token and retry survival, stage-3 export round trip, DST gap and repeat, and a 40-thread mixed load run with no overlapping confirmed bookings.
- Stage-1 probes (reviewer-probes/probes.py): 135/135 on stage-3; 135/135 on stage-1.
- Stage-2 API probes: 39/39 on stage-3; 39/39 on stage-2.
- Browser regression (Chromium, 54 checks): 54/54 on stage-3.
- Own isolated harness, `--stage 3 --mode isolated`, run from WSL because the Windows run passes a Windows path to pytest in the Linux container:
  - Run 2: stage 1 120/120, stage 2 25/25, stage 3 7/7, stage 4 4/6 (overshoot suite, expected to fail). Logs: harness-s3-wsl-2.
  - Run 1: stage 1 had one error, httpx.ReadTimeout in test_signup_rejections[short@...] (119/120). Not reproduced in run 2. Direct timing of the same signup on the same container: 0.01-0.07 s. Recorded as an unexplained environment flake.
- Spot checks: no-op PATCH and cancel inside the cutoff return 409 cutoff_passed; expected_revision null gives 422; a huge positive expected_revision gives 409 stale_revision; history and decision return 404 to another user; GET policies is in publication order.

## Findings
1. Low (not blocking, spec ambiguity): a non-string anchor_reference gives 400 malformed_request, while a string or boolean count gives 422 validation_failed. Stage-1 §5 says a wrong JSON type is 400; stage-3 says invalid series values including booleans are 422. Recommend one rule for all series fields.
2. Harness note: the harness passes a Windows path to pytest when run from Windows (`tablekeeper\test\stage_3`), so an isolated run from Windows fails at once. Run it from WSL.

## Not verified
- The Windows-side harness run (blocked by finding 2).
- The graded suite in full (the harness run covers the shipped checks only).
- Load beyond the 40-thread probe.
