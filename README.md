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

`REDIS_URL` defaults to `redis://localhost:6379/0`. Image processing jobs use
three total attempts by default, with transient failures retried after
approximately 10 and 30 seconds.

Create database tables for the initial SQLAlchemy scaffold:

```bash
make db-init
```

### Docker

Start the development stack with FastAPI, the ARQ worker, PostgreSQL, and Redis:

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

### Logging

The web service and worker write logs to standard output. Docker and the
deployment platform are responsible for collection, retention, and rotation;
the application does not write log files inside containers.

Docker images and Compose services emit structured JSON by default. Local
commands use readable console logs by default. Configure logging with:

- `LOG_LEVEL`: `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`.
- `LOG_FORMAT`: `json` or `console`.
- `SERVICE_NAME`: process name included in every record.
- `ENVIRONMENT`: deployment environment included in every record.

HTTP responses include `X-Request-ID`. A printable incoming `X-Request-ID` of
at most 128 characters is reused; otherwise the service generates one. Request
logs contain the method, path without query parameters, status code, duration,
and request ID. Request bodies, headers, filenames, file paths, prompts,
provider payloads, and secrets are not logged.

View logs from the full Compose stack or one service:

```bash
docker compose logs -f
docker compose logs -f web
docker compose logs -f worker
```

JSON records consistently include `timestamp`, `level`, `event`, `logger`,
`service`, and `environment`, plus event-specific identifiers and counts.
Successful liveness and readiness requests are omitted to reduce probe noise.

### User management CLI

The user management CLI operates directly on the database configured by
`DATABASE_URL`. Initialize the database tables before using it:

```bash
make db-init
```

Run commands locally from the project root with:

```bash
uv run python -m app.cli.users <command> [username]
```

When using Docker Compose, run the CLI in the `web` service so it uses the
Compose database configuration:

```bash
docker compose run --rm web uv run --no-sync python -m app.cli.users <command> [username]
```

Available commands:

| Command | Description |
| --- | --- |
| `list` | List usernames and show whether each account is `active` or `disabled`. |
| `create <username>` | Create an active user. Prompts for a password and confirmation. |
| `set-password <username>` | Set a new password, clear login lockouts, and revoke all active sessions. |
| `disable <username>` | Disable login for the user and revoke all active sessions. |
| `enable <username>` | Re-enable login for a disabled user. |
| `unlock <username>` | Clear failed-login counters and the current lockout. |
| `revoke-sessions <username>` | Revoke all active sessions without changing the password or account status. |

For example:

```bash
uv run python -m app.cli.users create alice
uv run python -m app.cli.users list
uv run python -m app.cli.users set-password alice
uv run python -m app.cli.users disable alice
uv run python -m app.cli.users enable alice
uv run python -m app.cli.users unlock alice
uv run python -m app.cli.users revoke-sessions alice
```

Usernames are trimmed, converted to lowercase, and must contain 3-64 ASCII
letters, numbers, dots, underscores, or hyphens. They must start with a letter
or number. Password entry is hidden; passwords must contain 14-256 characters,
must not start or end with whitespace, and must match the confirmation prompt.

Use `--help` to show the command list:

```bash
uv run python -m app.cli.users --help
```

### Endpoints

`GET /api/v1/ping` returns liveness status.

`GET /api/v1/ready` checks PostgreSQL connectivity.

`POST /api/v1/auth/token` accepts OAuth2 form fields `username` and `password`
and returns a revocable bearer token valid for seven days. All other business
endpoints require that token. `GET /api/v1/auth/me` returns the current user,
and `POST /api/v1/auth/logout` revokes the presented token.

`POST /api/v1/upload` accepts multipart image uploads in a `file` field, stores image bytes on disk, and stores metadata in PostgreSQL.

`POST /api/v1/uploads/{upload_id}/processing-jobs` creates and dispatches a
durable image processing job. PostgreSQL stores job status and results; Redis
transports work to the ARQ worker. If Redis is temporarily unavailable, the job
remains queued and the worker reconciler dispatches it after Redis recovers.

`GET /api/v1/processing-jobs/{job_id}` returns processing status, attempt
counters, generated description, and failure details.

`POST /api/v1/real-estates/{real_estate_id}/advertisement-generation-jobs`
creates and dispatches a new advertisement-generation run from the real
estate's latest fully processed photo snapshot. Each request preserves previous
runs and returns `409 Conflict` when the latest snapshot is not ready or has no
photos classified as real estate.

Run the worker outside Docker Compose:

```bash
make worker
```

### Smoke testing

Create the first user from the deployment environment:

```bash
uv run python -m app.cli.users create alice
```

Obtain a token before running protected HTTPie scripts:

```bash
docs/httpie/api/v1/auth/login.sh alice
export AUTH_TOKEN="<access_token returned by login.sh>"
docs/httpie/api/v1/auth/me.sh
```

Every protected script requires `AUTH_TOKEN` and sends it as a bearer token.
The liveness, readiness, and login scripts remain public.

