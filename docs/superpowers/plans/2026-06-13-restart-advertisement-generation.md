# Restart Advertisement Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a real-estate-scoped API operation that always creates a new advertisement-generation run from the latest ready photo snapshot while preserving previous results.

**Architecture:** Add `run_number` to the existing durable job model and allocate manual runs under a real-estate row lock. Keep automatic creation idempotent at run `1`, expose manual creation through the advertisement-generation service and API, and separate latest-attempt diagnostics from the latest successful description in real-estate details.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, SQLAlchemy async ORM, Alembic, ARQ, pytest

---

### Task 1: Persist Multiple Runs Per Snapshot

**Files:**
- Create: `alembic/versions/202606130001_add_advertisement_generation_run_number.py`
- Modify: `app/models/advertisement_generation.py`
- Modify: `app/schemas/advertisement_generation.py`
- Modify: `tests/test_alembic.py`

- [ ] Add failing model/schema and Alembic assertions requiring `run_number`.
- [ ] Run `uv run pytest tests/test_alembic.py tests/test_advertisement_generation_api.py -v` and confirm failure because `run_number` is absent.
- [ ] Add non-null `run_number` with default `1`, expose it in `AdvertisementGenerationJobRead`, and create a migration that replaces `uq_advertisement_generation_snapshot` with uniqueness on `(real_estate_id, snapshot_hash, run_number)`.
- [ ] Run the focused tests and confirm they pass or PostgreSQL tests skip only because Docker is unavailable.

### Task 2: Add Automatic And Manual Run Creation

**Files:**
- Modify: `app/repositories/advertisement_generation.py`
- Modify: `app/services/advertisement_generation.py`
- Modify: `tests/test_advertisement_generation_service.py`
- Modify: `tests/test_repositories.py`

- [ ] Add failing service tests proving automatic creation uses/returns run `1`, manual creation always creates the next run from the latest ready eligible snapshot, missing real estates are distinguished, unavailable/ineligible snapshots conflict, and dispatch failure leaves the run queued.
- [ ] Add failing repository coverage for real-estate existence, run-specific lookup, and next-run allocation.
- [ ] Run focused tests and confirm failures are caused by missing run APIs.
- [ ] Implement `AdvertisementGenerationUnavailableError`, automatic run-1 creation, manual creation, and repository methods that lock the real-estate row and allocate the next run.
- [ ] Run focused tests and confirm they pass.

### Task 3: Expose The Manual Generation API

**Files:**
- Modify: `app/api/v1/advertisement_generation.py`
- Modify: `tests/test_advertisement_generation_api.py`

- [ ] Add failing API tests for `201`, `404`, and `409` from `POST /api/v1/real-estates/{real_estate_id}/advertisement-generation-jobs`.
- [ ] Run the API tests and confirm the route is missing.
- [ ] Add the real-estate-scoped POST route using the existing typed dependency and `AdvertisementGenerationJobRead`.
- [ ] Run the API tests and confirm they pass.

### Task 4: Preserve The Latest Successful Description

**Files:**
- Modify: `app/services/real_estates.py`
- Modify: `tests/test_real_estate_service.py`

- [ ] Add a failing test where a newer queued or failed run supplies monitoring fields while an older successful run supplies `advertisement_description`.
- [ ] Run the focused test and confirm it fails because the latest attempt currently supplies every field.
- [ ] Update `build_detail` to select latest attempt and latest successful run independently.
- [ ] Run the focused tests and confirm they pass.

### Task 5: Documentation And Full Verification

**Files:**
- Create: `docs/httpie/api/v1/advertisement_generation_jobs/create_advertisement_generation_job.sh`
- Modify: `README.md`

- [ ] Add the endpoint and HTTPie example to documentation.
- [ ] Run `uv run pytest -v`.
- [ ] Run `uv run ruff check .`.
- [ ] Run `uv run mypy app` if the project config supports mypy.
- [ ] Review `git diff --check` and the final diff against the approved design.
