# CLAUDE.md

Backend is nine Lambda container images from one tree (Python 3.13); frontend is React 19 on S3/CloudFront. AWS accounts, both `us-west-2`: staging `748861776298`, production `734702670403`, artifacts (CodeArtifact, base images) `432410731887`.

## Standards

| | Backend (`backend/`) | Frontend (`frontend/`) | Extension (`chrome-extension/`) |
|---|---|---|---|
| Targeted tests | `pytest -n auto path/to/test_file.py -k name` | `npx vitest run src/path` | `npx vitest run src/path` |
| Lint / format | `ruff check .`, `ruff format .`, `bandit -r app` | `npm run lint`, `npm run format:check` | `npm run lint`, `npm run format:check` |
| Typecheck | `pyright` | `npm run type-check` | `npm run type-check` |
| Docstrings | Google style | TSDoc | TSDoc |

- Python is checked at pyright `standard`, the intended level; don't raise it, write precisely typed code per the global typing standard. TS target is `strict` + `noUncheckedIndexedAccess`. Actual: `backend/pyrightconfig.json` is `standard` with its default reports plus `reportUnnecessaryTypeIgnoreComment`, and `tests/` excluded; frontend inherits `strict` + `noUncheckedIndexedAccess` from `@webbpulse/tsconfig`; the extension sets both itself. Bring touched code to the target.
- Terraform: every variable has `type` and `description`, every output a `description`; `terraform fmt -check -recursive terraform/`.
- pytest always runs with `-n auto`; moto's in-memory DynamoDB means no services are needed. Rate limiting is off in tests; set `ENABLE_RATE_LIMITING=true` to exercise it. `backend/tests/domains/<name>/` mirrors each domain, `tests/common/` covers `app/common`, `tests/entrypoints/` the deployed functions.

## Local setup

Backend: `docker-compose up -d` (DynamoDB Local :8001, S3Mock :9000 with both local buckets), `uv run python scripts/create_dynamo_tables.py` (`webbpulse-tables create-local` bound to the `.env` prefix and endpoint), `uvicorn app.main:app --reload --port 8000`.

Never fetch a CodeArtifact token on the command line, never `export` one, and never hold one in a shell variable. uv authenticates to CodeArtifact through the `keyrings.codeartifact` keyring backend, so no token ever appears on a command line. Once per machine: `uv tool install keyring --with keyrings.codeartifact`, and in `~/.config/python_keyring/keyringrc.cfg` set `default-keyring=keyrings.codeartifact.CodeArtifactBackend` under `[backend]` and `profile_name=WebbPulse-Artifacts/AgentToolkit` under `[codeartifact]`. The index URL in `pyproject.toml` already carries the `aws` username, so every uv command only needs `UV_KEYRING_PROVIDER=subprocess`.

Images need an ECR login to the artifacts account. `scripts/build_image.sh` fetches its own CodeArtifact token (keyring backend first, then the `WebbPulse-Artifacts/AgentToolkit` profile) and hands it to BuildKit as a secret:

```bash
aws ecr get-login-password --region us-west-2 | docker login --username AWS --password-stdin \
  432410731887.dkr.ecr.us-west-2.amazonaws.com
scripts/build_image.sh media
scripts/run_image.sh media   # :8080 against DynamoDB Local
```

Frontend `npm ci` 401s without a login for the private `@webbpulse/*` packages. From the **repository root** (inside `frontend/` the CLI overwrites the tracked `frontend/.npmrc`), log npm in; the login writes only the `@webbpulse` scope to `~/.npmrc` and prints nothing:

```bash
aws codeartifact login --tool npm --domain webbpulse --domain-owner 432410731887 \
  --repository npm --namespace webbpulse --region us-west-2 \
  --profile WebbPulse-Artifacts/AgentToolkit >/dev/null 2>&1
```

A read-only SSO profile cannot mint it: managed `ReadOnlyAccess` omits `sts:GetServiceBearerToken`. `npm run dev` serves :4000 and proxies `/api` to :8000; `dev:staging` / `dev:production` target the deployed APIs.

## Backend architecture

