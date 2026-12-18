# Tablekeeper Stage 2 — run

From the repository root, build and start the API and browser UI in one command:

```sh
docker build -t tablekeeper-stage2 stage-2 && docker run --rm -e PORT=8080 -p 8080:8080 tablekeeper-stage2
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

The tests in `stage-2/tests/` are standard-library `unittest` tests that talk to a
running container over HTTP. With the service running on `http://127.0.0.1:8080`:

```sh
python stage-2/tests/test_api.py
```

Or point them at another base URL:

```sh
BASE_URL=http://127.0.0.1:9000 python stage-2/tests/test_api.py
```

Run them with any Python 3.11+ interpreter (no third-party packages required).
