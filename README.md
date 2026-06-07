## FastAPI service

Run the development server:

```bash
make web
```

The FastAPI CLI reads the entrypoint from `pyproject.toml`:

```toml
[tool.fastapi]
entrypoint = "app.main:app"
```

### Configuration

`DATABASE_URL` defaults to:

```text
postgresql+psycopg://postgres:postgres@localhost:5432/diplome
```

`UPLOAD_DIR` defaults to:

```text
uploads
```

`VLM_DESCRIPTION_PROMPT_PATH` defaults to:

```text
prompts/vlm_description.md
```

The VLM description prompt is loaded from this UTF-8 Markdown file when
application settings are initialized. Relative paths resolve from the process
working directory, and the file must exist and contain non-blank text.

Create database tables for the initial SQLAlchemy scaffold:

```bash
make db-init
```

### Docker

Start the development stack with FastAPI and PostgreSQL:

```bash
docker compose up --build
```

Initialize database tables in the Compose database:

```bash
docker compose run --rm web uv run --no-sync python -m app.db.init_db
```

Build the production image:

```bash
docker build -t diplome:prod .
```

### Endpoints

`GET /api/v1/ping` returns liveness status.

`GET /api/v1/ready` checks PostgreSQL connectivity.

`POST /api/v1/upload` accepts multipart image uploads in a `file` field, stores image bytes on disk, and stores metadata in PostgreSQL.

### Smoke testing

If HTTPie returns `502 Bad Gateway` for a localhost endpoint while `curl` works,
your system proxy settings are probably intercepting Python Requests traffic.
Bypass proxies for loopback addresses when smoke testing:

```bash
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
  http --ignore-stdin --print=BbHh GET http://127.0.0.1:8000/api/v1/ping
```

The scripts under `scripts/` set this bypass automatically.
