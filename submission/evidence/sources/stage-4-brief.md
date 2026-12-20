# Tablekeeper — Stage 4 design brief and implementation plan

Owner: coordinator. The authoritative spec is `C:\Users\Orbit\Desktop\dark-factory-wearedevs\tablekeeper\spec\stage-4.md`. Stages 1–3 still apply in full. The rules come from `dark-factory-wearedevs\docs\participant-guide.md`.

Accepted and frozen:

| Stage | Commit |
|---|---|
| `stage-1/` | fd2e487 |
| `stage-2/` | ce8028e |
| `stage-3/` | 2084b71 |

Earlier plans are archived in `docs/stage-N-plan.md`.

## 1. Approach

1. Copy `stage-3/` to `stage-4/` (no `.git`, no `__pycache__`) and extend the copy. The other stage folders are never edited, unless a genuine regression is found and the coordinator approves the change.
2. Keep the same stack: Python 3.12 stdlib, one global lock, in-memory state, and vendored `tzdata`. The `Dockerfile` and `RUN.md` are carried forward with names changed to stage 4.
3. Build in two checkpoints, each committed and verified before the next:
   - **D. Closures and replanning:** preview, apply, closures in occupancy, explain and errors, and the restaurant revision.
   - **E. Series amendments:** amend, repairs of series members, upgrade import of stage 1–3 exports, and concurrency.
4. Evidence for each checkpoint is the commit hash and the verbatim output of `band-checks/handoff/s4-verify.sh`, which shows `OK` and 0 server tracebacks. After E there is an isolated `--stage 4` harness run that claims stage 4.

The shipped stage-4 checks cover about 21% of the grader. The plan is built to the spec text.

## 2. Architecture decisions

- **AD22 — One occupancy choke point.** A single function decides whether a table is busy for a UTC interval. It considers:
  - confirmed bookings, excluding a set of references being rewritten;
  - applied closures.

  Every path uses it: availability (including `explain`), create, PATCH, moves, series adoption, series amend and the planner. A closure makes explain's `no_overlap` false, exactly as a conflicting booking does. Create, amend, moves and series operations reject a closed table with 409 `table_unavailable`.
- **AD23 — Restaurant revision.** There is a per-restaurant counter. It is 0 after a reset and is incremented once for each successful:
  - new booking;
  - real amendment;
  - cancellation;
  - policy publication;
  - plan application.

  No-ops, failures, previews and replays do not increment it. Atomic multi-record operations increment it **once per operation**. This applies to moves, series adoption and series amend. It matches the spec's explicit "once for the whole plan" and "once for the entire operation", and stage-3 already does this. The counter is exposed only as `restaurant_revision` in replan responses, and it is exported and imported.
- **AD24 — Planner.** These are the rules for `POST /restaurants/{id}/replans`.
  - **Auth and errors:** manager, idempotency key, 401/403/404 as for stage-3 policies.
  - **Unknown table:** 404 `not_found`.
  - **Interval validation:** `from` and `to` must be ISO-8601 instants with explicit offsets, and `from < to`. Otherwise the response is 422 `validation_failed`.
  - **Considered bookings:** every confirmed booking at the restaurant whose `[start, end)` overlaps `[from, to)`, on any table. All other bookings are fixed.
  - **Limits:** more than 6 tables, more than 4 declared pairs or more than 6 considered bookings gives 422 `planning_limit`.
  - **Options per booking:** singles in fixture order, then declared pairs in declared order. The rank starts at 0 over that whole list. An option qualifies only if:
    - its capacity is at least the party size, using the booking's **own accepted_terms** capacities (a pair's capacity is the sum);
    - it has no conflict with fixed bookings;
    - it has no conflict with applied closures;
    - it has no conflict with the proposed closure;
    - it has no conflict with other bookings' assignments in the same plan.
  - **Cutoffs:** diners' cutoffs are ignored.
  - **Objective:** minimize the lexicographic tuple `(moved_count, unused_seats, rank vector in ascending reference order)`. "Moved" means the assigned set differs from the current set.
  - **Search:** depth-first search over bookings in reference order, trying options in rank order. Prune when the partial `moved` count exceeds the best found, then on unused seats. The search is bounded at 10^6 nodes and is deterministic.
  - **No feasible plan:** 409 `no_feasible_plan`, with nothing stored.
  - **Success:** return 201 `{plan_id, restaurant_revision (current), closure {table_id, from, to}, assignments [{reference, table_ids, changed}], moved_count, unused_seats}`. `closure.from` and `closure.to` echo the request strings. The stored plan is `{id, restaurant_id, base_revision, closure in UTC, assignments, applied_key, response}`.
  - **Side effects:** the preview stores only the plan.
