# Tablekeeper Stage 1 — run

From the repository root, build and start the service in one command:

```sh
docker build -t tablekeeper-stage1 stage-1 && docker run --rm -e PORT=8080 -p 8080:8080 tablekeeper-stage1
```

Configuration: only `PORT` (default `8080`). The image listens on `0.0.0.0:$PORT` and
uses only Python 3.12 standard library modules plus the `tzdata` package installed at
build time. No outbound network access is used at runtime.

## Smoke check

```sh
curl http://127.0.0.1:8080/health
```

## Own integration tests

The tests in `stage-1/tests/` are standard-library `unittest` tests that talk to a
running container over HTTP. With the service running on `http://127.0.0.1:8080`:

```sh
python stage-1/tests/test_api.py
```

Or point them at another base URL:

```sh
BASE_URL=http://127.0.0.1:9000 python stage-1/tests/test_api.py
```

Run them with any Python 3.11+ interpreter (no third-party packages required).
