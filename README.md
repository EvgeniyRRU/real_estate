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

Create database tables for the initial SQLAlchemy scaffold:

```bash
make db-init
```

### Endpoints

`GET /api/v1/ping` returns liveness status.

`GET /api/v1/ready` checks PostgreSQL connectivity.

`POST /api/v1/upload` accepts multipart image uploads in a `file` field, stores image bytes on disk, and stores metadata in PostgreSQL.
