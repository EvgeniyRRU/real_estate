# Dockerizing Design

## Goal

Add container support for local development and production deployment of the FastAPI service, with PostgreSQL available through Docker Compose and a structure that can later add worker services without redesigning the container contract.

## Architecture

The application will use two explicit Dockerfiles:

- `Dockerfile.dev` builds a development image with all project dependency groups installed and runs the FastAPI development server with reload.
- `Dockerfile` builds a production image with only runtime dependencies installed and runs the FastAPI production server.

`docker-compose.yml` will define the local development stack. It will include `web` and `db` services, named volumes for database and upload persistence, and shared environment variables through a YAML anchor so future services such as a Celery worker can reuse the same database and upload settings.

## Components

- `web`: FastAPI app built from `Dockerfile.dev`, bind-mounted to the repository root, listening on host port `8000`.
- `db`: official PostgreSQL image with a persistent data volume and a healthcheck using `pg_isready`.
- `uploads`: named volume mounted at `/app/uploads` so uploaded files survive container restarts.
- `.dockerignore`: keeps local caches, virtual environments, git metadata, notebooks, and runtime artifacts out of image build contexts.

## Data Flow

The application reads `DATABASE_URL` and `UPLOAD_DIR` from environment variables. In Compose, `DATABASE_URL` points to the service hostname `db`:

```text
postgresql+psycopg://postgres:postgres@db:5432/diplome
```

`UPLOAD_DIR` is set to `/app/uploads`, matching the upload volume mount inside the container.

## Future Worker Support

Compose will keep shared app configuration in anchors. A future worker can be added by building the same app image, depending on `db`, and reusing the shared environment and upload volume. No Celery-specific dependency or service will be added yet because the project does not currently include Celery.

## Testing

Validation will include:

- `docker compose config` to verify Compose syntax and interpolation.
- A production image build command when local Docker is available.
- Existing Python tests where practical, without requiring a live local PostgreSQL instance outside Docker.
