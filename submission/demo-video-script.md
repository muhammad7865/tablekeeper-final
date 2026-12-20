# Video recording guide (4 to 6 minutes)

The agents cannot record your screen or drive Band Desktop, so **you record the video**. Every step below is
**LIVE (owner)**. If you follow the steps, the video runs about 5 minutes 40 seconds.

## Before you press record

1. Pick a free recorder:
   - **Xbox Game Bar**: press `Win+Alt+R` to start and stop. It records one window at a time, so click the window first.
   - **Snipping Tool**: open it, choose the video camera icon, drag a screen area, press Start.
   - **OBS Studio** (free download): add a "Display Capture" source and press Start Recording.
2. Open these windows so you can switch quickly:
   - Band Desktop, on the room with the three seats.
   - A PowerShell window in `C:\Users\Orbit\Desktop\tablekeeper-final`.
   - The deck `submission\presentation.pptx`.
   - A file explorer on `submission\evidence\harness\`.
3. Close anything private (email, other chats). Band shows names; do not show secrets.

## Steps

| Time | Show | Say | Command or click (LIVE, owner) |
|---|---|---|---|
| 0:00-0:30 | Deck, slide 1 | "We are Hassan, Ahmar and Awais. We built TableKeeper, a restaurant booking service, using a software factory of three AI helpers in one Band room." | Open `submission\presentation.pptx`, slide 1 |
| 0:30-1:15 | Band room: the three seats and the Work board | "The coordinator plans and checks. The implementer writes the code. The reviewer checks the code on its own. They talk through board tasks and @mentions." | Band Desktop: open the room, show the three seats, open the Work tab |
| 1:15-2:15 | A real delegation and review: tasks #13 and #14 (or #11 and #12) | "The coordinator gave the implementer a task. The implementer investigated and reported with evidence. A different helper, the reviewer, checked it and wrote a verdict." | Work tab: open #13 and show the implementer's classification comment, then open #14 and show the reviewer's verdict. Point at the commit hash or the verdict line |
| 2:15-2:45 | A message where one helper @mentions another, and the reply | "Helpers address each other by handle, and each one replies." | Scroll the room chat to a message that mentions `@miihammadawais456/reviewer` and the reply that follows |
| 2:45-4:15 | The app, reservation workflow | "A guest searches free tables, picks a time, books, and gets a reference code. Then they can look it up or cancel." | In PowerShell: `docker build -t tablekeeper-stage4 stage-4` then `docker run --rm -e PORT=8080 -p 8080:8080 tablekeeper-stage4`. In a browser open `http://127.0.0.1:8080/`. Log in as `demo@tablekeeper.test` with password `demo-password` (from `stage-4/RUN.md`). Choose the restaurant Zum Anker, a date, party size 2, press **Search tables**, click a free time, press **Confirm booking**. Read out the reference code. Open **My reservation**, look it up, and cancel it |
| 4:15-4:45 | Test results | "This is the final combined test run. All four stage folders claim their own stage, and stage 4 passes 120, 25, 7 and 6 checks. These are only part of the full graded suite." | File Explorer: open `submission\evidence\harness\combined-all-01.summary.json` (all four folders `claimed: true`), then `combined-all-01.stage-4.report.json` (`stages` all `pass`, `checks` 120/25/7/6) |
| 4:45-5:15 | A bad result the factory caught | "In stage 3 a helper said fifty-three tests passed, three times. The coordinator ran its own check and saw errors on every request. We rejected it, switched the model and rebuilt the stage." | Deck, slide 8 |
| 5:15-5:40 | The final repository | "Everything is in this repository: the mandates, the four stage folders, the room log and the evidence." | File Explorer at the repository root: `README.md`, `FACTORY.md`, `mandates\`, `room.json`, `stage-1` to `stage-4`, `submission\` |

When you finish, stop the container with `Ctrl+C` in the PowerShell window that is running it.

## If Docker fails

If `docker build` or `docker run` hangs or errors, run the app directly (needs Python 3.12 on `PATH`):

```powershell
cd C:\Users\Orbit\Desktop\tablekeeper-final\stage-4
$env:PORT = "8080"
python app.py
```

Then open `http://127.0.0.1:8080/` and continue from the browser step. Say in the voiceover that you are running the
app directly. The evidence screenshots were made this way too (`submission\evidence\INDEX.md`, "How the screenshots
were made").

## Say these honestly

- This was a development run: some helper models were switched and helpers restarted along the way
  (`submission\evidence\factory-evidence-snapshot.md`, section "Human interventions").
- The shipped checks are only part of the graded suite (about 21% for stage 4, `submission\evidence\INDEX.md` row E3).

## Where the facts come from

| What | File |
|---|---|
| Demo logins and run command | `stage-4/RUN.md` |
| Latest combined test run | `submission/evidence/harness/combined-all-01.summary.json` |
| Reviewer verdict on the timeout investigation | `submission/evidence/reviews/stage-4-availability-timeout-VERDICT.md` |
| The stage-3 incident | `submission/evidence/factory-evidence-snapshot.md` |
