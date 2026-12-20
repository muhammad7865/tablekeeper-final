# Submission checklist (against `dark-factory-wearedevs/docs/participant-guide.md`)

Status: **DONE** (evidence exists in this repo), **MISSING** (not done and nobody can do it from here),
**OWNER-ACTION** (needs the owner). Evidence tags are rows in `submission/evidence/INDEX.md`.

## Gates

| # | Requirement | Status | Evidence / what to do |
|---|---|---|---|
| G1 | Three or more seats, each with a mandate file named after the seat, naming harness and model | DONE | `mandates/*.md` lines 3-4: Harness `Claude`; Model `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` (owner fix in `4407411`) [E18]. **OWNER-ACTION:** check the harness name matches what Band Desktop shows (the guide's example is `Claude Code`) |
| G2 | Room log shows `@handle` messages between two of your own seats, with a reply in each direction | OWNER-ACTION (confirm) | `harness check` verifies this on `room.json` and reports ok. Open it and confirm a coordinator -> implementer message and an implementer -> coordinator reply (the room has many, e.g. task #5, #7, #9 threads). `harness check` verifies this once `room.json` is present |
| G3 | `stage-1/` builds and serves from a clean container following its `RUN.md` | DONE (not re-done by hand here) | Isolated harness builds every folder from its Dockerfile: `harness/combined-all-01.summary.json` (stage-1 claimed) [E20]; reviewer built the images by Docker for each review [E4, E5]. **OWNER-ACTION:** guide step "Follow each folder's RUN.md by hand in a clean environment, then use the UI" on a fresh clone. The Docker daemon did not answer when this pack was made, so this seat could not run the container itself |
| G4 | Mandates are generic; code written to the spec, not the tests | Partly DONE | `harness check` passes the mandate genericity scan [E17]; `harness check` now reports ok. **OWNER-ACTION:** reread each mandate once with the guide's test: could a team building something else use it? The reviewer's task #12 also checks this. The "not written to the tests" rule cannot be proven by a file; the stage-3 and stage-4 plans in `docs/` and the implementer's tests in `stage-N/tests/` are written from the specs |

## Repository contents

| Requirement | Status | Evidence / what to do |
|---|---|---|
| `README.md` written (team, track, how to read the repo) | DONE | Root `README.md` (UTF-8): team, track, seats and models, layout, how to run, results at `3fc8f26` [E20] |
| `FACTORY.md` written (seats, setup, choices and costs, failures, measured cost and time, how bad work is caught) | DONE | Root `FACTORY.md`: seats, setup, choices and costs, incidents (including the stage-4 timeout), measured cost and time, how bad work is caught [E10, E20, E21]. **OWNER-ACTION:** read it once for accuracy |
| `mandates/` with at least three files | DONE | See G1 |
| `room.json` (full-session download, unchanged) | DONE (owner, `4407411`) | Root `room.json`. It was downloaded before the last tasks (#15, #16), so **OWNER-ACTION:** download again after the work is finished and replace it unchanged; read it for private values first, nothing redacts it |
| `stage-1/` to `stage-4/` each with `Dockerfile` and `RUN.md` | DONE | `git ls-files stage-4` lists both; `harness check` found no layout problem [E17]. No `.git` directories or symlinks inside stage folders (checked with `find`) |
| Stage folders keep requirements accumulating (each folder claims only its own stage) | DONE | `claimed: true`, `overshoot: null` for all four folders [E2] |
| No secrets in the repository | DONE for what the scan covers | `harness check` credential scan found nothing [E17]. The demo passwords in `stage-4/RUN.md` and `stage-4/demo/fixture.json` are intentional demo logins, not real credentials. **OWNER-ACTION:** skim for private values the scan cannot know |
| History not rewritten (no amend, rebase, squash) | DONE as far as this seat knows | `evidence/git-log.txt`. **OWNER-ACTION:** do not squash before pushing |
| Per-seat git identity | **RISK** | All 24 commits carry one author name (`muhammad7865`), checked with `git log --format=%an`. The guide asks for names per seat; judges compare room log and commits. **OWNER-ACTION:** decide whether to set seat identities for any future run; existing history must not be rewritten |

## Evidence the guide asks the presentation and video to show

| Requirement | Status | Evidence |
|---|---|---|
| Factory design | DONE | `presentation.pptx`; `FACTORY.md` |
| What it cost | DONE | Cost slide; E10 |
| A bad result it caught | DONE | Bad-result slide; E7, E8 |
| Stage reached | DONE | Results slide; E20, E3 |
| Video shows the factory working (room, a handoff, the result) | OWNER-ACTION | Recording guide: `submission/demo-video-script.md`. The agents cannot record or capture the Band UI |
| Presentation | DONE (needs owner review) | `submission/presentation.pptx` (10 slides, speaker notes) and `presentation.md`. Rebuild with `python submission/build_presentation.py` |
| Band-room screenshots | OWNER-ACTION | List in `submission/evidence/INDEX.md`, section "Band-room screenshots the owner must take" |
| App screenshots from Docker | PARTLY DONE | Screenshots exist from the same code run natively (daemon unresponsive), not from the container [E14]. Re-run `capture_screenshots.py` against a container if you want container screenshots |

## Before submitting (guide "Before you submit")

| Step | Status |
|---|---|
| Clone the pushed repo somewhere new and run `harness check` there | OWNER-ACTION |
| `harness run --repo <clone> --all --mode isolated` once | Done on the working repo at `3fc8f26` (`combined-all-01`, host mode) [E20] and at `2f2af27` (isolated, `s4-coord-final-03`) [E2]; OWNER-ACTION to repeat on the fresh clone |
| Follow each `RUN.md` by hand, then use the UI | OWNER-ACTION |
| Confirm the reciprocal `@handle` exchange in `room.json` | OWNER-ACTION |
| Confirm README and FACTORY are written, not placeholders | DONE (owner: reread once) |
| Reread mandates for genericity | OWNER-ACTION |
| Skim for private values | OWNER-ACTION |
| Push to a public GitHub repo, submit URL + deck + video on lablab, keep the receipt | OWNER-ACTION |

## Honest limits to decide on

- The guide judges Autonomy on a **fresh, unsteered room**. This room was steered (models switched twice, seats restarted, mandates edited) [E12]. The pack describes this run as it was and does not call it a dark-factory run.
- One block of stage-2 UI JavaScript (`41df9b7`) came from the coordinator seat, not the implementer [E9, FACTORY.md section 8].
- Shipped checks cover about 11% (stage 3) and 21% (stage 4) of the graded suites, so passing them is not proof of the graded result [E3].
- No reviewer verdict file exists for the demo-data change (`2f2af27`); it lives in the room on task #10 [E6].
