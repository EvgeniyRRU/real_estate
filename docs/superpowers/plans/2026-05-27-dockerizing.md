# Dockerizing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add development and production Docker support for the FastAPI app with PostgreSQL in Docker Compose.

**Architecture:** Use `Dockerfile.dev` for bind-mounted local development with reload and `Dockerfile` for a production runtime image. `docker-compose.yml` wires the development web container to Postgres and stores uploads/database files in named volumes.

**Tech Stack:** Python 3.13, FastAPI CLI, uv, PostgreSQL 17, Docker Compose.

---

## File Structure

- Create `.dockerignore`: excludes local-only and generated files from Docker build contexts.
- Create `Dockerfile.dev`: installs all dependencies, including dev dependencies, and runs `fastapi dev`.
- Create `Dockerfile`: installs runtime dependencies only, copies application files, runs as a non-root user, and starts `fastapi run`.
- Create `docker-compose.yml`: defines `web` and `db`, persistent volumes, healthchecks, and shared app configuration anchors.

### Task 1: Add Docker Build Context Filtering

**Files:**
- Create: `.dockerignore`

- [ ] **Step 1: Create `.dockerignore`**

```dockerignore
.git
.gitignore
.pytest_cache
.ruff_cache
.mypy_cache
.pyright
.venv
venv
__pycache__
*.py[cod]
*.pyo
*.pyd
.DS_Store
.env
.env.*
!.env.example
uploads
*.sqlite
*.db
.ipynb_checkpoints
*.ipynb
```

- [ ] **Step 2: Verify ignored files do not affect local project execution**

Run: `uv run pytest -v`

Expected: tests pass or fail only for pre-existing environment issues unrelated to `.dockerignore`.

### Task 2: Add Development Dockerfile

**Files:**
- Create: `Dockerfile.dev`

- [ ] **Step 1: Create `Dockerfile.dev`**

```dockerfile
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.5.31 /uv /uvx /bin/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --all-groups

COPY . .

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "fastapi", "dev", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 2: Validate development image syntax through Compose**

Run: `docker compose config`

Expected: Compose renders a valid configuration.

### Task 3: Add Production Dockerfile

**Files:**
- Create: `Dockerfile`

- [ ] **Step 1: Create `Dockerfile`**

```dockerfile
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.5.31 /uv /uvx /bin/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY pyproject.toml README.md ./

RUN adduser --disabled-password --gecos "" appuser \
    && mkdir -p /app/uploads \
    && chown -R appuser:appuser /app /opt/venv

USER appuser

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "fastapi", "run", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 2: Validate production image builds**

Run: `docker build -t diplome:prod .`

Expected: image builds successfully.

### Task 4: Add Docker Compose Development Stack

**Files:**
- Create: `docker-compose.yml`

- [ ] **Step 1: Create `docker-compose.yml`**

```yaml
services:
  web:
    build:
      context: .
      dockerfile: Dockerfile.dev
    command: uv run --no-sync fastapi dev --host 0.0.0.0 --port 8000
    environment: &app-environment
      DATABASE_URL: postgresql+psycopg://postgres:postgres@db:5432/diplome
      UPLOAD_DIR: /app/uploads
    ports:
      - "8000:8000"
    volumes:
      - .:/app
      - uploads:/app/uploads
    depends_on:
      db:
        condition: service_healthy

  db:
    image: postgres:17-alpine
    environment:
      POSTGRES_DB: diplome
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d diplome"]
      interval: 5s
      timeout: 5s
      retries: 5

volumes:
  postgres_data:
  uploads:
```

- [ ] **Step 2: Validate Compose configuration**

Run: `docker compose config`

Expected: `web` and `db` services render successfully with named volumes.

### Task 5: Final Verification

**Files:**
- No new files.

- [ ] **Step 1: Run local unit tests**

Run: `uv run pytest -v`

Expected: existing tests pass.

- [ ] **Step 2: Report Docker verification status**

Report whether `docker compose config`, production image build, and unit tests passed. If Docker is unavailable locally, state that clearly and include the exact command that could not run.
