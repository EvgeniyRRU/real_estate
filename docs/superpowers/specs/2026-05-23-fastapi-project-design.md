# FastAPI Project Design

## Goal

Initialize a FastAPI service that runs with `make web`, exposes Kubernetes probe endpoints, accepts image uploads, stores uploaded files on disk, and records upload metadata in PostgreSQL using SQLAlchemy.

## Architecture

The app will use a small package layout under `app/`. `app/main.py` creates the FastAPI instance and includes the top-level API router. `app/api/router.py` includes versioned routers, and `app/api/v1/router.py` includes feature routers for health and uploads. Router prefixes and tags live on the routers themselves.

Configuration will come from environment variables through a Pydantic settings object. `DATABASE_URL` configures PostgreSQL and defaults to a local PostgreSQL URL for development. `UPLOAD_DIR` configures where image bytes are stored and defaults to `uploads`.

## Endpoints

`GET /api/v1/ping` returns a liveness response without external dependency checks.

`GET /api/v1/ready` verifies database connectivity with a simple SQL statement. It returns a ready response when the database can be reached and an HTTP 503 response when the check fails.

`POST /api/v1/upload` accepts a multipart form field named `file`. It only accepts files with an `image/*` content type. The endpoint writes the file bytes to disk with a generated stored filename and inserts metadata into PostgreSQL: original filename, stored filename, file path, content type, file size, and creation time.

## Data Model

The upload metadata table is named `uploads`.

Columns:
- `id`: integer primary key
- `original_filename`: original client filename
- `stored_filename`: generated disk filename
- `file_path`: path used by the service to store the file
- `content_type`: uploaded content type
- `size_bytes`: uploaded file size in bytes
- `created_at`: UTC timestamp

## Error Handling

Non-image uploads return HTTP 415. Empty uploads return HTTP 400. Failed readiness checks return HTTP 503. Filesystem and database failures during upload are allowed to return server errors; the first scaffold does not add background cleanup or object storage.

## Testing

Tests will use FastAPI `TestClient`. Probe tests will cover liveness and both ready/unready database behavior where practical. Upload tests will cover image acceptance, disk persistence, metadata response shape, and non-image rejection.

## Out Of Scope

Authentication, image processing, object storage, migrations, Docker configuration, and Kubernetes manifests are not part of this initial scaffold.
