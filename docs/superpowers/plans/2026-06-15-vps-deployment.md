# VPS Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deploy the Diplome API on one VPS using production Docker Compose, Caddy-managed HTTPS, and immutable images published to GHCR.

**Architecture:** A single VPS runs Caddy, the FastAPI web process, the ARQ worker, PostgreSQL, and Redis through Docker Compose. PostgreSQL, Redis, and uploaded files use persistent volumes; only Caddy publishes ports. GitHub Actions builds one production image for web, worker, migrations, and operator CLI commands, while releases are applied manually over SSH.

**Tech Stack:** Docker Engine, Docker Compose, Caddy, GHCR, GitHub Actions, FastAPI, ARQ, PostgreSQL, Redis, Alembic.

---

## Deployment Decisions

- Target: diploma/demo deployment where brief maintenance downtime is acceptable.
- Public access: a domain over HTTPS.
- Reverse proxy: Caddy running in Docker.
- Artifact delivery: GHCR image tagged with the Git commit SHA.
- Release trigger: manual rollout over SSH after CI succeeds.
- Data placement: PostgreSQL, Redis, and uploads remain on the VPS.
- Backup placement: daily database and upload backups copied outside the VPS.

## File Structure

- Create `compose.prod.yml`: production services, private networking, persistent volumes, healthchecks, and restart policies.
- Create `Caddyfile`: HTTPS termination and reverse proxy configuration.
- Create `.env.production.example`: documented non-secret production variables.
- Modify `Dockerfile`: include Alembic files so the image can run migrations.
- Modify `.github/workflows/ci.yml`: publish immutable production images to GHCR after successful checks on `main`.
- Modify `README.md`: document first deployment, rollout, rollback, backup, restore, and smoke-test commands.

### Task 1: Make the Production Image Migration-Capable

**Files:**
- Modify: `Dockerfile`

- [ ] Copy `alembic.ini` and `alembic/` into the production image.
- [ ] Build the image locally:

```bash
docker build --tag diplome:prod .
```

- [ ] Verify migrations can be invoked from the image:

```bash
docker run --rm diplome:prod uv run --no-sync alembic --help
```

- [ ] Commit:

```bash
git add Dockerfile
git commit -m "build: include migrations in production image"
```

### Task 2: Add the Production Compose Stack

**Files:**
- Create: `compose.prod.yml`
- Create: `.env.production.example`

- [ ] Define these services in `compose.prod.yml`:
  - `web`: GHCR image, production environment, uploads volume, internal port `8000`, healthcheck using `/api/v1/ready`, and `restart: unless-stopped`.
  - `worker`: the same image with `uv run --no-sync arq app.worker.WorkerSettings`, uploads volume, and `restart: unless-stopped`.
  - `migrate`: the same image with `uv run --no-sync alembic upgrade head`, configured as an operator-run one-shot service.
  - `db`: PostgreSQL 17, strong password from environment, persistent volume, healthcheck, no published host port, and `restart: unless-stopped`.
  - `redis`: Redis 7 with append-only persistence, persistent volume, healthcheck, no published host port, and `restart: unless-stopped`.
- [ ] Keep `web`, `worker`, `db`, and `redis` on a private Compose network.
- [ ] Document required values in `.env.production.example` without real secrets:

```dotenv
DOMAIN=api.example.com
IMAGE=ghcr.io/owner/diplome
IMAGE_TAG=commit-sha
POSTGRES_DB=diplome
POSTGRES_USER=diplome
POSTGRES_PASSWORD=replace-with-a-long-random-password
OPENROUTER_API_KEY=replace-with-secret
LOG_LEVEL=INFO
LOG_FORMAT=json
ENVIRONMENT=production
```

- [ ] Validate the rendered configuration with temporary non-secret values:

```bash
docker compose --env-file .env.production.example -f compose.prod.yml config --quiet
```

- [ ] Confirm the rendered configuration does not publish PostgreSQL or Redis ports.
- [ ] Commit:

```bash
git add compose.prod.yml .env.production.example
git commit -m "build: add production compose stack"
```

### Task 3: Add Caddy HTTPS Termination

**Files:**
- Create: `Caddyfile`
- Modify: `compose.prod.yml`

- [ ] Configure Caddy to proxy the configured domain to `web:8000`.
- [ ] Publish only Caddy ports `80` and `443`.
- [ ] Persist Caddy data and configuration in named volumes so certificates survive restarts.
- [ ] Configure Caddy to reject request bodies larger than 25 MB before proxying them to the application.
- [ ] Validate Compose configuration:

```bash
docker compose --env-file .env.production.example -f compose.prod.yml config --quiet
```

- [ ] Commit:

```bash
git add Caddyfile compose.prod.yml
git commit -m "build: add caddy reverse proxy"
```

### Task 4: Publish Production Images to GHCR

**Files:**
- Modify: `.github/workflows/ci.yml`