- **AD25 — Apply.** These are the rules for `POST /restaurants/{id}/replans/{plan_id}/apply`.
  - **Request:** body `{}`, manager, idempotency key.
  - **Errors, checked in this order:**
    1. Auth: 401, then 404 for an unknown restaurant, then 403.
    2. Unknown plan, or a plan from another restaurant: 404.
    3. Plan already applied under a different key: 409 `plan_already_applied`.
    4. `restaurant_revision != base_revision`: 409 `stale_plan`.
  - **Replay:** a replay of the successful key returns 200 with the original response, even after later changes. The idempotency receipt does this.
  - **Atomic effects, all under the lock:**
    - Record the closure.
    - For each moved booking:
      - set `table_ids`;
      - increment `revision` by 1;
      - append a history entry: `event: "reassigned"`, `changes`: one `table_ids` change `{field: "table_ids", from, to}`, `plan_id`, revision, and unchanged accepted_terms.
    - Increment the series revision once per affected series. Exception flags and scheduled dates are untouched.
    - Increment the restaurant revision once.
  - **Response:** 201 `{plan_id, restaurant_revision (new), reservations: [public reservation, for every considered booking, in reference order]}`.
  - **Other restaurants:** a closure at another restaurant does not change this restaurant's revision, so its plans stay valid.
- **AD26 — Series scheduled dates.** Each occurrence stores `scheduled_date`, its original local date. It is set at adoption to the anchor's local date plus i×interval×7 days. Imported series without it are given dates derived from a non-exception member. Repairs never change it.
- **AD27 — Series amend.** These are the rules for `POST /series/{id}/amend`.
  - **Access:** owner-only, idempotent. An unknown or foreign series is 404; no token is 401.
  - **Validation:** `expected_revision` must be an integer ≥ 1. `from_index` must be an integer in `0..count-1`. `local_time` must be exactly `HH:MM`, within `00:00..23:59`. Booleans are invalid. Any of these fails with 422 `validation_failed`. Unknown fields are ignored.
  - **Stale check:** a series revision mismatch gives 409 `stale_revision`. It is checked before any cutoff or booking validation.
  - **Eligible occurrences:** index ≥ from_index, not cancelled, not exception. The new start is `scheduled_date` + `local_time`, with the same tables and party size. A change with identical fields is a no-op and keeps its terms.
  - **Each real change:**
    1. Check the old accepted cutoff (409 `cutoff_passed`).
    2. Resolve the local time (422 `invalid_local_time` if it does not exist; a repeated time takes the first occurrence).
    3. Select the new date's policy and validate under it: opening hours (422 `outside_opening_hours`) and capacity (422 `party_exceeds_capacity`).
  - **Conflicts:** occupancy is checked against everything except the rewritten set, and among the rewritten occurrences themselves.
  - **Error precedence:** non-occupancy errors first, in index order. Otherwise 409 `table_unavailable`.
  - **Failure:** changes nothing.
  - **Success:** 201 with the current series response. Each changed occurrence gets one `changed` history entry and revision +1. The series revision and the restaurant revision each get +1 once, if anything changed. No exception marks are set.
  - **Nothing to change:** an all-no-op or empty request returns 201 with no revision changes.
  - **Concurrency:** under the global lock, two amends with the same expected_revision cannot both make a real change.
- **AD28 — Upgrade.** Import accepts stage-1, stage-2, stage-3 and stage-4 exports.
  - Missing closures, plans and `restaurant_revision` default to empty or 0.
  - Imported series get `scheduled_date` (AD26).
  - Receipts, histories, tokens and retries stay valid.
  - The export includes closures, plans, restaurant revisions and scheduled dates.

## 3. Requirement checklist (reviewer and implementer)

### 3.1 Replan preview
- [ ] Auth: 401 / 403 non-manager / 404 unknown restaurant / unknown table 404. Idempotency key required (400 missing).
- [ ] Validation:
  - `from`/`to` without an offset, malformed, or with `from >= to` → 422;
  - wrong JSON types → 400 `malformed_request` per stage-1 §5.
- [ ] Considered set: every confirmed booking that overlaps `[from,to)` on any table, half-open at the boundaries. Cancelled bookings are excluded.
- [ ] Options:
  - capacity under accepted_terms (an older policy can have different capacities);
  - only declared pairs;
  - excluded when they conflict with applied closures, fixed bookings or each other.
- [ ] Objective order:
  - minimal moves;
  - then unused seats;
  - then the rank vector by reference;
  - the solution is deterministic.
- [ ] Limits: 422 `planning_limit` only beyond 6 tables / 4 pairs / 6 bookings.
- [ ] Results:
  - 409 `no_feasible_plan` changes nothing;
  - a preview changes no state, revisions or history;
  - an empty considered set gives `assignments: []`;
  - a replay returns 200 with the same body.

### 3.2 Apply
- [ ] Errors: 404 unknown or foreign plan, 409 `stale_plan` after any increment, 409 `plan_already_applied` with a different key.
- [ ] Replay: 200 with the original body, even after later changes.
- [ ] Moved bookings:
  - revision +1;
  - one `reassigned` entry carrying the `table_ids` change and `plan_id`;
  - times and terms identical.
