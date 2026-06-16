# Agent Instructions

## Project Overview

This repository contains `diplome`, a Python FastAPI service for real-estate
image upload, VLM description, normalized attribute extraction, and final
advertisement generation.

The app exposes versioned API routes under `/api/v1`. Public routes are limited
to health checks and OAuth2 token login; business routes are protected by a
revocable bearer token. PostgreSQL stores users, auth sessions, uploads, real
estate records, and durable background job state. Uploaded image bytes are
written to the configured upload directory. Redis and ARQ transport background
work to `app.worker`.

## Layout

- `app/main.py` creates the FastAPI app, configures logging, adds request
  logging middleware, and includes the API router.
- `app/api/router.py` mounts `/api`; `app/api/v1/router.py` mounts `/api/v1`,
  public auth/health routes, and protected business routers.
- `app/api/v1/` contains thin route modules and FastAPI dependency aliases.
- `app/core/config.py` contains Pydantic settings and loads prompt files at
  settings initialization time.
- `app/core/logging.py` and `app/middleware/logging.py` contain structlog setup
  and request correlation.
- `app/db/` contains the async SQLAlchemy session factory and metadata-based
  initialization helper.
- `app/models/` contains SQLAlchemy models.
- `app/repositories/` contains persistence boundaries for SQLAlchemy access.
- `app/schemas/` contains Pydantic request/response and provider payload
  schemas.
- `app/services/` contains business logic, OpenRouter clients, dispatchers, and
  durable job orchestration.
- `app/cli/users.py` contains the user management CLI.
- `app/worker.py` is the ARQ worker entrypoint and reconciliation loop for
  image processing, normalization, and advertisement generation jobs.
- `alembic/` contains database migrations. Keep model and migration changes in
  sync.
- `prompts/` contains UTF-8 Markdown prompt templates loaded through settings.
- `docs/httpie/` contains smoke-test scripts.
- `tests/` contains pytest coverage using `httpx.AsyncClient`, async service
  tests, and PostgreSQL Testcontainers-backed repository/migration tests.

## Commands

- Run the development server: `make web`
- Run the ARQ worker: `make worker`
- Create an Alembic revision: `make db-revision MESSAGE="description"`
- Upgrade the database: `make db-upgrade`
- Downgrade one migration: `make db-downgrade`
- Initialize database tables through migrations: `make db-init`
- Run tests: `make test`
- Direct test command: `uv run pytest -v`
- Run Ruff checks when touching Python code: `uv run ruff check .`
- Run Ruff formatting when needed: `uv run ruff format .`
- Start the development stack: `docker compose up --build`
- Validate Compose syntax when editing Compose files:
  `docker compose config --quiet`

The FastAPI CLI entrypoint is configured in `pyproject.toml`:

```toml
[tool.fastapi]
entrypoint = "app.main:app"
```

## Architecture Conventions

- Keep route handlers thin. They should handle HTTP concerns, dependency
  wiring, status codes, and schema conversion; business rules belong in
  services.
- Keep database access inside repositories. Prefer adding repository methods
  over issuing ad hoc SQLAlchemy queries from routes or services that already
  have a repository boundary.
- Keep durable background state in PostgreSQL. Redis/ARQ is only the transport;
  dispatch failures must leave queued work recoverable by the worker
  reconciler.
- Preserve the pipeline boundaries:
  upload -> image processing -> normalization -> advertisement generation.
- Use explicit job states from the model enums and keep state transitions
  coordinated through the relevant service/repository methods.
- For new persistent fields or tables, update the SQLAlchemy model, Alembic
  migration, schemas when exposed by the API, and focused tests together.
- Do not log request bodies, headers, filenames, file paths, prompts, provider
  payloads, tokens, password data, or secrets.

## FastAPI Conventions

- Prefer typed function signatures and explicit return types for route handlers
  and service methods.
- For FastAPI dependencies and request parameters, use `typing.Annotated`
  aliases with `Depends`, `File`, `Query`, `Path`, etc.
- Do not use `...` as a required marker in FastAPI parameters or Pydantic
  models.
- Prefer route return types or `response_model` so API responses are validated,
  serialized, and filtered.
- Keep API routes versioned under `app/api/v1`.
- Public routes should be added deliberately. By default, new business routes
  belong under the protected router in `app/api/v1/router.py`.
- Use dependency overrides in tests rather than monkeypatching route internals
  when replacing services, repositories, settings, or database sessions.

## Configuration

