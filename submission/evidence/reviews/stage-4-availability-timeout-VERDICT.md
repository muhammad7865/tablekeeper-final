# Review: stage-4 /availability ReadTimeout, independent verification (task #14)

Repository: C:\Users\Orbit\Desktop\tablekeeper-final, revision 3fc8f26 (no code changed by #13; no new commit).
Reviewer: reviewer seat (Claude Haiku 5.5).

## Decision: ACCEPT the classification as "no code defect found; not reproduced". Not proven as host contention.

The implementer's classification (test/environment issue, host contention) is consistent with everything I checked. I did not reproduce the 5 s timeout, and I did not prove its cause.

## Evidence

### Owner's failing run (`runs\5b2193979c0d4e5289ee4ef5180d7000\stage-4.log`)
- `1 failed, 5 passed in 26.04s`. The failing call is the first `GET /availability` of `test_available_options_lists_singles_then_pairs` (test_sample.py:51-58), raising `httpcore.ReadTimeout` at the harness timeout.
- Other stages in the same run were inflated: stage 3 45.10 s vs 11.76-12.66 s in passing runs; stage 2 76.9 s vs 53.0-53.8 s; stage 4 26.04 s vs 9.3-12.0 s when passing. The whole run was slow, not only one request.

### Independent reruns of the owner's command (same revision, harness from `dark-factory-wearedevs\.venv`)
| Run | Output folder | Result |
|---|---|---|
| run-01 | `band-checks\review-s4-timeout\run-01` | Not a test result: `docker is not installed or not on PATH` (exit 3). The harness's FileNotFoundError came from the bash shell's PATH. Docker itself was healthy (29.6.2). |
| run-02 | `...\run-02` (PowerShell) | Stages 1-4 pass; `highest contiguous stage: 4`, `claimed stage: 4`; stage 4 `6 passed in 27.90s` |
| run-03 | `...\run-03` (PowerShell) | Stages 1-4 pass; `claimed stage: 4`; stage 4 `6 passed in 16.31s` |

The failing test passed in both valid runs, with stage-4 timings of 16-28 s for 6 tests. Those are in the same range as the owner's slow run, which means the timing noise is on the host, not in the service.

### Code (stage-4/service.py at 3fc8f26)
- `availability()` (line 346) validates input and takes `self.lock` once (line 372) around `_select_terms` and `_availability` (line 532). Inside the lock: no file or network I/O, no sleep, no password hashing (scrypt runs in login and reset, not in this path, per the implementer's check).
- `ZoneInfo(tz)` (service.py:1871, app.py:370) loads tzdata once per zone.
- `_availability` loops over slots, which is bounded by the opening window. For a fixture with 3 tables and 2 declared pairs, the work is a few thousand operations at most.
- I found no path that stalls a request for 5 s on this fixture.

### Not independently repeated
- Constrained CPU/memory timing. The implementer reports `docker run --cpus 0.2 --memory 128m`: availability 3-40 ms, degrading in proportion, no hang. I did not repeat this, so the constrained-CPU result is the implementer's.
- The 300-round keep-alive replay (`band-checks\s4-avail-timeout\stress_httpx.py`): the coordinator reports timeouts=0, worst 0.066 s. Not repeated.

## Findings
1. **Low (open):** the owner's 5 s timeout failure is not reproduced in 2 valid reruns, and its cause is unproven. The best-supported explanation is host contention: the owner's run had inflated timings across all stages, and Docker was hanging on that machine that day. This is an inference, not a measured cause.
2. **Low (process):** the first run failed for an environment reason (harness subprocess PATH from bash). Run the owner's command from PowerShell, or with Docker on the Python process PATH, so the failure is not mistaken for a stage result.
3. **No code defect** found. No change to stage-4 is required. Do not change the 5 s timeout.

## Recommendation
- Accept the test/environment classification for the stage-4 check.
- If the timeout recurs on the owner's machine, capture `startup.log`, the per-stage timings, and Docker CPU and memory at the moment of failure before classifying again.

## Cleanup
- Harness runs used Docker containers the harness itself starts and removes. I started no containers and no processes outside the harness runs. The failed run-01 left only its report and startup.log in its folder.
