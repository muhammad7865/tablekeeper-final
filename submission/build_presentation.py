"""Builds presentation.pptx and presentation.md from one content table.

Run from the repository root:  python submission/build_presentation.py
Needs python-pptx. Every number carries a source tag E<n>; see submission/evidence/INDEX.md.
Diagrams are native PowerPoint shapes. Screenshots are the real files in submission/evidence/screenshots/.
"""
import pathlib

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = pathlib.Path(__file__).resolve().parent
SHOTS = ROOT / "evidence" / "screenshots"

CREAM = RGBColor(0xF8, 0xF1, 0xE5)
INK = RGBColor(0x2A, 0x22, 0x1C)
BRICK = RGBColor(0xA8, 0x3A, 0x22)
SAGE = RGBColor(0xE4, 0xEB, 0xDF)
MUTED = RGBColor(0x6B, 0x5E, 0x52)
WHITE = RGBColor(255, 255, 255)

SOURCES_COMMON = "Source tags E1..E22 are rows in submission/evidence/INDEX.md."

TEAM = [
    "Hassan Ahmad Dar (@hassan_ahmad1), Team Leader",
    "Ahmar Mehmood (@ahmarmalik195)",
    "Muhammad Awais Mohsin (@awais185)",
]

SLIDES = [
    {
        "title": "TableKeeper: a restaurant booking service built by three AI helpers",
        "kind": "title",
        "bullets": TEAM,
        "subtitle": "Dark Factory Hackathon, Tablekeeper track. Four stages built, tested and accepted.",
        "notes": (
            "Hi, we are the team behind TableKeeper. In one sentence: three AI helpers worked together in one chat room and built "
            "a restaurant booking service, and we kept the evidence of how it went, good and bad. "
            "Introduce the three team members by name; Hassan is the team leader. "
            "One honest note up front: this was a development run, not a clean hands-off run. We switched some helper models "
            "and restarted helpers along the way (E12)."
        ),
    },
    {
        "title": "The problem",
        "kind": "bullets",
        "bullets": [
            "Two guests must never get the same table at the same time",
            "A guest who taps 'book' twice should get one booking, not two",
            "Clocks change in spring and autumn, and bookings must still land at the right hour",
            "Some tables can be pushed together for bigger groups",
            "When a table closes, the restaurant needs a new seating plan fast",
        ],
        "notes": (
            "Booking a table sounds simple until you list what can go wrong. Two people ask for the same table. "
            "Someone taps the button twice. The clocks change overnight. A big group needs two tables pushed together. "
            "Or a table breaks and the manager has to move people around. These are the rules the task asked us to get right. "
            "Source: the stage specs in the hackathon's tablekeeper track and README.md."
        ),
    },
    {
        "title": "What TableKeeper does",
        "kind": "images",
        "images": ["03-availability.png", "05-confirmation.png", "07-mobile-375.png"],
        "bullets": [
            "Guests see free tables, book one, and get a reference code",
            "They can look the booking up, change it or cancel it",
            "Managers can preview and apply a new seating plan when a table closes",
        ],
        "notes": (
            "These are real screenshots of the app running, taken with a headless browser from a fresh start with the built-in demo data "
            "(E14, E16). Left: the grid of free times, including tables that can be combined. Middle: the confirmation with a reference code. "
            "Right: the same page on a phone-sized screen. Be upfront that we ran the app directly for these screenshots, not inside "
            "Docker, because the Docker program was not answering when we made them (INDEX.md, how the screenshots were made). "
            "The manager's replan preview is an API result, there is no replan screen (E15)."
        ),
    },
    {
        "title": "How a reservation works",
        "kind": "flow",
        "flow": ["1. Search free tables", "2. Pick a time and table", "3. Book", "4. Get a reference code", "5. Look up, change or cancel"],
        "bullets": [
            "One shared check decides if a table is free, for searching, booking, moving and closing",
            "Every booking request carries a key, so a repeated tap never makes a second booking",
            "Everything is kept in memory by one small Python program: the standard library plus a time-zone data package",
        ],
        "notes": (
            "Walk the five steps left to right. The important design idea is that there is only one place that decides whether a table "
            "is free, and every feature uses it. That is why double bookings cannot sneak in. The key on each booking request is how "
            "repeated taps are safe. The program uses only the Python standard library and a single lock, so it is easy to reason about. "
            "Sources: docs/stage-N-plan.md, plan.md, stage-4/service.py, stage-4/RUN.md (E19)."
        ),
    },
    {
        "title": "Our software factory",
        "kind": "flow",
        "flow": ["Owner gives the task", "Coordinator plans and delegates", "Implementer builds and commits", "Reviewer checks that commit", "Accept"],
        "bullets": [
            "All of it happens in one Band chat room",
            "Work moves as board tasks and @mention messages",
            "A stage is accepted only after an independent review and a test run",
        ],
        "notes": (
            "This is the factory. The owner gives the task to the coordinator. The coordinator writes a plan and hands a piece to the implementer "
            "as a board task. The implementer builds it, commits it and reports with evidence. A different helper, the reviewer, checks that exact "
            "commit. Only then does the coordinator accept it. Everything lives in one Band room, so anybody can read how it went. "
            "Sources: mandates/ (E18), docs/factory-evidence.md, FACTORY.md."
        ),
    },
    {
        "title": "Three AI helpers, three jobs",
        "kind": "roles",
        "roles": [
            ("Coordinator", "claude-opus-5-5", "Plans the work, hands out tasks, runs the final tests, accepts"),
            ("Implementer", "claude-sonnet-5-5", "Writes the code and tests, commits, reports with proof"),
            ("Reviewer", "claude-haiku-5-5", "Checks the work on its own and says accept or reject"),
        ],
        "bullets": ["Each helper has a short instruction file in mandates/ that says how it works, not what to build"],
        "notes": (
            "Each helper has one job and one instruction file. The coordinator never writes application code. The implementer never "
            "marks its own work as reviewed. The reviewer never fixes the code itself, it only reports. The model names are from the first lines of "
            "the mandate files (E18). History, for honesty: the implementer and reviewer started on other models and were switched; "
            "that is in FACTORY.md and E12."
        ),
    },
    {
        "title": "How we test, and how mistakes get caught",
        "kind": "flow",
        "flow": ["Implementer's own tests", "Own-server check script", "Reviewer's separate probes", "Official test harness"],
        "bullets": [
            "Only pasted test output counts as proof, never 'it works'",
            "The check script starts our own server, so tests cannot hit some other program by mistake",
            "The official test harness builds each stage in a Docker container and runs the shipped checks",
        ],
        "notes": (
            "Four layers. First the implementer's own tests, for example 118 for stage 4 (E13). Second, the coordinator's script that starts this "
            "repository's own server on a fresh port and runs the tests against it. Third, the reviewer writes separate probes, for stage 4 "
            "that was 94 of 94 plus regression and browser checks (E4). Fourth, the official test harness builds the Docker image and runs the "
            "shipped checks: isolated with no outside network at the final acceptance (E2), and host mode in the latest combined run (E20). The shipped checks are only part of the full graded suite, about 21 percent for stage 4 (E3)."
        ),
    },
    {
        "title": "A bad result the factory caught",
        "kind": "bullets",
        "bullets": [
            "Stage 3: the implementer said '53 tests pass', three times",
            "The coordinator ran its own check: the server returned errors on every request",
            "The tests had been talking to a different program already running on the same port",
            "Every claim was rejected, the helper was moved to a stronger model, and the stage was rebuilt and accepted",
            "Stage 1: the reviewer also caught a daylight-saving bug in a 01:30 booking",
        ],
        "notes": (
            "This is our main story of a bad result being caught. A weaker free model claimed its tests passed three times. The coordinator did not "
            "believe the claim and ran its own script, which showed errors on every request. The cause was that the tests ran against an unrelated "
            "server already listening on the port. We rejected each claim with the real output, switched the helper to Claude Sonnet 5.5, "
            "and rebuilt stage 3 (E8). The check-your-own-server script became a rule. The second example: in stage 1 the reviewer caught that "
            "booking and search used different clocks on the night the clocks change, a 01:30 booking was wrongly accepted (E7). "
            "Be honest about the cost: this took several hours and an owner-approved model change."
        ),
    },
    {
        "title": "Where we got to",
        "kind": "table",
        "table": [
            ["Check", "Result", "Source"],
            ["Combined test runs (commits 3fc8f26 and 03fcdda)", "All four stage folders claim their own stage, both times", "E20, E22"],
            ["Stage-4 folder, four shipped suites", "120/120, 25/25, 7/7, 6/6 passed, both times", "E20, E22"],
            ["Independent reviewer, stage 4", "Accepted: 94/94 own probes; browser 54/54", "E4"],
            ["Independent reviewer, stage 3", "Accepted: 204/204 own probes", "E5"],
        ],
        "bullets": [
            "We reached stage 4 of 4",
            "These are the shipped checks, only part of the full graded suite",
        ],
        "notes": (
            "We reached stage four, the last stage. The latest combined run at commit 3fc8f26 had every folder claiming its own stage and the "
            "stage-4 folder passing 120, 25, 7 and 6 checks (E20). The reviewer's separate probes accepted stages 3 and 4 (E4, E5). "
            "Please remember these are the shipped checks, not the full graded suite (E3). One more honest point: in one run on the owner's machine "
            "a single availability request timed out after five seconds and stage 4 scored 5 of 6. We could not reproduce it in several reruns and a "
            "reviewer found no code problem, so we believe the machine was busy, but we have not proved it (E21)."
        ),
    },
    {
        "title": "What it cost, and what we would change",
        "kind": "bullets",
        "bullets": [
            "About $24.28 in total at list price, 61.6 million tokens",
            "Coordinator $18.41, reviewer $4.26, implementer $1.61 (tracked session only)",
            "About 35 hours of wall-clock time (E11), including the failed stage-3 attempts",
            "Next time: use the own-server check from day one, and run the whole thing without steering",
            "Next time: give each helper its own git name",
        ],
        "notes": (
            "The cost is Band's list-price estimate from 'band usage rooms', not a bill (E10). The implementer figure covers only its tracked "
            "Claude session. The time runs from the first mandate commit on 18 December at 15:50 to the last acceptance around 03:00 on 20 December, which is about 35 hours (E11). "
            "What we would change: have the own-server check script from the start, run in a fresh room with no steering, and give every helper its "
            "own git identity, because right now every commit has the same author name."
        ),
    },
    {
        "title": "Appendix: known limits",
        "kind": "bullets",
        "bullets": [
            "This was a steered run: models were switched and helpers restarted (E12)",
            "The shipped checks cover about 21% of the graded stage-4 suite (E3)",
            "The one-off /availability timeout was not reproduced and its cause is unproven (E21)",
            "All commits share one git author name",
            "The reviewer's verdict for the demo-data change exists only in the Band room (E6)",
        ],
        "notes": (
            "Keep this slide for questions. Every limit here is written down in FACTORY.md section 8 and the evidence index. "
            "The timeout in the fourth bullet is the five-second availability request described earlier; classification is 'no code defect found, "
            "not reproduced, cause unproven' (reviews/stage-4-availability-timeout-VERDICT.md)."
        ),
    },
]