- Use `Settings` from `app/core/config.py` for environment-driven values instead
  of hard-coded paths, URLs, provider names, or retry values.
- `Settings` reads `.env`, supports environment variable aliases, and caches
  through `get_settings()`.
- Prompt paths must point to existing non-blank UTF-8 Markdown files.
- Default local settings include:
  - `DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/diplome`
  - `UPLOAD_DIR=uploads`
  - `REDIS_URL=redis://localhost:6379/0`
  - `OPENROUTER_BASE_URL=https://openrouter.ai/api/v1`
  - `OPENROUTER_VLM_MODEL=openai/gpt-4.1-mini`
  - `OPENROUTER_LLM_MODEL=openai/gpt-4.1-mini`
  - `VLM_DESCRIPTION_PROMPT_PATH=prompts/vlm_description.md`
  - `LLM_NORMALIZATION_PROMPT_PATH=prompts/llm_normalization.md`
  - `LLM_ADVERTISEMENT_PROMPT_PATH=prompts/llm_advertisement.md`
  - `LOG_LEVEL=INFO`
  - `LOG_FORMAT=console`
  - `SERVICE_NAME=diplome`
  - `ENVIRONMENT=development`
- Provider-backed image processing, normalization, and advertisement generation
  require `OPENROUTER_API_KEY`.
- Docker Compose overrides service URLs for container networking and defaults
  to JSON logs.

## Authentication and CLI

- User records store normalized lowercase usernames and password hashes.
- Auth sessions store token digests, expiry, and revocation timestamps; raw
  bearer tokens are returned once and must not be logged or persisted.
- `POST /api/v1/auth/token` uses OAuth2 form fields `username` and `password`.
- `GET /api/v1/auth/me` and `POST /api/v1/auth/logout` require a bearer token,
  as do all business endpoints.
- Manage users with:
  `uv run python -m app.cli.users <command> [username]`
- Available user commands are `list`, `create`, `set-password`, `disable`,
  `enable`, `unlock`, and `revoke-sessions`.

## HTTPie Smoke Scripts

- Smoke scripts live under `docs/httpie/api/v1/` and default
  `BASE_URL` to `http://127.0.0.1:8000`. Override `BASE_URL` for Compose,
  staging, or production targets.
- Public scripts are health checks and login. Every other script requires
  `AUTH_TOKEN` exported from `POST /api/v1/auth/token`.
- Run `docs/httpie/api/v1/auth/login.sh <username>`, copy the returned
  `access_token`, then `export AUTH_TOKEN="<token>"` before protected scripts.
- Pass resource IDs and file paths explicitly when running from the project
  root. Some upload scripts have default filenames that only work when the
  current directory contains those fixture files.
- Keep smoke scripts aligned with route changes. If an endpoint path, method,
  request shape, auth requirement, or response workflow changes, update the
  matching script in the same change.

Endpoint script map:

