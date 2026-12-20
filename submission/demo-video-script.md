# Demo video script (target 5:30, hard limits 4:00 to 6:00)

The guide says the video must show the factory working: the room, a handoff between seats, and the result it produced.
A slideshow is not enough. Steps marked **LIVE (owner)** need the owner at the keyboard, because the agents cannot
operate Band Desktop's UI. Numbers quoted in the voiceover come from `submission/evidence/INDEX.md` (tag in brackets).

**Honesty line to say once, early:** "This room was a development run. I switched models and restarted seats along the way,
so this is not a clean unsteered run. The evidence shows what the factory did and where it needed help."
(Source: E12. The guide judges Autonomy on a fresh, unsteered run.)

Prepare before recording: Band Desktop open on the room; a terminal in the repository root; Docker running (see
"Before you record"); the files below open in tabs.

| Time | Segment | On screen | Voiceover | Command / click | Who |
|---|---|---|---|---|---|
| 0:00-0:25 | Intro | Title slide 1 of the deck, then the Band room list | "TableKeeper is a restaurant booking service built by three AI seats working in one Band room: a coordinator, an implementer and a reviewer. I'll show the room, a handoff, an independent review, the app running from its Docker image, and the test results." | Open the Band room | LIVE (owner) |
| 0:25-1:00 | Room overview | Band room: participants list, then the shared board | "Three seats, each with its own mandate file. Work moves as board tasks and `@handle` messages. Each stage has a task for the implementer and a separate task for the reviewer." | Scroll the board; click task #5 (stage 3) then #7 (stage 4) | LIVE (owner) |
| 1:00-1:40 | Seats talking by @-mention | A coordinator message that mentions `@implementer`, then the implementer reply that mentions `@coordinator` | "Seats address each other by literal handle. Here the coordinator delegates stage 4 and the implementer takes the task." | Click the stage-4 handoff messages in the room (task #7). Pick the messages by eye; do not read them out in full | LIVE (owner) |
| 1:40-2:30 | A board task and an implementer handoff | Task #7 comments: commit hash `ac6d7cb`, `git log --oneline -3`, verify output | "The implementer reports a commit, the log and the verbatim output of a verify script that starts this repository's own server: 113 tests, OK, zero server tracebacks [E13]. The rule we adopted after stage 3: only verbatim output counts." | Open task #7 in Work, scroll to the implementer's evidence comment | LIVE (owner) |
| 2:30-3:15 | A bad result the factory caught | `submission/evidence/factory-evidence-snapshot.md`, incident 3; then the room's task #5 where the coordinator rejects the claim | "On stage 3 a free model claimed 53 tests passed, three times. The coordinator's own script showed server errors on nearly every request, because the tests had been running against an unrelated server on port 8080 [E8]. The coordinator rejected each claim with the output, the seat moved to a stronger model, and the stage was rebuilt." | Open the snapshot file; then task #5 in Band | LIVE (owner) |
| 3:15-3:50 | Independent review | `submission/evidence/reviews/stage-4-ac6d7cb-VERDICT.md` | "The reviewer works from a separate task on the exact commit. For stage 4 it ran 94 probes of its own plus regression suites for stages 1 to 3 and a browser run, and its verdict was ACCEPT with no findings [E4]. Earlier, it rejected stage 1 over a daylight-saving bug [E7]." | `code submission/evidence/reviews/stage-4-ac6d7cb-VERDICT.md` (or open in any viewer) | LIVE (owner) |
| 3:50-4:50 | The app, from its Docker image | Terminal, then browser at `http://127.0.0.1:8080` | "The result is a containerized service. One command builds and starts it. It starts with demo data, so the UI works at once." | `docker build -t tablekeeper-stage4 stage-4 && docker run --rm -e PORT=8080 -p 8080:8080 tablekeeper-stage4` then open `http://127.0.0.1:8080/login`. Log in as `demo@tablekeeper.test` / `demo-password`. On Find a table choose Zum Anker, pick a date, party size 2, Search tables. Click an available cell, Confirm booking, show the reference. Then open "My reservation", paste the reference, Look up. Stop the container with Ctrl+C. Demo logins are from `stage-4/RUN.md` [E19]. Backup if Docker fails: the screenshots in `submission/evidence/screenshots/` [E14] | LIVE (owner) |
| 4:50-5:10 | Stage-4 feature | `submission/evidence/screenshots/08-replan-preview.json` | "Stage 4 lets a manager preview a seating plan when a table closes and apply it atomically. There is no replan screen in the spec, so this is the API: closing table t_3 moves the booking DEMO0001 to the pair of tables t_1 and t_2, one booking moved, one unused seat [E15]." | Show the file in an editor. Optional live: log in as `manager@tablekeeper.test` / `manager-password` and send the same `POST /restaurants/r_anker/replans` | LIVE (owner), optional |
| 5:10-5:30 | Real test results | `submission/evidence/harness/s4-coord-final-03.summary.json` and the stage-4 report | "The coordinator's final isolated run at commit 2f2af27: all four folders claim their own stage. These are the shipped checks, which are only part of the full graded suite [E2, E3]." | Open the two JSON files; point at `"revision"` and the four `pass` lines | LIVE (owner) |
| 5:30-5:40 | Close | Slide on cost and what is next | "The whole room cost about $24 in list-price tokens [E10]. Two things we would change: start the verify script on day one, and run the final submission in a fresh room with no steering." | Deck slide 10 or 11 | LIVE (owner) |

## Before you record

- The Docker daemon did not answer when this pack was made (`docker version` hung for over 25 seconds). Restart Docker Desktop
  and run `docker version` first. If you cannot get Docker working, use the native fallback and say so on camera:
  `cd stage-4` then `PORT=8080 python app.py` (needs Python 3.12 and `tzdata`).
- Stop only the container you started. Free port 8080 first.
- Dates in the app follow today's date; pick a day that is open. Demo restaurants and hours are in `stage-4/demo/fixture.json`.
- Do not show `room.json` unredacted on screen before you have read it for private values.

## What the agents could not do

- Capture the Band UI. All "room" segments above need your screen recording.
- Record voice or video.