SLIDE_W, SLIDE_H = Inches(13.333), Inches(7.5)


def add_text(slide, left, top, width, height, text, size=18, bold=False, color=INK, align=None):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.size = Pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = color
    if align:
        paragraph.alignment = align
    return box


def add_bullets(slide, bullets, left, top, width, height, size=22):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    for index, text in enumerate(bullets):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = "\u2022 " + text
        paragraph.font.size = Pt(size)
        paragraph.font.color.rgb = INK
        paragraph.space_after = Pt(12)


def base_slide(prs, title):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = CREAM
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.25), SLIDE_H)
    bar.fill.solid()
    bar.fill.fore_color.rgb = BRICK
    bar.line.fill.background()
    add_text(slide, Inches(0.6), Inches(0.35), Inches(12.2), Inches(1.1), title, size=32, bold=True)
    return slide


def add_table(slide, rows, left, top, col_widths, size=18):
    shape = slide.shapes.add_table(len(rows), len(rows[0]), left, top, Inches(sum(col_widths)), Inches(0.7) * len(rows))
    table = shape.table
    for c, w in enumerate(col_widths):
        table.columns[c].width = Inches(w)
    for r, row in enumerate(rows):
        table.rows[r].height = Inches(0.7)
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            cell.text = value
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            para = cell.text_frame.paragraphs[0]
            para.font.size = Pt(size)
            para.font.bold = r == 0
            para.font.color.rgb = WHITE if r == 0 else INK
            cell.fill.solid()
            cell.fill.fore_color.rgb = BRICK if r == 0 else (SAGE if r % 2 else CREAM)