| Endpoint | Script | Notes |
| --- | --- | --- |
| `GET /api/v1/ping` | `docs/httpie/api/v1/healthcheck/ping.sh` | Public liveness check. |
| `GET /api/v1/ready` | `docs/httpie/api/v1/healthcheck/ready.sh` | Public readiness check; verifies PostgreSQL connectivity. |
| `POST /api/v1/auth/token` | `docs/httpie/api/v1/auth/login.sh <username>` | Public OAuth2 form login; prompts for password without echoing it. |
| `GET /api/v1/auth/me` | `docs/httpie/api/v1/auth/me.sh` | Requires `AUTH_TOKEN`; verifies the current bearer token. |
| `POST /api/v1/auth/logout` | `docs/httpie/api/v1/auth/logout.sh` | Requires `AUTH_TOKEN`; revokes the presented token. |
| `POST /api/v1/upload` | `docs/httpie/api/v1/upload/upload_image.sh <image_path>` | Requires `AUTH_TOKEN`; standalone multipart image upload. |
| `POST /api/v1/upload` | `docs/httpie/api/v1/upload/upload_empty_image.sh <image_path>` | Requires `AUTH_TOKEN`; negative smoke check for empty image bytes. |
| `POST /api/v1/upload` | `docs/httpie/api/v1/upload/upload_text_file.sh <text_path>` | Requires `AUTH_TOKEN`; negative smoke check for unsupported media type. |
| `POST /api/v1/uploads/{upload_id}/processing-jobs` | `docs/httpie/api/v1/image_processing/create_processing_job.sh <upload_id>` | Requires `AUTH_TOKEN`; queues durable image processing for an upload. |
| `GET /api/v1/uploads/{upload_id}/processing-jobs` | `docs/httpie/api/v1/image_processing/list_processing_jobs.sh <upload_id>` | Requires `AUTH_TOKEN`; lists processing jobs for one upload. |
| `GET /api/v1/processing-jobs/{job_id}` | `docs/httpie/api/v1/image_processing/read_processing_job.sh <job_id>` | Requires `AUTH_TOKEN`; reads image processing job state and result fields. |
| `POST /api/v1/real-estates` | `docs/httpie/api/v1/real_estates/create_real_estate.sh [name]` | Requires `AUTH_TOKEN`; creates a real-estate container. |
| `GET /api/v1/real-estates` | `docs/httpie/api/v1/real_estates/list_real_estates.sh` | Requires `AUTH_TOKEN`; lists real-estate summaries. |
| `GET /api/v1/real-estates/{real_estate_id}` | `docs/httpie/api/v1/real_estates/read_real_estate.sh <real_estate_id>` | Requires `AUTH_TOKEN`; reads detail, photos, and latest advertisement fields. |
| `POST /api/v1/real-estates/{real_estate_id}/photos` | `docs/httpie/api/v1/real_estates/upload_photo.sh <real_estate_id> <image_path>` | Requires `AUTH_TOKEN`; uploads a photo and schedules image processing. |
| `GET /api/v1/real-estates/{real_estate_id}/processing-results` | `docs/httpie/api/v1/image_processing/read_real_estate_processing_results.sh <real_estate_id>` | Requires `AUTH_TOKEN`; reads per-photo image processing and normalization results. |
| `GET /api/v1/normalization-jobs/{job_id}` | `docs/httpie/api/v1/normalization_jobs/read_normalization_job.sh <job_id>` | Requires `AUTH_TOKEN`; reads normalization state and attributes. |
| `POST /api/v1/real-estates/{real_estate_id}/advertisement-generation-jobs` | `docs/httpie/api/v1/advertisement_generation_jobs/create_advertisement_generation_job.sh <real_estate_id>` | Requires `AUTH_TOKEN`; creates a manual advertisement-generation run for the latest ready snapshot. |
| `GET /api/v1/advertisement-generation-jobs/{job_id}` | `docs/httpie/api/v1/advertisement_generation_jobs/read_advertisement_generation_job.sh <job_id>` | Requires `AUTH_TOKEN`; reads generated advertisement state, result, or error. |

## Testing

- Add or update focused pytest coverage for behavior changes.
- Many tests are async and use `pytest.mark.asyncio` with `httpx.AsyncClient`
  and `ASGITransport`.
- `tests/conftest.py` authenticates API requests by default via a
  `get_current_session` dependency override. Tests that assert auth behavior
  should override or clear this deliberately.
- Clear `app.dependency_overrides` in a `finally` block after each local
  override.
- Use `tmp_path` for filesystem writes in tests; do not write test artifacts
  into the project root.
- Repository and Alembic tests use PostgreSQL Testcontainers and skip when
  Docker is unavailable. Avoid requiring a live local PostgreSQL instance for
  route or service tests unless the task explicitly targets integration
  behavior.
- Prefer fake clients/dispatchers/repositories for unit-level service tests so
  OpenRouter, Redis, and external network calls are not required.
- When changing migrations, run the relevant Alembic tests if Docker is
  available, or clearly report that Docker-dependent verification was skipped.

## Docker and Deployment

- `docker-compose.yml` defines the development stack: web, worker, PostgreSQL,
  Redis, and shared uploads volume.
- `compose.prod.yml` defines the production stack: immutable GHCR app image,
  one-shot `migrate` service, web, worker, PostgreSQL, Redis, Caddy, and shared
  uploads volume.
- `Dockerfile` and `Dockerfile.dev` use `uv` and currently build on Python
  3.14 images, while the project metadata requires Python `>=3.13`.
- When editing deployment files, keep README deployment commands and Compose
  environment variables consistent.

## Working Notes

- Preserve unrelated local changes in the worktree.
- Keep edits scoped to the requested behavior and the surrounding code needed
  to support it.
- Keep file and directory names lowercase with underscores where needed.
- Do not commit generated caches such as `__pycache__`, `.pytest_cache`,
  `.ruff_cache`, `.ipynb_checkpoints`, or local virtual environments.
- Keep secrets out of the repository, logs, tests, and examples. Use obvious
  placeholders for documentation.
