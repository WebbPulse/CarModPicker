# Price-history perf gate

A load test that checks whether computing price history at query time is fast enough. If it misses its budget, the planned fix is a materialized `part_price_summary`, which the script's output calls R036. Run it by hand; CI does not.

## What it tests

Two read endpoints:

| Endpoint | Method | p95 budget | Notes |
| --- | --- | --- | --- |
| `/api/parts/{id}/price-history?window=90d` | GET | < 200 ms | Single-part aggregate; sparkline render path |
| `/api/parts/price-history` | POST | < 500 ms | Batch (1–100 IDs); page-load summary. Requires an API key or an admin token: set `PERF_API_KEY` or `PERF_BEARER_TOKEN` |

Plus: error rate must equal **0** across both endpoints.

## How to run

Requires a live uvicorn server on `localhost:8000` and sample data loaded.

`POST /api/parts/price-history` takes `require_api_key_or_admin`, so the gate
needs a credential for that half of the run. Without one the POST samples all
come back 401 and the run fails on error rate rather than latency.

The API key is the easier of the two: it needs no admin account and no login
round trip. Use the environment's `EXTENSION_API_KEY` (the `<prefix>/app`
secret's key of that name; locally, whatever you set in `backend/.env`):

```bash
export PERF_API_KEY='<the environment EXTENSION_API_KEY>'
```

Failing that, sign in as an **admin** user and put that session's access token in
`PERF_BEARER_TOKEN`. An ordinary user's token is 403 on this route.

Start the backend in another terminal:

```bash
cd backend && uv run uvicorn app.main:app --port 8000
```

Load parts with price observations through the API or the repositories in
`app/common/db/dynamo/`; there is no sample-data script. Then run the gate from
the repository root:

```bash
bash backend/scripts/perf/run_price_history_loadtest.sh
```

The script:

1. Pings `/health` to confirm the server is up.
2. Queries the DB for the top 500 parts by observation count and writes them to `backend/.perf-runs/part-id-pool.json`.
3. Spawns locust headless: `--users 50 --spawn-rate 10 --run-time 60s` against the two endpoints (4:1 GET:POST weight).
4. Parses the resulting `*_stats.csv` and asserts the p95 budget + zero failures.
5. Writes `backend/.perf-runs/price-history-{PASSED,FAILED}-<iso8601>.json` with the percentile dump.

Tunable via env vars: `PERF_HOST`, `PERF_USERS`, `PERF_SPAWN_RATE`, `PERF_RUN_TIME`, `PERF_WINDOW`, `PERF_BATCH_SIZE`, `PERF_API_KEY`, `PERF_BEARER_TOKEN`.

## What to do on FAIL

The runner exits **1** on a budget miss and writes `price-history-FAILED-<iso>.json` containing:

- the percentile dump for both endpoints
- the failing assertion(s)
- the remediation note, which names R036, the materialized `part_price_summary`

File a ticket for the materialized summary and attach the numbers from the FAILED file.

## Where evidence lives

`backend/.perf-runs/` is the single canonical location for perf-gate output. The directory is gitignored: files are transient and regenerated each run.

```bash
ls -lt backend/.perf-runs/                                    # most recent first
cat backend/.perf-runs/price-history-PASSED-<latest>.json | jq  # percentile breakdown
```

## Files in this directory

| File | Purpose |
| --- | --- |
| `locustfile_price_history.py` | Locust scenario (weighted GET/POST users) |
| `run_price_history_loadtest.sh` | Orchestrator (preflight → locust → parse → assert) |
| `_parse_locust_csv.py` | CSV parser + p95 assertion + evidence-file writer |
| `README.md` | This file |

## Gate-on-the-gate

`backend/tests/common/test_perf_gate_script.py` exercises the assertion logic against synthetic CSVs (`backend/tests/fixtures/perf/locust_stats_{passing,failing}.csv`) using `--csv-fixture`. It runs only when `PERF_GATE_TEST=true` is set.

```bash
cd backend && PERF_GATE_TEST=true TESTING=true uv run pytest tests/common/test_perf_gate_script.py
```

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | PASS, all p95 budgets met, zero failures |
| 1 | FAIL, assertion missed (FAILED.json written), or a preflight check failed |
| 2 | locust process exited non-zero, or an unknown argument |
| 3 | CSV malformed |
| 4 | CSV file missing |
| 5 | CSV had zero requests |
| 6 | CSV missing per-endpoint stats row |
