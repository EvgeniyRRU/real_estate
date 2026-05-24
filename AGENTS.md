# Agent Instructions

## Project Overview

This repository contains a Python 3.13 FastAPI service named `diplome`.
The app exposes versioned API routes under `/api/v1`, stores upload metadata with SQLAlchemy, and writes uploaded image bytes to a configured upload directory.

## Layout

- `app/main.py` creates the FastAPI application and includes the API router.
- `app/api/router.py` wires top-level API routes.
- `app/api/v1/` contains versioned route modules.
- `app/core/config.py` contains Pydantic settings.
- `app/db/` contains SQLAlchemy session and database initialization code.
- `app/models/` contains SQLAlchemy models.
- `app/schemas/` contains Pydantic response/request schemas.
- `app/services/` contains business logic used by route handlers.
- `tests/` contains pytest tests using `fastapi.testclient.TestClient`.

## Commands

- Run the development server: `make web`
- Initialize database tables: `make db-init`
- Run tests: `make test`
- Direct test command: `uv run pytest -v`

The FastAPI CLI entrypoint is configured in `pyproject.toml`:

```toml
[tool.fastapi]
entrypoint = "app.main:app"
```

## Coding Conventions

- Follow the existing module boundaries: routers should stay thin, services should hold business logic, schemas should define serialized API shapes, and models should define persistence.
- Prefer typed function signatures and explicit return types for route handlers and service methods.
- For FastAPI dependencies and request parameters, use `typing.Annotated` aliases with `Depends`, `File`, `Query`, `Path`, etc.
- Do not use `...` as a required marker in FastAPI parameters or Pydantic models.
- Prefer route return types or `response_model` so API responses are validated and filtered.
- Keep API routes versioned under `app/api/v1`.
- Use `Settings` from `app/core/config.py` for environment-driven values instead of hard-coded paths or URLs.
- Keep file and directory names lowercase with underscores where needed.

## Testing

- Add or update focused pytest coverage for behavior changes.
- Use FastAPI dependency overrides in tests when replacing database sessions, settings, or services.
- Clear `app.dependency_overrides` in a `finally` block after each override.
- Use `tmp_path` for filesystem writes in tests; do not write test artifacts into the project root.
- Avoid requiring a live PostgreSQL instance for unit-level route and service tests unless the task explicitly targets integration behavior.

## Environment Defaults

- `DATABASE_URL` defaults to `postgresql+psycopg://postgres:postgres@localhost:5432/diplome`.
- `UPLOAD_DIR` defaults to `uploads`.

## Working Notes

- Do not commit generated caches such as `__pycache__`.
- Preserve unrelated local changes in the worktree.
- Keep edits scoped to the requested behavior and the surrounding code needed to support it.