- `app/common/` is everything no single domain owns; `app/domains/<name>/` is one deployed image each (`identity`, `users`, `catalog`, `vehicles`, `build_lists`, `build_logs`, `moderation`, `media`, `admin`). A domain imports `app/common` and itself, never another domain. `tests/entrypoints/`, `tests/common/test_domain_boundaries.py` and `test_reachability.py` enforce this.
- Two composition roots over one set of routers: `app/common/composition/` (all domains in one process; `domains.py` names each domain's routers, prefixes, tags and repositories) and `app/domains/<name>/entrypoint.py` (one per Lambda). `main.py` is the local/test import path, not a deployment path. `domains.py` loads routers through a callable so importing a descriptor imports no endpoint module.
- Four stream consumers live under their domain's `consumers/` and reuse its image. `app/entrypoints/` are compat shims because `terraform/lambda_stream_consumers.tf` pins `python -m app.entrypoints.<name>`.
- `RepositoryBundle` carries only the repositories its domain declares and raises `RepositoryNotInBundle` otherwise, so a `media` process never builds a `users` repository.
- `db/dynamo/registry.py` imports repository modules by name; `[tool.webbpulse.reachability]` in `backend/pyproject.toml` declares them.
- Auth: all of `/api/auth` is the `webbpulse.identity` package's router on the `identity` function (RS256 in KMS, no `SECRET_KEY`), which is why `identity` has no endpoint modules. Other domains verify HS256 in `common/api/dependencies/auth.py`.
- Secrets: each function reads the `<prefix>/app` JSON secret lazily when `APP_SECRETS_ARN` is set; a same-named env var wins, so local dev and tests never call AWS. `Settings.require_secrets(...)` is the point-of-use check.
- `GET /health` is liveness, no I/O, what the Lambda adapter polls. `GET /ready` is 503 until a `DescribeTable` on the users table succeeds.

## Conventions

- Tables: declare every table and GSI in `backend/app/common/db/dynamo/tables.py`, then `uv run webbpulse-tables export-json --specs app.common.db.dynamo.tables:TABLES --out ../terraform/dynamodb_tables.json --no-stream-view-type` from `backend/` to regenerate `terraform/dynamodb_tables.json`; a test fails on drift. No migrations: schema changes are additive attributes on the Pydantic item models.
- New CRUD: extend `BaseDynamoEndpointRouter` + `BaseDynamoCRUDService`, then register the router in its domain's loader in `composition/domains.py`.
- New or changed routes: regenerate `backend/tests/fixtures/route_contract.json` and bump that domain's count in `tests/entrypoints/test_route_split.py`.
- CORS is built only in `Settings.allowed_origins_list` and applied by `add_shared_middleware`. Extension origins come from explicit `CHROME_EXTENSION_IDS`; no `chrome-extension://.*` regex, no `null` origin.
- Never hardcode a host in emails or sitemaps: use `settings.frontend_base_url` / `settings.api_base_url` (from `APP_ENVIRONMENT`, overridable via `FRONTEND_URL` / `API_URL`). Hardcoding is how staging once mailed production verification links.
- Frontend API calls go through `src/api/client.ts`, which adapts `@webbpulse/api-client` to `{ data }` and rejects non-2xx with `ApiError`. `VITE_BACKEND` is honored only when `DEV` is true.

## CI, deploys, Terraform

- `ci.yml` has no trigger `paths:`; a `changes` job (`dorny/paths-filter`) gates every job, and `all-checks-passed` (the required check, `actions/all-needs-passed`) treats a skip as a pass only when the job's area did not change (`required-when-changed`). `e2e (local)` blocks. Shared workflows pin `@v3` with no `tooling-ref`. Every filter also matches `ci.yml`, so editing CI reruns the whole matrix.
- Terraform creates each function from `var.bootstrap_image_tag` with `image_uri` on `ignore_changes`; after that `deploy-backend.yml` owns the code. The tag gates `local.domain_functions_enabled` and must still resolve in every domain's ECR repo before an apply that creates functions.
- `chrome-extension-deploy.yml` is `main`-only (no staging Web Store listing). It releases only on `workflow_dispatch` or when `CHROME_EXTENSION_AUTO_RELEASE=true` (unset). It never pushes to `main`: the version is one patch above the higher of the newest `chrome-extension-v*` tag and the committed `manifest.json` version, stamped into the built manifest only; the committed manifest is not rewritten.
- `CI_AWS_ROLE_ARN` is the only AWS role a PR can reach; it holds CodeArtifact reads and `sts:GetServiceBearerToken` only.
- Workspaces `CarModPicker` and `CarModPicker-staging`; no backend block, the control plane's runner writes one. `terraform init` needs `terraform login terraform.webbpulse.com` for the module registry.
- Playwright baselines are generated on CI only: label the PR `update-snapshots`, take the `playwright-baselines-<sha>` artifact into `frontend/e2e/*-snapshots/`. Specs import `test` from `e2e/fixtures.ts`, which blocks non-local requests; an authenticated mock must answer `POST /api/auth/refresh` and `GET /api/users/me`.
- Extension: `manifest.json`, `background.ts` and `popup.html/css` changes need a manual reload in `chrome://extensions/`.