def style_shape(shape, label, fill, text_color=INK, size=16, bold=False):
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.color.rgb = BRICK
    frame = shape.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.text = label
    for para in frame.paragraphs:
        para.font.size = Pt(size)
        para.font.bold = bold
        para.font.color.rgb = text_color
        para.alignment = PP_ALIGN.CENTER


def build_flow(slide, steps, top=1.8, height=1.6):
    """Boxes joined by arrows, all native shapes."""
    n = len(steps)
    gap = 0.45
    box_w = (12.1 - gap * (n - 1)) / n
    for index, label in enumerate(steps):
        left = 0.6 + index * (box_w + gap)
        last = index == n - 1
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(box_w), Inches(height))
        style_shape(shape, label, BRICK if last else SAGE, WHITE if last else INK, size=16, bold=last)
        if not last:
            arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(left + box_w + 0.05), Inches(top + height / 2 - 0.2),
                                           Inches(gap - 0.1), Inches(0.4))
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = BRICK
            arrow.line.fill.background()


def build_roles(slide, roles):
    width = 3.8
    for index, (name, model, job) in enumerate(roles):
        left = 0.6 + index * (width + 0.35)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(1.7), Inches(width), Inches(3.2))
        style_shape(card, name, SAGE, size=26, bold=True)
        card.text_frame.vertical_anchor = MSO_ANCHOR.TOP
        para = card.text_frame.add_paragraph()
        para.text = model
        para.font.size = Pt(16)
        para.font.color.rgb = MUTED
        para.alignment = PP_ALIGN.CENTER
        para = card.text_frame.add_paragraph()
        para.text = job
        para.font.size = Pt(20)
        para.font.color.rgb = INK
        para.alignment = PP_ALIGN.CENTER
        para.space_before = Pt(14)


