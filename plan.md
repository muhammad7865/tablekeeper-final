# Tablekeeper — Stage 2 design brief and implementation plan

Owner: coordinator. Authoritative spec: `C:\Users\Orbit\Desktop\dark-factory-wearedevs\tablekeeper\spec\stage-2.md`
(identical to the room file `stage-2.md`); stage-1 spec `...\spec\stage-1.md` still applies in full.
Result repo: `C:\Users\Orbit\Desktop\tablekeeper-final`. Output folder: `stage-2\` (new).
Stage 1 plan archived at `docs/stage-1-plan.md`. Accepted Stage 1: `stage-1/` at `fd2e487` — **frozen, do not modify**.

## 1. Approach

`stage-2/` starts as a plain copy of the accepted `stage-1/` (no `.git`), then is extended. Same stack
(Python 3.12 stdlib + vendored `tzdata`), same single global lock, same Dockerfile shape. The service
additionally serves a static browser UI (HTML/CSS/JS files inside the image; no CDN, no web fonts from
the network, no build step needed).

## 2. Architecture decisions

| # | Decision | Reason |
|---|---|---|
| AD8 | Copy `stage-1/` → `stage-2/` and extend; never edit `stage-1/` | Stage folders are graded separately; stage 1 is accepted. |
| AD9 | Reservations store `table_ids` (list of 1–2); responses always include `table_ids`, plus `table_id` only when exactly one | §API of stage 2. One code path for singles and pairs. |
| AD10 | UI = vanilla JS SPA (`static/index.html`, `app.css`, `app.js`) served for `/`, `/signup`, `/login`, `/lookup` (text/html), assets under `/static/...` | No framework/build tooling; works offline; easy to keep testids exact. |
| AD11 | UI session = token + display name in `localStorage` | Survives navigation between routes and an export/import upgrade (tokens are preserved by import). |
| AD12 | UI sends `table_id` (not `table_ids`) for single-table bookings; `table_ids` only for pairs | Body stays stage-1 compatible, so a stage-1-era idempotency receipt replays identically after upgrade. |
| AD13 | Import accepts both stage-1 and stage-2 export states (migrate `table_id` → `table_ids`, missing `combinable` → `[]`); stored receipt responses are returned exactly as originally sent | §"Existing clients after an upgrade" + stage-1 §7/§10 (replay returns the original response). |
| AD14 | Every read (GET endpoints, export) also takes the lock | §"Concurrent bookings": requirements hold at every read; linearizable. |

## 3. API checklist (additions to stage 1)

- **Fixture:** restaurant `combinable`: list of unordered pairs of distinct table ids of that restaurant
  (absent → `[]`). Pairs only. Not transitive. Combination capacity = sum. Seeded reservations: `confirmed`
  unless `status: "cancelled"`; may carry `table_id` or `table_ids`. `GET /restaurants/{id}` includes `combinable`.
- **Availability:** `available_table_ids` unchanged (singles only). New `available_options`: every single
  table and every declared pair with `capacity >= party_size` and no overlapping confirmed reservation on
  any member; singles first in fixture order, then pairs in `combinable` order, pair `table_ids` in
  `combinable` order; each `{table_ids, capacity}`.
- **POST /reservations:** accepts `table_ids` (array of strings) or `table_id`. Both → 422 `validation_failed`;
  neither → 422; `table_ids` not an array / non-string member → 400 `malformed_request`; empty → 422;
  duplicate id → 422 `validation_failed`; more than two → 422 `combination_not_allowed`; unknown table or
  table of another restaurant → 404; pair not declared → 422 `combination_not_allowed`; any member overlapping
  → 409 `table_unavailable`; party > summed capacity → 422 `party_exceeds_capacity`. Keep stage-1 order for the
  rest: idempotency before field validation; then 404 → combination → invalid_local_time →
  outside_opening_hours → not_on_slot_grid → party_exceeds_capacity → 409.
  Response: `table_ids` always (in request order for singles; for pairs, `combinable` order), `table_id` iff one.
- **PATCH:** accepts `table_ids` or `table_id` (both → 422) under the same rules; overlap excludes itself.
  Cancel frees every table in the set.
- **Moves:** each move accepts `table_ids` (or `table_id`); no table may belong to overlapping resulting
  bookings (check every member). All stage-1 move rules unchanged.
- **Upgrade:** `POST /_test/import` accepts the stage-1 service's export unchanged (`track`, `format_version: 1`,
  stage-1 `state`): users, hashes, tokens, reservations, receipts survive; previously issued tokens work;
  replay of a stage-1 receipt (same user/path/key/body) returns 200 with the original body. Stage-2 export
  keeps `format_version: 1`.
- **Concurrency:** results equal some serial order; every read consistent.

## 4. UI checklist

Screens (HTML at URL): `/` search + grid, `/signup`, `/login`, `/lookup`. Consistent header/nav on all.
Exact `data-testid`s:
- Auth: `signup-email`, `signup-password`, `signup-display-name`, `signup-submit`, `login-email`,
  `login-password`, `login-submit`, `auth-error` (only present when there is an error), `current-user`
  (every screen when signed in; contains display name), `logout-button`. Signup signs you in.
- Search: `restaurant-select` (option values = restaurant ids), `date-input` (`YYYY-MM-DD`),
  `party-size-input`, `search-button`, `availability-grid`, `no-slots` (instead of grid when no slots).
  Cells `slot-{table_id}-{HH:MM}` for every table × slot with `data-available="true|false"` — true exactly
  when the table is in that slot's `available_table_ids` for the searched party size. Combination cells
  `slot-{t_a}+{t_b}-{HH:MM}` (combinable order) shown when the pair is available for the party size
  (i.e. appears in `available_options`), with `data-available`. Available cell click → booking form;
  unavailable → nothing; signed out → `auth-error` or navigate to `/login`.
- Out-of-order searches: tag each search with an increasing sequence number; apply a response only if it
  is the latest started search. Grid, table labels and form describe the latest search.
- Booking form: `booking-form`, `booking-summary` (every table label + local start time),
  `booking-party-size` (prefilled from search), `booking-submit`, `booking-error`.
  - Idempotency key generated when the form opens; reused while restaurant/tables/time/party size are
    unchanged; a field change → new key on next submit.
  - 201/200 → `confirmation` (`confirmation-reference` = exact reference text, `confirmation-details` =
    restaurant name + table label(s) + local start time, `confirmation-tables` = every table label).
    Form stays on screen; resubmitting unchanged returns the same reference, no error, no new booking.
  - 409 `table_unavailable` → `booking-error`, refresh availability, keep the form and inputs, no confirmation.
  - Network failure / no response → nonempty `booking-uncertain`, no `booking-error`, no new confirmation;
    the unchanged form retries with the same key and body; success removes uncertain/error and shows the
    original reference. A confirmed rejection (4xx) → `booking-error`.
  - Never fabricate a success from cached data.
- Lookup `/lookup`: `lookup-reference-input`, `lookup-submit`, `reservation-detail`, `reservation-status`
  (exactly `confirmed`/`cancelled`), `reservation-tables` (every table label), `reservation-cancel-button`
  (absent once cancelled), `reservation-error` (not found, or cancel refused e.g. 409 cutoff).
- Upgrade: signed-in browser stays signed in after import (token in localStorage); form state and pending
  retry identity (key + body) live in page memory and survive an import between requests without reload.
- Product quality: warm hospitality look, consistent type/spacing/colour system, obvious primary
  actions, distinct visual states (available, unavailable, selected, loading, success, refused, uncertain),
  human-readable restaurant/table labels (ids only where useful), combined tables read as seating
  options ("Tables 1 + 2 · seats 6"), visible labels, visible focus, good contrast, loading/empty/error
  states, works at 375 px wide and desktop with no horizontal page scroll (grid may scroll inside its own
  container).

## 5. Testing strategy

1. Implementer: extend `stage-2/tests/` with API tests for combinations/upgrade, plus browser tests
   if Playwright is available (the harness venv under WSL has it), run against the built container.
2. Harness (WSL; the Windows venv harness is broken on path/encoding):
   `wsl bash -lc "cd /mnt/c/Users/Orbit/Desktop/dark-factory-wearedevs && PYTHONPATH=/mnt/c/Users/Orbit/Desktop/dark-factory-wearedevs/.venv-wsl/lib/python3.12/site-packages python3.12 -m harness run --track tablekeeper --repo /mnt/c/Users/Orbit/Desktop/tablekeeper-final --stage 2 --mode isolated --out /mnt/c/Users/Orbit/Desktop/band-checks/<unique>"`
   Runs suites 1+2 against `stage-2/` (with `stage-1/` as upgrade source) and suite 3 as overshoot (should fail).
3. Reviewer: independent spec probes (API + browser) and harness run on the exact commit; also re-run the
   stage 1 harness to prove `stage-1/` is untouched.

## 6. Milestones

| M | Deliverable | Owner | Accept when |
|---|---|---|---|
| M1 | This plan published | coordinator | published |
| M2 | `stage-2/` API + UI + Dockerfile + RUN.md + tests, committed | implementer | commit + own tests + harness `claimed stage: 2` |
| M3 | Independent review | reviewer | written verdict with evidence |
| M4 | Fix loop | implementer ↔ reviewer | reviewer ACCEPT on named commit |
| M5 | Coordinator isolated harness `--stage 2` and `--stage 1` | coordinator | both claim their stage |

## 7. Architecture

```arch
{
  "kind": "layered",
  "title": "Tablekeeper Stage 2 — API + browser UI in one container",
  "layers": [
    { "id": "clients", "title": "Clients", "items": [
      { "id": "browser", "label": "Browser (Playwright / diners)" },
      { "id": "api_client", "label": "API clients (harness)" }
    ] },
    { "id": "ui", "title": "Browser UI (static, served by the service, no CDN)", "items": [
      { "id": "ui_shell", "label": "index.html + app.css + app.js (routes /, /signup, /login, /lookup)" },
      { "id": "ui_session", "label": "Session: token + display name in localStorage" },
      { "id": "ui_search", "label": "Search grid with latest-request-wins sequencing" },
      { "id": "ui_booking", "label": "Booking form: idempotency key per unchanged form, uncertain/error/retry states" }
    ] },
    { "id": "http_layer", "title": "HTTP layer (ThreadingHTTPServer, 0.0.0.0:$PORT)", "items": [
      { "id": "router", "label": "Router: HTML screen routes, static assets, JSON API" },
      { "id": "auth_mw", "label": "Bearer token auth" },
      { "id": "idem_mw", "label": "Idempotency resolver (user, path, key)" }
    ] },
    { "id": "domain", "title": "Domain logic", "items": [
      { "id": "time_svc", "label": "Local time / DST (unchanged from stage 1)" },
      { "id": "avail_svc", "label": "Availability: available_table_ids + available_options (singles, declared pairs)" },
      { "id": "booking_svc", "label": "Create / cancel / amend / moves over table sets (1 or 2 tables)" },
      { "id": "snapshot_svc", "label": "Reset / export / import incl. stage-1 export migration" }
    ] },
    { "id": "state", "title": "State (in-memory, one global lock for reads and writes)", "items": [
      { "id": "store", "label": "Store: users, tokens, restaurants (+combinable), reservations (table_ids), receipts" }
    ] }
  ],
  "flows": [
    { "from": "browser", "to": "ui", "label": "loads HTML/CSS/JS" },
    { "from": "ui", "to": "http_layer", "label": "fetch JSON API (same origin)" },
    { "from": "api_client", "to": "http_layer", "label": "HTTP/1.1 JSON" },
    { "from": "http_layer", "to": "domain", "label": "validated request" },
    { "from": "domain", "to": "state", "label": "linearizable read/write under lock" }
  ]
}
```
