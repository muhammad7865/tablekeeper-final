# Tablekeeper Stage 4 — run

From the repository root, build and start the API and browser UI in one command:

```sh
docker build -t tablekeeper-stage4 stage-4 && docker run --rm -e PORT=8080 -p 8080:8080 tablekeeper-stage4
```

Then open <http://127.0.0.1:8080/>.

Configuration: only `PORT` (default `8080`). The image listens on `0.0.0.0:$PORT`
and uses only Python 3.12 standard library modules plus the `tzdata` package
installed at build time. Every UI asset is inside the image; the service makes no
outbound network calls at run time.

## Routes

| Route | Screen |
|---|---|
| `/` | Search and availability grid |
| `/signup` | Signup |
| `/login` | Login |
| `/lookup` | Look up a reservation by reference |

Assets are served from `/static/app.css` and `/static/app.js`.

## Smoke checks

```sh
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8080/restaurants
curl -I http://127.0.0.1:8080/
```

## Own integration tests

The tests in `stage-4/tests/` are standard-library `unittest` tests that talk to a
running container over HTTP. With the service running on `http://127.0.0.1:8080`:

```sh
python stage-4/tests/test_api.py
```

Or point them at another base URL:

```sh
BASE_URL=http://127.0.0.1:9000 python stage-4/tests/test_api.py
```

Run them with any Python 3.11+ interpreter (no third-party packages required).

## Stage 3 additions

Dated booking policies (`POST/GET /restaurants/{id}/policies`), accepted terms and
revisions on every reservation, `expected_revision` on PATCH, availability
`explain=true`, per-reservation `/history` and `/decision`, recurring `POST /series`
and `GET /series/{id}`, and policy-aware `POST /reservation-moves`. Exports from
stage-1, stage-2 and stage-3 services are accepted by `POST /_test/import`.
Extra tests: `stage-4/tests/test_stage4.py` (same `BASE_URL` convention).

## Stage 4 additions

Closure replanning: `POST /restaurants/{id}/replans` previews a seating plan for a
table closure, `POST /restaurants/{id}/replans/{plan_id}/apply` applies it (manager
only, idempotent, atomic). Applied closures block availability, creates, amendments,
moves and series operations. `POST /series/{series_id}/amend` re-times the eligible
occurrences of a recurring series. Stage-1, stage-2, stage-3 and stage-4 exports are
accepted by `POST /_test/import`. Extra tests: `stage-4/tests/test_stage4.py`.

## Demo data

The service starts with demo data so the UI is usable straight away: three
restaurants (Zum Anker, Chez Marie, Little Italy) with combinable tables and two
upcoming bookings. It is loaded from `demo/fixture.json` through the same code path
as `POST /_test/reset`, so any reset or import replaces it completely.

| Account | Email | Password |
|---|---|---|
| Diner | `demo@tablekeeper.test` | `demo-password` |
| Manager of Zum Anker (policies, replans) | `manager@tablekeeper.test` | `manager-password` |

Start without demo data: `docker run --rm -e PORT=8080 -e TABLEKEEPER_DEMO=0 -p 8080:8080 tablekeeper-stage4`.
