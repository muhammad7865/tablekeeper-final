# Implementer verification output (quoted from the implementer's own task comments)

These are the outputs the implementer seat posted on shared tasks #5, #7 and #9 in the Band room.
They are quotes of command output, not new measurements. Where the coordinator or reviewer re-ran the
same checks independently, see `harness/` and `reviews/`.

## Stage 3, commit 86af78f (task #5): `s3-verify.sh`
```
HEAD: 86af78f feat(stage-3): ...
Ran 87 tests in 22.709s

OK
server first line: tablekeeper listening on 0.0.0.0:8099
server tracebacks: 0
```
87 = 53 tests carried from stage 2 + 34 new in `stage-3/tests/test_stage3.py`.
Isolated harness `--stage 3` (out dir `band-checks/s3-impl-01`): stages 1, 2 and 3 pass, stage 4 fails (expected), `claimed stage: 3`, report revision equal to HEAD.

## Stage 4, commit ac6d7cb (task #7): `s4-verify.sh`
```
HEAD: ac6d7cb feat(stage-4): closure replanning, series amend, upgrade import
Ran 113 tests in 37.416s

OK
server first line: tablekeeper listening on 0.0.0.0:8101
server tracebacks: 0
```
113 = 87 + 26 new in `stage-4/tests/test_stage4.py`. Isolated harness `--stage 4` (`band-checks/s4-impl-01`): stages 1-4 pass, `claimed stage: 4`.

## Stage 4 demo data, commit 2f2af27 (task #9): `s4-verify.sh`
```
Ran 118 tests in 58.757s

OK
server first line: demo data loaded
server tracebacks: 0
```
118 = 113 + 5 new in `stage-4/tests/test_demo.py`. Isolated harness (`band-checks/s4-impl-02`): stages 1-4 pass,
`claimed stage: 4`, report revision 2f2af27d875a72d6f2c413e6f3653b98693e28a2 (copy: `harness/s4-impl-02.report.json`).