def build():
    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    for spec in SLIDES:
        slide = base_slide(prs, spec["title"])
        kind = spec["kind"]
        if kind == "title":
            add_text(slide, Inches(0.8), Inches(1.9), Inches(11.8), Inches(0.9), spec["subtitle"], size=22, color=MUTED)
            add_text(slide, Inches(0.8), Inches(3.2), Inches(11.8), Inches(0.5), "Team", size=22, bold=True, color=BRICK)
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(3.8), Inches(11.8), Inches(2.5), size=24)
        elif kind == "bullets":
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(1.7), Inches(11.8), Inches(5.4), size=24)
        elif kind == "table":
            add_table(slide, spec["table"], Inches(0.8), Inches(1.6), [4.8, 5.4, 1.2])
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(5.6), Inches(11.8), Inches(1.5), size=22)
        elif kind == "flow":
            build_flow(slide, spec["flow"])
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(4.0), Inches(11.8), Inches(3.0), size=22)
        elif kind == "roles":
            build_roles(slide, spec["roles"])
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(5.3), Inches(11.8), Inches(1.5), size=22)
        elif kind == "images":
            left = 0.8
            for name in spec["images"]:
                picture = slide.shapes.add_picture(str(SHOTS / name), Inches(left), Inches(1.5), height=Inches(3.6))
                left += picture.width / 914400 + 0.3
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(5.3), Inches(11.8), Inches(1.9), size=20)
        slide.notes_slide.notes_text_frame.text = spec["notes"] + "\n\n" + SOURCES_COMMON
    prs.save(str(ROOT / "presentation.pptx"))

    lines = ["# TableKeeper presentation (text copy of presentation.pptx)", "",
             "Generated by `submission/build_presentation.py`. Source tags are rows in `submission/evidence/INDEX.md`.", ""]
    for number, spec in enumerate(SLIDES, start=1):
        lines += [f"## Slide {number}: {spec['title']}", ""]
        if spec["kind"] == "title":
            lines += [spec["subtitle"], "", "Team:", ""]
        if spec["kind"] == "table":
            rows = spec["table"]
            lines.append("| " + " | ".join(rows[0]) + " |")
            lines.append("|" + "---|" * len(rows[0]))
            lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
            lines.append("")
        if spec["kind"] == "flow":
            lines += ["Diagram: " + " -> ".join(spec["flow"]), ""]
        if spec["kind"] == "roles":
            lines += [f"- **{n}** (`{m}`): {j}" for n, m, j in spec["roles"]] + [""]
        if spec["kind"] == "images":
            lines += ["Images: " + ", ".join(f"`evidence/screenshots/{n}`" for n in spec["images"]), ""]
        lines += [f"- {b}" for b in spec["bullets"]]
        lines += ["", f"**Speaker notes:** {spec['notes']} {SOURCES_COMMON}", ""]
    (ROOT / "presentation.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("built", len(SLIDES), "slides")


if __name__ == "__main__":
    build()
