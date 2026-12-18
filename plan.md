# Tablekeeper — Stage 1 design brief and implementation plan

Owner: coordinator. Authoritative spec: `C:\Users\Orbit\Desktop\dark-factory-wearedevs\tablekeeper\spec\stage-1.md`
(identical to the room file `stage-1.md`). Result repo: `C:\Users\Orbit\Desktop\tablekeeper-final`.
Output folder: `C:\Users\Orbit\Desktop\tablekeeper-final\stage-1\` (Dockerfile, RUN.md, source, own tests).

## 1. Repository state (2026-12-19)

- Reference repo `dark-factory-wearedevs` @ `803560d`: specs, shipped partial tests
  (`tablekeeper/test/stage_1`, ~83% of suite), harness CLI (`python -m harness`), a Python scaffold
  (`scaffold/app.py`, `passwords.py`). Read-only for us. Never edit specs or tests.
- Result repo `tablekeeper-final` @ `c48d7ab`: README, `mandates/` only. No `stage-1/` yet.
  Required final layout: `README.md`, `FACTORY.md`, `mandates/`, `room.json`, `stage-N/`.
- Tools on host: Docker 29.6, Python 3.11 (harness venv at `dark-factory-wearedevs\.venv`), Node, Go.

## 2. Architecture decisions

| # | Decision | Reason |
|---|---|---|
| AD1 | **Python 3.12, standard library only** (`http.server.ThreadingHTTPServer`, `json`, `zoneinfo`, `hashlib.scrypt`, `threading`), plus the `tzdata` pip package vendored at build | Matches the reference scaffold (existing evidence), no framework to learn, nothing to fetch at runtime. |
| AD2 | **In-memory state, single process, one global `threading.Lock`** around every read-modify-write | Spec allows ephemeral state. One lock makes check-then-commit atomic: no double booking, exactly-one-201 for concurrent idempotent requests, all-or-nothing batch moves. Throughput is ample for 50 in-flight. |
| AD3 | **Never hash passwords while holding the lock** | scrypt is ~50–100 ms; hash outside the lock, then take the lock to insert/verify-lookup. Keeps 50 concurrent requests under the 5 s timeout. |
| AD4 | Docker base `python:3.12-slim`, `pip install tzdata` at build, `CMD python -u app.py`, `ENV PORT=8080` | IANA rules available offline; no runtime network. |
| AD5 | Occupancy stored as absolute UTC instants `[start, start+duration)` | DST-correct overlap; duration is absolute time (§9). |
| AD6 | Idempotency receipts keyed by `(user_id, path, key)`, storing canonical body, status and response JSON; only stored for successful (2xx) outcomes | §7: same key + different path is a new request; failed requests leave the key reusable. |
| AD7 | Export state = full JSON dump of the store (users with password hashes, tokens, restaurants, reservations, receipts, counters) | §10 requires tokens, receipts, references, timestamps to survive import unchanged. |

Code layout suggestion (implementer may refine): `stage-1/app.py` (server/router), `store.py`,
`timeutil.py`, `validation.py`, `passwords.py`, `tests/` (own unit/integration tests).

## 3. Requirement checklist (build to the spec, not the shipped tests)

**Runtime:** listen `0.0.0.0:$PORT` (default 8080); `GET /health` → 200 `{"status":"ok"}`;
all JSON responses `application/json; charset=utf-8`; never 5xx (catch-all handler → still never
leak a 500 for client input); unknown body fields and query params ignored; IDs ≤ 64 chars
(also in fixtures). Timestamps RFC 3339 with explicit offset (restaurant tz for `starts_at`/`ends_at`;
`created_at` may be `+00:00`).

**Errors:** body `{"error":{"code","message"}}` on every 4xx/5xx. 400 `malformed_request` = body
not parseable / not a JSON object / field of wrong JSON type. 422 `validation_failed` = missing
field, bad format/range. Special: `party_size` any non-integer (string, bool, float, <1) → 422;
`starts_at_local` string not matching bare `YYYY-MM-DDTHH:MM` → 422 (a non-string type → 400).
Query integers must be plain digits (`1e9`, `4.0`, `+4` → 422). Unknown route → 404 `not_found`.

**Reset (`POST /_test/reset`)**: replace everything (users, tokens, reservations, receipts) with
the fixture → 204. Seeded users log in immediately (hash at reset — keep reset under 10 s; hashing
several users is fine). Seeded reservations: fields of POST body + `id`, `reference`, `user_id`,
status confirmed; `created_at` = given value or reset time.

**Auth:** signup 201 / login 200 `{user_id, display_name, token}`; 409 `email_taken`;
password < 8 → 422; email not `local@domain` → 422; bad login → 401 `unauthenticated`.
Missing/malformed/unknown bearer → 401. Tokens never expire, many per user. scrypt hashing.
Email match: treat case-insensitively is optional; must at least be exact-match consistent.

**Public:** `GET /restaurants` (`{restaurants:[{id,name,timezone}]}`), `GET /restaurants/{id}`
(full fixture shape incl. `tables`, `opening_hours`; 404 unknown), `GET /availability`.

**Availability:** all three params required (missing → 422); invalid date / party_size → 422;
unknown restaurant → 404. Iterate wall-clock times `opens, opens+slot, …`; skip local times
that don't exist (spring forward); resolve ambiguous ones to the **first** occurrence (fold=0),
listing each wall-clock time once; include slot iff `start_instant + duration <= closes_instant`.
`available_table_ids`: tables with `capacity >= party_size` and no overlapping **confirmed**
reservation, fixture order; empty list slots still appear. Closed weekday → `slots: []`.

**POST /reservations** (order of checks): auth 401 → `Idempotency-Key` absent/empty 400,
length > 255 → 422 → body parse 400 → idempotency resolution (replay 200 identical body /
different body 409 `idempotency_key_reuse`, even if new body invalid) → field validation 422 →
restaurant/table 404 (table must belong to the restaurant) → `invalid_local_time` → opening hours
(closed day, before opens, end after closes → `outside_opening_hours`) → grid `not_on_slot_grid`
→ capacity `party_exceeds_capacity` → overlap 409 `table_unavailable` → 201. Past start times are
allowed. `reference` 6–12 `[A-Z0-9]`, unique (also vs seeded), never changes. Concurrent identical
requests with unused key: exactly one 201, others 200 with same body; takes effect once.

**GET /reservations** caller's own, `starts_at` desc, confirmed + cancelled. **GET /reservations/{ref}**
404 unless caller's. **Cancel**: idempotent (already cancelled → 200 current state, check this
before cutoff); `now >= starts_at - cutoff` → 409 `cutoff_passed`; frees table immediately.
**PATCH**: subset of `table_id`, `starts_at_local`, `party_size`; same validation as POST; cancelled →
409 `reservation_cancelled`; cutoff against **current** start → 409 `cutoff_passed`; overlap check
excludes the booking itself; atomic (failed patch changes nothing); reference/id unchanged.

**DST (§9):** Berlin 2026-03-29 02:00→03:00, 2026-10-25 03:00→02:00; New York 2026-03-08,
2026-11-01. Nonexistent → 422 `invalid_local_time`; ambiguous → first occurrence;
`ends_at` = start + duration in absolute minutes, rendered in local offset.

**Export/import (§10):** `GET /_test/export` → 200 `{track:"tablekeeper", format_version:1, state:{…}}`,
atomic snapshot (deep copy under lock). `POST /_test/import` with that whole object → 204, atomic
full replacement; invalid JSON → 400; missing fields / wrong track / wrong version / invalid state →
422 `validation_failed` **without changing state** (validate fully before swapping). Preserve
hashes, tokens, ids, references, statuses, timestamps, receipts (single + batch), ID/reference
counters so new IDs don't collide. Reset clears imported state.

**POST /reservation-moves (§11):** auth + idempotency (same rules as §7). `moves` 1..8 objects,
distinct string `reference`s; bad shape/duplicates → 422. Unknown / not caller's → 404; different
restaurants → 422; cancelled → 409 `reservation_cancelled`; cutoff per booking; non-occupancy errors
in input order (cutoff first for each booking); then compute all resulting bookings and check
overlaps among them and against unlisted confirmed bookings (excluding the listed bookings' old
occupancy) → 409 `table_unavailable`. All-or-nothing, including the receipt. 201
`{reservations:[…]}` in input order, unchanged items included; replay → 200 same body.

## 4. Testing strategy

1. Implementer: own automated tests in `stage-1/tests/` covering the checklist above (DST, idempotency
   concurrency, moves atomicity, export/import round-trip, error typing), run against the container.
2. Shipped suite via harness:
   `cd C:\Users\Orbit\Desktop\dark-factory-wearedevs && .venv\Scripts\python -m harness run --track tablekeeper --repo C:\Users\Orbit\Desktop\tablekeeper-final --stage 1 --out C:\Users\Orbit\Desktop\band-checks\<unique-name>`
   Final acceptance run uses `--mode isolated` (no outbound network, 2 vCPU / 2 GiB).
3. Reviewer: independent spec-driven probing (beyond shipped tests) + harness isolated run on the
   exact commit. Reviewer does not fix code.

## 5. Milestones

| M | Deliverable | Owner | Accept when |
|---|---|---|---|
| M1 | Design brief (this doc) published | coordinator | published to room |
| M2 | `stage-1/` service + Dockerfile + RUN.md + tests, committed | implementer | commit hash + harness output + own test output posted |
| M3 | Independent review of exact commit | reviewer | written verdict with evidence; findings routed back |
| M4 | Fix loop until reviewer accepts | implementer ↔ reviewer | reviewer ACCEPT on a named commit |
| M5 | Coordinator isolated harness run + acceptance | coordinator | `claimed stage: 1`, report preserved |

## 6. Architecture

```arch
{
  "kind": "layered",
  "title": "Tablekeeper Stage 1 — single-container HTTP service",
  "layers": [
    { "id": "clients", "title": "Clients", "items": [
      { "id": "harness_client", "label": "Harness / diners (HTTP JSON)" }
    ] },
    { "id": "http_layer", "title": "HTTP layer (ThreadingHTTPServer, 0.0.0.0:$PORT)", "items": [
      { "id": "router", "label": "Router + JSON parsing + error envelope" },
      { "id": "auth_mw", "label": "Bearer token auth" },
      { "id": "idem_mw", "label": "Idempotency resolver (user, path, key)" }
    ] },
    { "id": "domain", "title": "Domain logic (pure functions)", "items": [
      { "id": "time_svc", "label": "Local time resolution (zoneinfo, DST rules)" },
      { "id": "avail_svc", "label": "Availability / slot grid" },
      { "id": "booking_svc", "label": "Create / cancel / amend / batch moves" },
      { "id": "auth_svc", "label": "Signup / login (scrypt)" },
      { "id": "snapshot_svc", "label": "Reset / export / import" }
    ] },
    { "id": "state", "title": "State (in-memory, one global lock)", "items": [
      { "id": "store", "label": "Store: users, tokens, restaurants, reservations, idempotency receipts" }
    ] }
  ],
  "flows": [
    { "from": "clients", "to": "http_layer", "label": "HTTP/1.1 JSON" },
    { "from": "http_layer", "to": "domain", "label": "validated request" },
    { "from": "domain", "to": "state", "label": "read/write under lock (check+commit atomic)" }
  ]
}
```