If HTTPie returns `502 Bad Gateway` for a localhost endpoint while `curl` works,
your system proxy settings are probably intercepting Python Requests traffic.

Pass image paths and resource IDs explicitly to the HTTPie scripts. Each upload
keeps its original filename as metadata and receives a unique UUID-based stored
filename, so different images may safely use the same original filename.

```bash
docs/httpie/api/v1/upload/upload_image.sh docs/httpie/api/v1/upload/demo.jpeg
docs/httpie/api/v1/image_processing/create_processing_job.sh 1

docs/httpie/api/v1/upload/upload_image.sh docs/httpie/api/v1/upload/another.jpeg
docs/httpie/api/v1/image_processing/create_processing_job.sh 2

docs/httpie/api/v1/advertisement_generation_jobs/create_advertisement_generation_job.sh 1
```
Bypass proxies for loopback addresses when smoke testing:

```bash
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
  http --ignore-stdin --print=BbHh GET http://127.0.0.1:8000/api/v1/ping
```

The scripts under `scripts/` set this bypass automatically.

### Production VPS deployment

The production deployment runs one immutable GHCR image on a single Ubuntu
24.04 LTS VPS with Docker Compose, Caddy-managed HTTPS, PostgreSQL, Redis, and
a shared uploads volume. The only public container ports are Caddy's `80` and
`443`; PostgreSQL, Redis, the web process, and the worker stay on the Compose
network.

Prepare the VPS:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
mkdir -p ~/diplome
```

Point the deployment domain's DNS record at the VPS public IP, copy
`compose.prod.yml` and `Caddyfile` into `~/diplome`, and create a server-only
`.env` from `.env.production.example`. Replace `IMAGE`, `IMAGE_TAG`,
`POSTGRES_PASSWORD`, `OPENROUTER_API_KEY`, and `DOMAIN` with real values. Use a
read-only GHCR token if the package is private:

```bash
echo "<ghcr-token>" | docker login ghcr.io -u "<github-user>" --password-stdin
```

First deployment:

```bash
cd ~/diplome
docker compose --env-file .env -f compose.prod.yml pull
docker compose --env-file .env -f compose.prod.yml up -d db redis
docker compose --env-file .env -f compose.prod.yml run --rm migrate
docker compose --env-file .env -f compose.prod.yml up -d web worker caddy
docker compose --env-file .env -f compose.prod.yml run --rm web python -m app.cli.users create admin
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ping"
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ready"
```

After the health checks pass, log in through the API, upload an image, start
processing, and confirm the worker completes the job. Reboot the VPS once and
confirm `web`, `worker`, `db`, `redis`, and `caddy` recover automatically:

```bash
docker compose --env-file .env -f compose.prod.yml ps
```

Rollout:

1. Select a successful GHCR commit SHA.
2. Create database and uploads backups.
3. Set `IMAGE_TAG` in `.env` to the selected SHA.
4. Pull the image.
5. Run migrations.
6. Recreate `web` and `worker`.
7. Run health checks and one workflow smoke test.

```bash
docker compose --env-file .env -f compose.prod.yml pull
docker compose --env-file .env -f compose.prod.yml run --rm migrate
docker compose --env-file .env -f compose.prod.yml up -d web worker
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ping"
curl --fail --silent --show-error "https://$DOMAIN/api/v1/ready"
```

Rollback:

1. Restore the previous `IMAGE_TAG` in `.env`.
2. Pull and recreate `web` and `worker`.
3. Restore the database backup when the migration is not backward-compatible.

```bash
docker compose --env-file .env -f compose.prod.yml pull
docker compose --env-file .env -f compose.prod.yml up -d web worker
```

Backups:

```bash
mkdir -p backups
docker compose --env-file .env -f compose.prod.yml exec -T db \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom \
  > "backups/diplome-$(date +%F).dump"
docker run --rm \
  -v diplome_uploads:/uploads:ro \
  -v "$PWD/backups:/backups" \
  alpine tar -czf "/backups/uploads-backup-$(date +%F).tar.gz" -C / uploads
```

Copy both backup files to storage outside the VPS and keep at least seven daily
copies for the demo deployment.

Restore:

```bash
docker compose --env-file .env -f compose.prod.yml up -d db redis
docker compose --env-file .env -f compose.prod.yml exec -T db \
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists \
  < backups/diplome-YYYY-MM-DD.dump
docker run --rm \
  -v diplome_uploads:/uploads \
  -v "$PWD/backups:/backups:ro" \
  alpine sh -c "rm -rf /uploads/* && tar -xzf /backups/uploads-backup-YYYY-MM-DD.tar.gz -C /"
docker compose --env-file .env -f compose.prod.yml up -d web worker caddy
```

Validate restored data in a temporary environment before relying on the
procedure: uploaded files should exist in the uploads volume, metadata should
match the database rows, and the API should return the restored real-estate and
job records.