- [ ] Add a publish job that runs on pushes to `main` only after format, lint, tests, dependency audit, and image audit succeed.
- [ ] Grant the job `packages: write` permission.
- [ ] Authenticate to `ghcr.io` with `GITHUB_TOKEN`.
- [ ] Build and push the production image with the immutable commit SHA tag.
- [ ] Publish only the immutable commit SHA tag; do not use `latest` for deployments.
- [ ] Verify the workflow syntax and inspect the first successful package publication in GHCR.
- [ ] Commit:

```bash
git add .github/workflows/ci.yml
git commit -m "ci: publish production image to ghcr"
```

### Task 5: Prepare the VPS

**Files:**
- No repository files.

- [ ] Provision an Ubuntu 24.04 LTS VPS with at least 2 CPU, 4 GB RAM, and enough disk space for images and backups.
- [ ] Point the deployment domain's DNS record to the VPS public IP.
- [ ] Create a non-root deployment user and allow SSH key authentication only.
- [ ] Install Docker Engine and the Docker Compose plugin.
- [ ] Allow inbound traffic only on SSH, HTTP, and HTTPS; restrict SSH by source IP where practical.
- [ ] Create the deployment directory and a server-only `.env` from `.env.production.example`.
- [ ] Generate a strong PostgreSQL password and set the real `OPENROUTER_API_KEY`.
- [ ] Authenticate the VPS to GHCR with read-only package credentials.

### Task 6: Perform the First Deployment

**Files:**
- No repository files.

- [ ] Copy `compose.prod.yml` and `Caddyfile` to the deployment directory.
- [ ] Set `IMAGE_TAG` to a successful immutable GHCR commit SHA.
- [ ] Pull the selected image:

```bash
docker compose --env-file .env -f compose.prod.yml pull
```

- [ ] Start PostgreSQL and Redis:

```bash
docker compose --env-file .env -f compose.prod.yml up -d db redis
```

- [ ] Apply migrations:

```bash
docker compose --env-file .env -f compose.prod.yml run --rm migrate
```

- [ ] Start the application and proxy:

```bash
docker compose --env-file .env -f compose.prod.yml up -d web worker caddy
```

- [ ] Create the first operator account:

```bash
docker compose --env-file .env -f compose.prod.yml run --rm web python -m app.cli.users create admin
```

- [ ] Verify HTTPS and health endpoints:

```bash
curl --fail --silent --show-error https://api.example.com/api/v1/ping
curl --fail --silent --show-error https://api.example.com/api/v1/ready
```

- [ ] Log in, upload an image, start processing, and confirm the worker completes the job.
- [ ] Reboot the VPS and confirm all long-running services recover automatically.

### Task 7: Document and Test Rollout and Rollback

**Files:**
- Modify: `README.md`

- [ ] Document the release sequence:
  1. Select a successful GHCR commit SHA.
  2. Create a database and uploads backup.
  3. Update `IMAGE_TAG`.
  4. Pull the image.
  5. Run migrations.
  6. Recreate `web` and `worker`.
  7. Run health and workflow smoke tests.
- [ ] Document rollback:
  1. Restore the previous `IMAGE_TAG`.
  2. Pull and recreate `web` and `worker`.
  3. Restore the database backup when the migration is not backward-compatible.
- [ ] Test a rollout from one SHA tag to another and a rollback to the previous tag.
- [ ] Commit:

```bash
git add README.md
git commit -m "docs: document production deployment workflow"
```

### Task 8: Add and Validate Backups

**Files:**
- Modify: `README.md`

- [ ] Document a daily `pg_dump` backup command executed through the PostgreSQL container.
- [ ] Document an uploads archive command using a temporary container mounted to the uploads volume.
- [ ] Copy both backups to storage outside the VPS.
- [ ] Define retention appropriate for the demo, with at least seven daily copies.
- [ ] Restore PostgreSQL and uploads into a temporary environment and verify uploaded files and metadata agree.
- [ ] Record the tested restore procedure in `README.md`.
- [ ] Commit:

```bash
git add README.md
git commit -m "docs: add backup and restore procedure"
```

## Final Verification

- [ ] Run repository checks:

```bash
uv run --frozen ruff format --check .
uv run --frozen ruff check .
uv run --frozen pytest -v
docker build --tag diplome:prod .
docker compose --env-file .env.production.example -f compose.prod.yml config --quiet
```

- [ ] Confirm only ports `22`, `80`, and `443` are reachable publicly.
- [ ] Confirm Caddy renews and persists HTTPS certificates.
- [ ] Confirm `web` and `worker` share uploaded files.
- [ ] Confirm PostgreSQL, Redis, and uploads survive container recreation and VPS reboot.
- [ ] Confirm a backup can be restored.
- [ ] Confirm secrets are absent from Git history, Compose output shared publicly, and application logs.
