"""Builds presentation.pptx and presentation.md from one content table.

Run from the repository root:  python submission/build_presentation.py
Needs python-pptx. Every number below carries a source tag E<n>; see submission/evidence/INDEX.md.
"""
import pathlib

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ROOT = pathlib.Path(__file__).resolve().parent
SHOTS = ROOT / "evidence" / "screenshots"

CREAM = RGBColor(0xF8, 0xF1, 0xE5)
INK = RGBColor(0x2A, 0x22, 0x1C)
BRICK = RGBColor(0xA8, 0x3A, 0x22)
SAGE = RGBColor(0xE4, 0xEB, 0xDF)
MUTED = RGBColor(0x6B, 0x5E, 0x52)

SOURCES_COMMON = "Source tags E1..E19 are rows in submission/evidence/INDEX.md."

SLIDES = [
    {
        "title": "TableKeeper: a restaurant booking service built by three AI seats in one Band room",
        "kind": "title",
        "bullets": [
            "Coordinator, implementer and reviewer, working through board tasks and @handle messages",
            "Four stages built and accepted; all four folders claim their stage on the shipped checks (E2)",
            "A development run, not a clean unsteered run (E12)",
        ],
        "notes": (
            "Open by saying what this is: a factory of three seats that built a real service, and the evidence for it. "
            "Say once that this room was a development run: the owner switched seat models twice, restarted seats and "
            "approved a model change (E12). Sources: E2 (final isolated harness run at commit 2f2af27), E12."
        ),
    },
    {
        "title": "The problem and the product",
        "kind": "bullets",
        "bullets": [
            "Diners search a restaurant's tables, book one, and get a reference they can look up, change or cancel",
            "Rules that make it hard: no double booking under concurrency, retries must not duplicate, daylight-saving times, "
            "tables that combine in pairs, dated booking policies, recurring bookings, closed tables",
            "Stage 1: HTTP reservations API. Stage 2: browser UI and combined tables. Stage 3: policies, history, recurring series. "
            "Stage 4: manager closure replanning and series amendments",
            "Each stage folder is a complete service in its own Docker image; each is the previous one carried forward",
        ],
        "notes": (
            "Describe TableKeeper in one breath, then the four stages. The stage list comes from the stage specs "
            "(dark-factory-wearedevs/tablekeeper/spec/stage-1.md to stage-4.md) and README.draft.md. "
            "Source: stage-4/RUN.md (E19) for how each folder runs."
        ),
    },
    {
        "title": "The factory: one room, three seats, a shared board",
        "kind": "diagram",
        "bullets": [],
        "notes": (
            "Walk the diagram left to right. The Band room holds the three seats. Work moves as shared board tasks and "
            "direct @handle messages. Evidence flows back as commit hashes and verbatim command output. The isolated harness "
            "builds the Docker image and runs the shipped checks with no outbound network. "
            "Sources: mandates/ (E18), factory-evidence-snapshot.md (E5), harness reports (E2)."
        ),
    },
    {
        "title": "Three roles, three mandates",
        "kind": "table",
        "table": [
            ["Seat", "Harness / model (mandate)", "Owns", "Must not"],
            ["coordinator", "Claude / claude-opus-5-5", "Plans, delegation, board tasks, acceptance runs", "Write application code"],
            ["implementer", "Claude / Sonnet 5.5", "Design, code, tests, commits, handoff with evidence", "Claim 'tests pass' without pasted output"],
            ["reviewer", "Claude / Haiku 5.5", "Independent check of a named commit; ACCEPT or REJECT", "Fix the code itself"],
        ],
        "bullets": ["Mandates are generic: they say how a seat works, not what this track asks for (E18)"],
        "notes": (
            "Seat names and models come from the first lines of mandates/coordinator.md, implementer.md and reviewer.md (E18). "
            "The implementer and reviewer started on other models; the history is in factory-evidence-snapshot.md (E5). "
            "Owner to fix the Model lines to exact ids before submission."
        ),
    },
    {
        "title": "How a stage moves: plan, delegate, build, review, accept",
        "kind": "flow",
        "flow": ["Coordinator plan", "Board task + full spec", "Implementer commit + verify output", "Reviewer task on that commit", "Coordinator isolated harness", "Accept"],
        "bullets": [
            "Evidence rule: only verbatim output counts, from a script that starts this repository's own server (E8)",
            "Earlier stages are frozen once accepted; the next stage is a copy that is extended",
        ],
        "notes": (
            "The workflow is the same for all four stages. Every acceptance needs two independent things: a reviewer verdict on the "
            "exact commit and the coordinator's own isolated harness run. Sources: reviews/ (E4, E5), harness/ (E2), "
            "factory-evidence-snapshot.md (E1, E8)."
        ),
    },
    {
        "title": "Engineering decisions that mattered",
        "kind": "bullets",
        "bullets": [
            "Python standard library only, one global lock, in-memory state: concurrency is easy to reason about",
            "Idempotency receipts for every write path (bookings, moves, policies, series, replans, amendments)",
            "One occupancy check used by availability, bookings, moves, series and the planner; closures use the same check",
            "Replanning is an exhaustive search ordered by moved bookings, unused seats, then option ranks; "
            "the coordinator checked it against an exhaustive optimum on 350 random cases with 0 mismatches reported on instances within the spec limits (6 tables, 4 pairs, 6 bookings); larger inputs may return 422 planning_limit by spec (E5 snapshot)",
            "Demo data loads at start through the same code as the reset endpoint; the test endpoints stay as the task requires (E19)",
        ],
        "notes": (
            "These are design facts from the plans and code: docs/stage-N-plan.md, plan.md, stage-4/service.py. "
            "The 350-case planner cross-check is from factory-evidence-snapshot.md (script copy: evidence/sources/planner_xcheck.py; a reviewer re-run of 350 cases (seed 1) found 1 mismatch, a 422 planning_limit on a 7-booking instance, which the spec allows). "
            "Keep this slide short; the point is that the decisions are written down and were reviewed."
        ),
    },
    {
        "title": "The result: TableKeeper running",
        "kind": "images",
        "images": ["03-availability.png", "05-confirmation.png", "07-mobile-375.png"],
        "bullets": ["Search grid with single and combined tables, booking, confirmation reference, and a 375 px layout (E14)"],
        "notes": (
            "These screenshots were captured from stage-4 started fresh with its bundled demo data, using Playwright "
            "(submission/evidence/capture_screenshots.py). They were captured from the app run natively, not from the Docker image, "
            "because the Docker daemon did not answer when the pack was made (INDEX.md, 'How the screenshots were made'). "
            "Sources: E14, E16."
        ),
    },
    {
        "title": "Verified results (shipped checks, not the full graded suite)",
        "kind": "table",
        "table": [
            ["Check", "Result", "Source"],
            ["Final isolated harness, all folders, commit 2f2af27", "Stages 1, 2, 3, 4 each claim their own stage", "E2"],
            ["Stage-4 folder against suites 1 / 2 / 3 / 4", "120/120, 25/25, 7/7, 6/6", "E3"],
            ["Independent reviewer, stage 4 (ac6d7cb)", "ACCEPT: own probes 94/94; regressions 135/135, 39/39, 204/204; browser 54/54", "E4"],
            ["Independent reviewer, stage 3 (2084b71)", "ACCEPT: probes 204/204; browser 54/54", "E5"],
            ["Implementer's own tests", "Stage 3: 87; stage 4: 118; each OK, 0 server tracebacks", "E13"],
        ],
        "bullets": ["The shipped checks are about 21% of the graded stage-4 suite, so these counts are directional (E3)"],
        "notes": (
            "Read the table honestly: the shipped checks are only part of the graded suite. In the stage-4 review the one browser failure "
            "on the first run was a probe timing issue; the rerun was 54/54 (E4). Sources are the JSON reports and VERDICT files "
            "under submission/evidence/."
        ),
    },
    {
        "title": "Bad results the factory caught",
        "kind": "bullets",
        "bullets": [
            "Stage 1: the reviewer rejected a build where the booking path used wall-clock time and the availability path used absolute time, so a 01:30 booking was accepted on a daylight-saving night; "
            "fixed and re-accepted (E7)",
            "Stage 3: the implementer, on a free model, said '53 tests pass' three times. The coordinator's own-server script showed server "
            "500 errors on every request; the tests had been running against an unrelated server already on port 8080 (E8)",
            "Result: every claim rejected with verbatim output, the seat moved to a stronger model, the stage rebuilt and accepted; "
            "the verify-on-your-own-server script became the rule",
            "Also: broken UI JavaScript from chat escaping (stage 2) and a scratch-file loop (stage 3) (E9)",
        ],
        "notes": (
            "This is the slide judges asked for: a bad result and how it was caught. Sources: factory-evidence-snapshot.md incidents 1, 2, 3 and 4 "
            "(E7, E8, E9) and the commit list (git-log.txt). Be plain about the cost: the stage-3 failure took several hours and an owner-approved model change."
        ),
    },
    {
        "title": "Cost, time, and what we would change",
        "kind": "bullets",
        "bullets": [
            "Room total: 61.6M tokens, about $24.28 at list price (coordinator $18.41, reviewer $4.26, implementer $1.61 tracked) (E10)",
            "Wall clock: 2026-12-18 15:50 (mandates) to 2026-12-20 about 03:00 (last acceptance), including the failed stage-3 attempts (E11)",
            "Change next time: have the own-server verify script on day one; run the submitted run in a fresh room with no steering; "
            "give each seat its own git identity",
            "Next features if there were more stages: a replan screen for managers; per-seat cost attribution",
        ],
        "notes": (
            "Cost figures are Band's list-price estimate from `band usage rooms`, not a bill, and the implementer figure covers only its tracked Claude session "
            "(factory-evidence-snapshot.md, section Cost). Times come from git-log.txt. The git-identity point: every commit carries the same author name "
            "(git log --format=%an shows one author), which the owner may want to fix in a fresh run."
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


def add_bullets(slide, bullets, left, top, width, height, size=20):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    for index, text in enumerate(bullets):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = "\u2022 " + text
        paragraph.font.size = Pt(size)
        paragraph.font.color.rgb = INK
        paragraph.space_after = Pt(10)


def base_slide(prs, title):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = CREAM
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.25), SLIDE_H)
    bar.fill.solid()
    bar.fill.fore_color.rgb = BRICK
    bar.line.fill.background()
    add_text(slide, Inches(0.6), Inches(0.35), Inches(12.2), Inches(1.1), title, size=30, bold=True)
    return slide


def add_table(slide, rows, left, top, width, col_widths, size=15):
    shape = slide.shapes.add_table(len(rows), len(rows[0]), left, top, width, Inches(0.5) * len(rows))
    table = shape.table
    for c, w in enumerate(col_widths):
        table.columns[c].width = Inches(w)
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            cell.text = value
            para = cell.text_frame.paragraphs[0]
            para.font.size = Pt(size)
            para.font.bold = r == 0
            para.font.color.rgb = RGBColor(255, 255, 255) if r == 0 else INK
            cell.fill.solid()
            cell.fill.fore_color.rgb = BRICK if r == 0 else (SAGE if r % 2 else CREAM)


def build_diagram(slide):
    def box(left, top, width, height, label, fill=SAGE, size=15):
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
        shape.line.color.rgb = BRICK
        frame = shape.text_frame
        frame.word_wrap = True
        frame.text = label
        for para in frame.paragraphs:
            para.font.size = Pt(size)
            para.font.color.rgb = INK
            para.alignment = PP_ALIGN.CENTER
        return shape

    box(0.6, 1.8, 3.4, 4.6, "Band room\n\nshared board tasks\n@handle messages\nfull spec pasted into every handoff", fill=CREAM)
    box(4.5, 1.8, 3.0, 1.3, "coordinator\nplans, delegates, accepts")
    box(4.5, 3.3, 3.0, 1.3, "implementer\nbuilds, commits, reports evidence")
    box(4.5, 4.8, 3.0, 1.3, "reviewer\nverifies a named commit")
    box(8.2, 1.8, 4.5, 1.3, "Result repository\nstage-1 ... stage-4, mandates, docs")
    box(8.2, 3.3, 4.5, 1.3, "Isolated harness\nDocker build, shipped checks, no outbound network")
    box(8.2, 4.8, 4.5, 1.3, "Evidence\ncommit hash + verbatim output + VERDICT files")
    for top in (2.45, 3.95, 5.45):
        arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(7.6), Inches(top - 0.2), Inches(0.5), Inches(0.4))
        arrow.fill.solid()
        arrow.fill.fore_color.rgb = BRICK
        arrow.line.fill.background()


