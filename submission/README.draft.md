# TableKeeper: a Band factory submission (draft)

> Draft by the implementer seat. **OWNER:** fill in the team name and members, then move this file to the repository root as `README.md`.

- **Team:** OWNER to fill in.
- **Track:** Tablekeeper (restaurant reservations), stages 1 to 4.
- **Seats:** `coordinator`, `implementer`, `reviewer`, all on the Claude harness (exact models in `mandates/`).
- **Stage reached:** all four folders claim their own stage on the shipped checks in the coordinator's final isolated run (`--all`, at `2f2af27`). The shipped checks are only part of the graded suite. Evidence: `submission/evidence/INDEX.md` rows E2 and E3.

## How to read this repository

| Path | What it is |
|---|---|
| `FACTORY.md` | The factory: seats, setup, design choices, failures, cost, how bad work is caught |
| `mandates/` | One file per seat (harness, model, working rules) |
| `room.json` | The Band room log, downloaded unchanged (**OWNER:** add it) |
| `stage-1/` ... `stage-4/` | Each a complete, buildable service with its own `Dockerfile` and `RUN.md`. Each stage is the previous one carried forward and extended |
| `docs/` | Stage plans and architecture files written by the coordinator, and a facts pack from the run |
| `plan.md`, `architecture.json` | The current (stage 4) plan and architecture |
| `submission/` | Presentation, video script, evidence, checklist (not part of the graded folders) |

## Run a stage

Every stage runs the same way. From the repository root (replace `4` with the stage number):

```sh
docker build -t tablekeeper-stage4 stage-4 && docker run --rm -e PORT=8080 -p 8080:8080 tablekeeper-stage4
```

Then open <http://127.0.0.1:8080/>. The service needs no network at run time.

`stage-4/` starts with demo data so the UI is usable at once (three restaurants, two sample bookings).
Demo logins, from `stage-4/RUN.md`:

| Account | Email | Password |
|---|---|---|
| Diner | `demo@tablekeeper.test` | `demo-password` |
| Manager of Zum Anker | `manager@tablekeeper.test` | `manager-password` |

Start without demo data: add `-e TABLEKEEPER_DEMO=0`. The test endpoints `/_test/reset`, `/_test/export` and
`/_test/import` stay enabled, as the task requires, and replace the demo data completely.

## What each stage adds

1. **Stage 1:** availability search, bookings with idempotency keys, cancel and amend, atomic multi-booking moves, DST-correct times, export/import.
2. **Stage 2:** browser UI (search grid, booking form, confirmation, lookup) and combined tables.
3. **Stage 3:** dated booking policies with accepted terms and revisions, "why is this table unavailable" explanations, reservation history, recurring series.
4. **Stage 4:** manager closure replanning (preview a seating plan, apply it atomically) and series amendments.

## Tests

The service folders carry their own `unittest` suites (`stage-N/tests/`), run against a live service. The harness
(`dark-factory-wearedevs`) runs the shipped checks in isolated Docker containers. Commands and results:
`submission/evidence/INDEX.md`.
