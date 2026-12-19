# Tablekeeper — Stage 3 design brief and implementation plan

Owner: coordinator. Authoritative spec: `C:\Users\Orbit\Desktop\dark-factory-wearedevs\tablekeeper\spec\stage-3.md`
(identical to the room file `stage-3.md`); `stage-1.md` and `stage-2.md` still apply in full.
Result repo: `C:\Users\Orbit\Desktop\tablekeeper-final`. Output folder: `stage-3\` (new).
Frozen accepted stages: `stage-1/` (fd2e487) and `stage-2/` (accepted at ce8028e). Earlier plans: `docs/`.
Shipped stage-3 tests are only ~11% of the graded suite — the spec is the contract.

## 1. Approach

`stage-3/` = copy of accepted `stage-2/` (no `.git`, no `__pycache__`), extended. Same stack, same single
global lock, same UI (no new screens). Work in three checkpoints, each committed and tested:

- **A — policies, terms, revisions, explain, history, decision**
- **B — recurring series**
- **C — moves under policies, combined-table history, import of stage-1/2/3 exports, concurrency**

## 2. Architecture decisions

| # | Decision | Reason |
|---|---|---|
| AD15 | Copy stage-2 → stage-3; never edit stage-1/ or stage-2/ | Folders graded separately; both accepted. |
| AD16 | Per restaurant: list of policies (policy 0 = fixture rules); `select_policy(rest, local_date)` = greatest `effective_from` ≤ date, ties → greatest version | Spec "Policies and accepted terms". One function used by availability, create, amend, moves, series. |
| AD17 | Reservation stores `revision`, `accepted_terms` (snapshot incl. `policy_version`, no `effective_from`), and `ends_at` computed from accepted duration | Publication must never change existing bookings. |
| AD18 | History = append-only list per reservation; entries carry `seq`, `at`, `event`, `changes`, `revision`, `accepted_terms` (deep copy) | Old entries never acquire newer terms. |
| AD19 | Internal `restaurant_revision` counter per restaurant (starts 0 at reset; +1 per successful new booking, real amendment, cancellation, policy publication, series adoption once, moves batch once); kept in export; **not** exposed by any stage-3 endpoint | Spec mentions it; stage 4 exposes it. Keeps stage 3 from implementing stage 4. |
| AD20 | Series: `series_id`, owner, `interval_weeks`, `revision`, ordered occurrence list `{index, reference, exception}` | Spec "Recurring reservations". |
| AD21 | Import accepts stage-1, stage-2 and stage-3 export states; missing stage-3 fields get defaults (revision 1, terms = policy 0 snapshot, history = one synthetic `created` entry, managers [], policies [], series none) | Upgrade requirement; adoption must work on imported bookings. |

## 3. Requirement checklist

### 3.1 Availability explain
- `explain` optional; only value `true` accepted; any other value (incl. `false`, `1`, empty) → 422.
  Without it, response shape unchanged (no `explain` key at all).
- With it, every slot gets `explain`: every table exactly once in fixture order, each
  `{table_id, policy_version, available, rules:[{rule:"capacity",holds},{rule:"no_overlap",holds}]}`;
  both rules always present in that order; `available` = both hold; available ids == `available_table_ids`.
- Closed day → `slots: []`. Slots with no available table still appear with full explain.
- Availability (slots, grid, duration, capacities, hours) uses the policy selected for the searched local date.

### 3.2 Policies
- Fixture restaurant may have `manager_user_ids` (default []).
- `POST /restaurants/{id}/policies`: auth (401) → idempotency key (§7 rules) → unknown restaurant 404 → non-manager 403
  `forbidden` → validation 422 → 201 with supplied policy + `policy_version` (1,2,… per restaurant).
  Check order between 404/403 and idempotency: keep stage-1 order (auth, key, parse, idempotency resolve, then 404, 403, 422).
- Required fields: `effective_from` (real YYYY-MM-DD), `slot_minutes` and `reservation_duration_minutes` ints 1..1440,
  `cancellation_cutoff_minutes` int 0..10080, `opening_hours` (stage-1 rules, no duplicate weekdays, opens<closes),
  `capacities` with exactly the restaurant's table ids, ints 1..100. Booleans are not integers. Unknown fields ignored.
  Invalid → 422, no version consumed. Failed writes and replays allocate no version.
- `GET /restaurants/{id}/policies` public → `{"policies":[...]}` publication order, policy 0 omitted; 404 unknown restaurant.
- `GET /restaurants/{id}` still returns the original fixture configuration.

### 3.3 Reservations: terms, revision, amendments
- Every reservation response gains `revision` (1 at creation) and `accepted_terms`
  `{policy_version, slot_minutes, reservation_duration_minutes, cancellation_cutoff_minutes, opening_hours, capacities}`.
  Seeded/imported bookings: revision 1, policy 0.
- Create validates against the policy for the booking's local start date (grid, hours, duration, capacity incl. pair sums).
- Cancel: checks accepted cutoff vs current start; increments revision once; repeat cancel no change.
- Real amendment: old accepted cutoff first, then validate **all** resulting fields against the policy of the resulting start date;
  atomically replace terms + end time, revision +1. No-op amendment: still needs confirmed + editable (cutoff) booking,
  keeps terms/end/revision, no history. Failed amendment changes nothing.
- `expected_revision` on PATCH (optional): non-integer/bool/≤0 → 422; positive integer ≠ current → 409 `stale_revision`
  before cutoff/validation. Concurrent amendments with the same revision: at most one real change succeeds.
- Idempotent replays return the original response, including original revision and terms.

### 3.4 History and decision
- `GET /reservations/{reference}/history`, `GET /reservations/{reference}/decision`: owner only; anyone else **or no token** → 404.
- Entries: `seq` from 1, +1 each; `created` lists `table_id`, `starts_at_local`, `party_size` (from null);
  `changed` lists only changed fields in order `table_id`, `starts_at_local`, `party_size`; `cancelled` has empty changes;
  each entry has resulting `revision` and complete `accepted_terms`. No-op PATCH → no entry; replay → no entry.
- Pairs: creation uses `table_ids` (null → pair) instead of `table_id`; a change involving a pair uses `table_ids` with complete
  before/after lists; set order = combinable order; a reversed input pair is the same set (not an amendment by itself).
- Decision: `{reference, revision, accepted_terms}` also after cancellation.

### 3.5 Series
- `POST /series` (auth 401, idempotency key required): body `{anchor_reference, count 2..12, interval_weeks 1..4}`; bad values
  incl. booleans → 422; unknown/other owner anchor → 404; cancelled → 409 `reservation_cancelled`; already adopted → 409
  `already_in_series`; anchor must satisfy its accepted cutoff (→ 409 `cutoff_passed`).
- Occurrence i: anchor local date + i×interval_weeks×7 days, same local clock time, anchor's party size and table selection;
  each selects its own date's policy; ordinary opening/DST/grid/capacity/occupancy rules; nonexistent local time →
  `invalid_local_time` for the whole adoption; first failing occurrence (index order) decides the error. All-or-nothing:
  no reservations, histories, counters, receipts survive failure.
- 201 `{series_id, revision:1, interval_weeks, occurrences:[{index, reference, exception:false, reservation:{...}}]}`;
  occurrence 0 is the anchor unchanged (its response equals a plain GET of the anchor). Generated ones are ordinary
  reservations (lists, occupancy, history with `created`).
- `GET /series/{id}`: owner only, else 404 (also without token); current states.
- Real individual PATCH of an occurrence → `exception: true` permanently, series revision +1. Cancel → series revision +1,
  not an exception; repeat cancel nothing. Cancelling the anchor does not cancel siblings. Replays return the original response.

### 3.6 Moves under policies
- Each real change in `POST /reservation-moves` = PATCH semantics (old cutoff, new date's policy); optional per-move
  `expected_revision` with PATCH rules; no-op keeps terms/history. Atomic; each changed booking +1 revision and one `changed`
  entry; restaurant revision +1 per batch; each affected series revision +1 once; changed occurrences become exceptions.
  Failed batch/replay changes nothing.

### 3.7 Upgrade
- Import accepts stage-1, stage-2 and stage-3 exports unchanged; tokens, references, receipts remain valid; adoption works
  on imported bookings. Stage-3 export keeps `track:"tablekeeper", format_version:1` and includes all new state.

## 4. Testing strategy
1. Implementer: extend `stage-3/tests/test_api.py` per checkpoint; run against the built container; `node --check` on UI JS
   if touched (UI should not need changes).
2. Harness (WSL): `--stage 3 --mode isolated` runs suites 1–3 against `stage-3/` (stage-2 folder as upgrade source),
   suite 4 as overshoot (should fail).
3. Reviewer: board task, independent probes for every checklist item, imports of real stage-1 and stage-2 exports, concurrency
   (same `expected_revision`), harness on the exact commit.

## 5. Milestones
| M | Deliverable | Owner | Accept when |
|---|---|---|---|
| M1 | This plan | coordinator | published |
| M2 | Checkpoints A, B, C committed in `stage-3/` with tests | implementer | commits + pasted test output + harness `claimed stage: 3` |
| M3 | Independent review (board task) | reviewer | verdict with evidence |
| M4 | Fix loop | implementer ↔ reviewer | reviewer ACCEPT on a named commit |
| M5 | Coordinator isolated `--all` | coordinator | stage-1 → 1, stage-2 → 2, stage-3 → 3 |

## 6. Architecture

```arch
{
  "kind": "layered",
  "title": "Tablekeeper Stage 3: policies, history, series (single container)",
  "layers": [
    { "id": "clients", "title": "Clients", "items": [
      { "id": "browser", "label": "Browser UI (unchanged from stage 2)" },
      { "id": "api_client", "label": "API clients (harness)" }
    ] },
    { "id": "http_layer", "title": "HTTP layer (ThreadingHTTPServer, 0.0.0.0:$PORT)", "items": [
      { "id": "router", "label": "Router: screens, static, JSON API incl. /policies, /history, /decision, /series" },
      { "id": "auth_mw", "label": "Bearer auth (history/decision/series: 404 for non-owner or no token)" },
      { "id": "idem_mw", "label": "Idempotency: reservations, moves, policies, series" }
    ] },
    { "id": "domain", "title": "Domain logic", "items": [
      { "id": "policy_svc", "label": "Policy store + selection by local start date (policy 0 = fixture)" },
      { "id": "avail_svc", "label": "Availability + explain (capacity, no_overlap per table)" },
      { "id": "booking_svc", "label": "Create / amend / cancel / moves with accepted_terms + revision + expected_revision" },
      { "id": "history_svc", "label": "Per-reservation history (seq, event, changes, revision, accepted_terms)" },
      { "id": "series_svc", "label": "Series adoption (all-or-nothing), exceptions, series revision" },
      { "id": "snapshot_svc", "label": "Reset / export / import (stage-1, stage-2, stage-3 states)" }
    ] },
    { "id": "state", "title": "State (in-memory, one global lock)", "items": [
      { "id": "store", "label": "Store: users, tokens, restaurants (+managers, policies, restaurant_revision), reservations (+revision, terms), histories, series, receipts" }
    ] }
  ],
  "flows": [
    { "from": "clients", "to": "http_layer", "label": "HTTP/1.1 JSON + HTML" },
    { "from": "http_layer", "to": "domain", "label": "validated request" },
    { "from": "domain", "to": "state", "label": "linearizable read/write under lock" }
  ]
}
```
