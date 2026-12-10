# CarModPicker

A web app for tracking car modifications. Users manage cars and build lists, attach parts to phased builds, and log progress in forum-style threads. A companion Chrome extension captures parts from retailer pages.

**Stack:** FastAPI (Python 3.13) · React 19 (TypeScript) · DynamoDB · AWS (Lambda container images + HTTP API), with Terraform for infrastructure.

**License:** [PolyForm Strict License 1.0.0](LICENSE)

---

## Structure

```
backend/          FastAPI app, nine per-domain Lambda images, DynamoDB table definitions
frontend/         React + Vite + Tailwind CSS 4
chrome-extension/ Captures part data from retailer pages
terraform/        AWS infrastructure, applied by HCP Terraform
```

---

## Quickstart

**Prerequisites:** Python 3.13, Node 22+, Docker (DynamoDB Local and S3Mock), and an AWS login to the `WebbPulse-Artifacts/AgentToolkit` profile. Both the backend and the frontend depend on private `@webbpulse` packages, so see the CodeArtifact login steps in [CLAUDE.md](CLAUDE.md) before installing.

### Shared package versions

The shared `webbpulse` and `@webbpulse/*` packages float to the newest release at build time rather than sitting on an exact pin. The version recorded here is a floor, the minimum the code needs, and the range admits every later release below the next major. An exact pin is the explicit exception, used when a specific release has to be held, and it should say why. Every build log prints the versions that actually resolved, so the image and the bundle can always be traced back to a release.

### Backend

The backend is a uv project: dependencies live in `backend/pyproject.toml` and
resolve through the committed `backend/uv.lock`. Third-party packages come from
public PyPI; `webbpulse` comes only from the CodeArtifact index.

Install uv once ([docs](https://docs.astral.sh/uv/getting-started/installation/)),
then install from the lockfile. uv authenticates to CodeArtifact through the `keyrings.codeartifact` keyring backend, so no token ever appears on a command line. Once per machine: `uv tool install keyring --with keyrings.codeartifact`, and in `~/.config/python_keyring/keyringrc.cfg` set `default-keyring=keyrings.codeartifact.CodeArtifactBackend` under `[backend]` and `profile_name=WebbPulse-Artifacts/AgentToolkit` under `[codeartifact]`. The index URL in `pyproject.toml` already carries the `aws` username, so every uv command only needs `UV_KEYRING_PROVIDER=subprocess`.

```bash
cd backend
UV_KEYRING_PROVIDER=subprocess uv sync --frozen   # create .venv from uv.lock
docker-compose up -d                       # DynamoDB Local (:8001) + S3Mock (:9000)
uv run python scripts/create_dynamo_tables.py  # needs DYNAMODB_ENDPOINT_URL in .env
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

```bash
uv run pytest -n auto     # always -n auto; moto in-memory DynamoDB, no services needed
uv run ruff format . && uv run ruff check . && uv run pyright && uv run bandit -r app
```

The keyring backend fetches a fresh token whenever uv asks. To
pick up a newer `webbpulse` release, run
`UV_KEYRING_PROVIDER=subprocess uv lock --upgrade-package webbpulse`, and commit
`uv.lock` in a pull request; CI and deploys install the lockfile as committed.

### Frontend

```bash
cd frontend
npm ci
npm run dev               # port 4000, proxies /api to the backend
npm run build
npm run lint
npm run type-check
npm run test:run
```

### Chrome extension

```bash
cd chrome-extension
npm ci
npm run build             # → dist/, then load unpacked in chrome://extensions/
npm run watch
```

---

## Releasing

Branch from `staging`, PR into `staging`, then release with a PR from `staging` into `main`. Release PRs are merged with `gh pr merge --merge` and **never squashed**. `main` deploys to the production AWS account, `staging` to the staging account; AWS changes still need a manual HCP Terraform apply.

---

## Docs

- [CLAUDE.md](CLAUDE.md) is the orientation doc: commands, architecture, the deploy flow, environment variables, conventions and gotchas.
- Runbooks and reference notes (the production promotion plan, rate limiting, parallel testing, identity adoption and migration, the TOTP seed finding, Web Store listing copy) are Standupless documents under the CAR team.
- [terraform/README.md](terraform/README.md) maps each deploy variable to its Terraform output.