def build_flow(slide, steps):
    width = 12.1 / len(steps)
    for index, label in enumerate(steps):
        shape = slide.shapes.add_shape(MSO_SHAPE.CHEVRON, Inches(0.6 + index * width), Inches(1.9), Inches(width + 0.1), Inches(1.5))
        shape.fill.solid()
        shape.fill.fore_color.rgb = BRICK if index == len(steps) - 1 else SAGE
        shape.line.color.rgb = BRICK
        frame = shape.text_frame
        frame.word_wrap = True
        frame.text = label
        for para in frame.paragraphs:
            para.font.size = Pt(13)
            para.font.color.rgb = RGBColor(255, 255, 255) if index == len(steps) - 1 else INK
            para.alignment = PP_ALIGN.CENTER


def build():
    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    for spec in SLIDES:
        slide = base_slide(prs, spec["title"])
        kind = spec["kind"]
        if kind == "title":
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(2.4), Inches(11.5), Inches(3.5), size=22)
        elif kind == "bullets":
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(1.6), Inches(11.8), Inches(5.4), size=19)
        elif kind == "diagram":
            build_diagram(slide)
        elif kind == "table":
            widths = {4: [2.0, 3.0, 4.2, 2.9], 3: [4.2, 6.4, 1.5]}[len(spec["table"][0])]
            add_table(slide, spec["table"], Inches(0.8), Inches(1.6), Inches(sum(widths)), widths)
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(5.6), Inches(11.8), Inches(1.5), size=17)
        elif kind == "flow":
            build_flow(slide, spec["flow"])
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(4.0), Inches(11.8), Inches(2.5), size=19)
        elif kind == "images":
            left = 0.8
            for name in spec["images"]:
                picture = slide.shapes.add_picture(str(SHOTS / name), Inches(left), Inches(1.5), height=Inches(4.7))
                left += picture.width / 914400 + 0.3
            add_bullets(slide, spec["bullets"], Inches(0.8), Inches(6.4), Inches(11.8), Inches(0.9), size=16)
        slide.notes_slide.notes_text_frame.text = spec["notes"] + "\n\n" + SOURCES_COMMON
    prs.save(str(ROOT / "presentation.pptx"))

    lines = ["# TableKeeper presentation (text copy of presentation.pptx)", "",
             "Generated by `submission/build_presentation.py`. Source tags are rows in `submission/evidence/INDEX.md`.", ""]
    for number, spec in enumerate(SLIDES, start=1):
        lines += [f"## Slide {number}: {spec['title']}", ""]
        if spec["kind"] == "table":
            rows = spec["table"]
            lines.append("| " + " | ".join(rows[0]) + " |")
            lines.append("|" + "---|" * len(rows[0]))
            lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
            lines.append("")
        if spec["kind"] == "flow":
            lines += ["Flow: " + " -> ".join(spec["flow"]), ""]
        if spec["kind"] == "diagram":
            lines += ["Diagram: Band room (shared board tasks, @handle messages) containing coordinator, implementer and reviewer; "
                      "they produce the result repository, run the isolated harness, and leave evidence (commit hash, verbatim output, VERDICT files).", ""]
        if spec["kind"] == "images":
            lines += ["Images: " + ", ".join(f"`evidence/screenshots/{n}`" for n in spec["images"]), ""]
        lines += [f"- {b}" for b in spec["bullets"]]
        lines += ["", f"**Speaker notes:** {spec['notes']}", ""]
    (ROOT / "presentation.md").write_text("\n".join(lines), encoding="utf-8")
    print("built", len(SLIDES), "slides")


if __name__ == "__main__":
    build()
