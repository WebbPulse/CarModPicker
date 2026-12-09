# CLAUDE.md

CarModPicker manages car modifications: cars, build lists with parts, a global parts catalog, and forum-style build logs. A Chrome extension scrapes parts from retailer pages.

FastAPI (Python 3.13) backend as nine Lambda container images behind an HTTP API on DynamoDB; React 19 + TypeScript frontend on S3/CloudFront; Terraform in `terraform/`. AWS accounts, both `us-west-2`: staging `748861776298`, production `734702670403`, artifacts (CodeArtifact, base images) `432410731887`.

## Standards

| | Backend (`backend/`) | Frontend (`frontend/`) | Extension (`chrome-extension/`) |
|---|---|---|---|
| Targeted tests | `pytest -n auto path/to/test_file.py -k name` | `npx vitest run src/path` | `npx vitest run src/path` |
| Lint / format | `ruff check .`, `ruff format .`, `bandit -r app` | `npm run lint`, `npm run format:check` | none configured |
| Typecheck | `pyright` | `npm run type-check` | `npm run type-check` |
| Docstrings | Google style | TSDoc | TSDoc |

- Typing target is pyright `strict` and TS `strict` + `noUncheckedIndexedAccess`. Actual: `backend/pyrightconfig.json` is `standard` with most reports at `warning` and `tests/` excluded; frontend inherits `strict` + `noUncheckedIndexedAccess` from `@webbpulse/tsconfig`; the extension sets both itself. Bring touched code to the target.
- Terraform: every variable has `type` and `description`, every output a `description`; `terraform fmt -check -recursive terraform/`.
- pytest always runs with `-n auto`; moto's in-memory DynamoDB means no services are needed. Rate limiting is off in tests; set `ENABLE_RATE_LIMITING=true` to exercise it. `backend/tests/domains/<name>/` mirrors each domain, `tests/common/` covers `app/common`, `tests/entrypoints/` the deployed functions.

## Local setup

Backend: `docker-compose up -d` (DynamoDB Local :8001, MinIO :9000), `python scripts/create_dynamo_tables.py`, `uvicorn app.main:app --reload --port 8000`.

Images need a CodeArtifact token and an ECR login to the artifacts account:

```bash
export CODEARTIFACT_AUTH_TOKEN="$(aws codeartifact get-authorization-token --domain webbpulse \
  --domain-owner 432410731887 --region us-west-2 --query authorizationToken --output text)"
aws ecr get-login-password --region us-west-2 | docker login --username AWS --password-stdin \
  432410731887.dkr.ecr.us-west-2.amazonaws.com
scripts/build_image.sh media && scripts/run_image.sh media   # :8080 against DynamoDB Local
```

Frontend `npm ci` 401s without a token for the private `@webbpulse/*` packages. From the **repository root** (inside `frontend/` the CLI overwrites the tracked `frontend/.npmrc`):

```bash
AWS_PROFILE=WebbPulse-Artifacts/AdministratorAccess AWS_REGION=us-west-2 \
  aws codeartifact login --tool npm --domain webbpulse \
  --domain-owner 432410731887 --repository npm --namespace @webbpulse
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

- Tables: declare every table and GSI in `backend/app/common/db/dynamo/tables.py`, then `python scripts/export_dynamo_tables.py` to regenerate `terraform/dynamodb_tables.json`; a test fails on drift. No migrations: schema changes are additive attributes on the Pydantic item models.
- New CRUD: extend `BaseDynamoEndpointRouter` + `BaseDynamoCRUDService`, then register the router in its domain's loader in `composition/domains.py`.
- New or changed routes: regenerate `backend/tests/fixtures/route_contract.json` and bump that domain's count in `tests/entrypoints/test_route_split.py`.
- CORS is built only in `Settings.allowed_origins_list` and applied by `add_shared_middleware`. Extension origins come from explicit `CHROME_EXTENSION_IDS`; no `chrome-extension://.*` regex, no `null` origin.
- Never hardcode a host in emails or sitemaps: use `settings.frontend_base_url` / `settings.api_base_url` (from `APP_ENVIRONMENT`, overridable via `FRONTEND_URL` / `API_URL`). Hardcoding is how staging once mailed production verification links.
- Frontend API calls go through `src/api/client.ts`, which adapts `@webbpulse/api-client` to `{ data }` and rejects non-2xx with `ApiError`. `VITE_BACKEND` is honored only when `DEV` is true.

## CI and deploys

- `ci.yml` has no trigger `paths:`; a `changes` job (`dorny/paths-filter`) gates every job, and `all-checks-passed` (the required check) treats skipped as pass. Every filter also matches `ci.yml`, so editing CI reruns the whole matrix.
- `deploy-backend.yml` (org `lambda-domains-deploy.yml@v3`) is the only path that changes Lambda code. Terraform creates each function from `var.bootstrap_image_tag` with `image_uri` on `ignore_changes`; that tag gates `local.domain_functions_enabled` and must still resolve in every domain's ECR repo before an apply that creates functions.
- `frontend-deploy.yml` and `deploy-backend.yml` are independent; `e2e.yml` runs after either completes on `main`/`staging`.
- `chrome-extension-deploy.yml` is `main`-only (no staging Web Store listing). It releases only on `workflow_dispatch` or when `CHROME_EXTENSION_AUTO_RELEASE=true` (unset). It pushes its version bump straight to `main`, which the ruleset blocks; it has never published.
- `CI_AWS_ROLE_ARN` is the only AWS role a PR can reach; it holds CodeArtifact reads and `sts:GetServiceBearerToken` only. Reusable-workflow callers start with `resolve-env` because a `uses:` job cannot carry `environment:`.
- Terraform: one root module, workspaces `CarModPicker` (`main`) and `CarModPicker-staging` (`staging`) on `terraform.webbpulse.com`; no backend block. `terraform init` needs `terraform login terraform.webbpulse.com`. `terraform/README.md` maps workspace outputs to GitHub Environment variables.
- Playwright baselines are generated on CI only: label the PR `update-snapshots`, take the `playwright-baselines-<sha>` artifact into `frontend/e2e/*-snapshots/`. Specs import `test` from `e2e/fixtures.ts`, which blocks non-local requests; an authenticated mock must answer `POST /api/auth/refresh` and `GET /api/users/me`.
- Extension: `manifest.json`, `background.ts` and `popup.html/css` changes need a manual reload in `chrome://extensions/`.