- [ ] Unmoved bookings gain nothing. Restaurant revision +1 once. Series revision +1 per affected series.
- [ ] After the closure:
  - availability excludes the closed table and pairs containing it;
  - explain shows `no_overlap: false`;
  - create, PATCH, moves and series operations return 409 `table_unavailable`;
  - the lookup and confirmation UI shows the new tables.
- [ ] Concurrent applies never leave partial moves. A closure at another restaurant does not make a plan stale.

### 3.3 Series amend
- [ ] Validation as in AD27, including booleans and a bad `local_time` such as `24:00` or `9:00`.
- [ ] Stale check before cutoff.
- [ ] Unchanged occurrences:
  - exceptions and cancelled occurrences are untouched;
  - so are indices before `from_index`;
  - scheduled dates are kept, even after a repair moved tables.
- [ ] Each real change re-adopts the policy for its date. Precedence rules as in AD27. Failure is atomic.
- [ ] Revisions:
  - +1 per changed occurrence;
  - series +1, restaurant +1 once;
  - no-op and empty requests don't change revisions.
- [ ] Replay returns 200 with the original response after later edits. Concurrent same-revision amends: at most one real change.

### 3.4 Upgrade and regression
- [ ] Import real stage-1, stage-2 and stage-3 exports, including series with moved and cancelled occurrences, then amend and replan on them.
- [ ] Stage 1–3 suites still pass against `stage-4/`, including the browser.

## 4. Risks
- **Planner cost** at the 6×10 option bound: pruning plus a node cap keeps it under a second, so the planner can run under the lock.
- **Definition of "considered" bookings:** it means every overlapping booking, not only those on the closed table. Other overlapping bookings may move only if that improves the objective, which it never does. They still appear in `assignments` with `changed: false`.
- **Accepted-terms capacity vs current policy:** this is a likely hidden test.
- **Revision counting** for multi-record operations (AD23).
- **Scheduled dates** for imported series (AD26).

## 5. Roles and evidence

| Role | Seat | Responsibilities |
|---|---|---|
| Implementer | `implementer` | Shared task, checkpoints D and E, commits, verify output, harness `--out s4-impl-01` |
| Reviewer | `reviewer` | Separate board task. Probes written now from the spec; after the named commit: Docker build, probes, regression probes (stage 1/2/3 and browser), isolated harness, ACCEPT/REJECT with severity |
| Coordinator | `coordinator` | Verify every claim, route the review, fix loop until Critical, High and Medium findings are resolved, final isolated `--all` run, submission readiness |

## 6. Architecture

```arch
{
  "kind": "layered",
  "title": "Tablekeeper Stage 4: closure replanning and series amendments (single container)",
  "layers": [
    { "id": "clients", "title": "Clients", "items": [
      { "id": "browser", "label": "Browser UI (stage-2 screens; reflect applied plans via existing APIs)" },
      { "id": "api_client", "label": "API clients (harness, managers, diners)" }
    ] },
    { "id": "http_layer", "title": "HTTP layer (ThreadingHTTPServer, 0.0.0.0:$PORT)", "items": [
      { "id": "router", "label": "Router: stage-3 routes + /restaurants/{id}/replans, /replans/{plan_id}/apply, /series/{id}/amend" },
      { "id": "auth_mw", "label": "Bearer auth: manager-only replans (401/403/404), owner-only series amend (401/404)" },
      { "id": "idem_mw", "label": "Idempotency receipts (2xx only): reservations, moves, policies, series, replans, apply, amend" }
    ] },
    { "id": "domain", "title": "Domain logic", "items": [
      { "id": "policy_svc", "label": "Policy store + selection by local date (unchanged)" },
      { "id": "occupancy_svc", "label": "Occupancy check: bookings + applied closures (single choke point)" },
      { "id": "avail_svc", "label": "Availability + explain (closure makes no_overlap false)" },
      { "id": "booking_svc", "label": "Create / amend / cancel / moves (409 table_unavailable on closed tables)" },
      { "id": "planner_svc", "label": "Replan solver: bounded exhaustive search, lexicographic objective, deterministic" },
      { "id": "plan_apply_svc", "label": "Plan apply: stale check, atomic reassign, history 'reassigned', series revs" },
      { "id": "series_svc", "label": "Series adoption + amend (all-or-nothing, scheduled dates, precedence)" },
      { "id": "revision_svc", "label": "restaurant_revision counter (exposed in replan responses)" },
      { "id": "snapshot_svc", "label": "Reset / export / import (stage-1..4 states, closures, plans)" }
    ] },
    { "id": "state", "title": "State (in-memory, one global lock)", "items": [
      { "id": "store", "label": "Store: users, tokens, restaurants (+closures, restaurant_revision), reservations, histories, series (+scheduled dates), plans, receipts" }
    ] }
  ],
  "flows": [
    { "from": "clients", "to": "http_layer", "label": "HTTP/1.1 JSON + HTML" },
    { "from": "http_layer", "to": "domain", "label": "validated request" },
    { "from": "planner_svc", "to": "occupancy_svc", "label": "conflict checks" },
    { "from": "domain", "to": "state", "label": "linearizable read/write under lock" }
  ]
}
```
