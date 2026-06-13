# Restart Advertisement Generation Design

## Goal

Allow a client to request another advertisement description for a real estate
without deleting or overwriting previous generation jobs.

Each manual request creates a distinct paid generation run from the real
estate's latest fully processed photo snapshot. Previous generated
descriptions and diagnostics remain available.

## API

Add:

```http
POST /api/v1/real-estates/{real_estate_id}/advertisement-generation-jobs
```

The endpoint accepts no request body and returns the newly queued
`AdvertisementGenerationJobRead` with `201 Created`.

Responses:

- `201 Created`: a new generation run was persisted and dispatch was attempted.
- `404 Not Found`: the real estate does not exist.
- `409 Conflict`: the real estate has no photos, at least one latest photo
  processing or normalization result is incomplete, or no latest normalized
  photo is classified as real estate.

Every successful request creates a new job, even when another job for the same
snapshot is queued or processing.

## Persistence

Add a non-null integer `run_number` column to
`advertisement_generation_jobs`. Existing rows receive `run_number = 1`.

Replace the current unique constraint on `(real_estate_id, snapshot_hash)` with
a unique constraint on `(real_estate_id, snapshot_hash, run_number)`.

Run numbers start at `1` and increase independently for each real-estate
snapshot:

- Automatic generation and reconciliation create or return run `1`.
- Manual generation creates `max(run_number) + 1`.

The repository allocates a manual run number while holding a row lock on the
owning real estate. This serializes concurrent manual requests for that real
estate, so every accepted request creates a distinct sequential run without
unique-constraint races.

Each job preserves its own immutable snapshot identifiers and generation
configuration, plus its own attempts, timestamps, result, raw response, and
error details.

## Service Behavior

Keep automatic job creation idempotent. `create_job(real_estate_id)` continues
to evaluate the latest ready snapshot, but only creates or returns run `1`.
Worker reconciliation therefore cannot continuously create new runs.

Add a separate manual creation method. It:

1. Confirms that the real estate exists.
2. Loads the latest complete successful normalization snapshot for all current
   photos.
3. Filters out photos not classified as real estate.
4. Returns a conflict result when the snapshot is unavailable or has no
   eligible photos.
5. Creates the next run for the eligible snapshot using current provider,
   model, prompt, and retry settings.
6. Attempts dispatch after persistence.

Dispatch failures are logged and suppressed. The durable queued job remains
available for worker reconciliation.

The worker continues to claim each job atomically by its database ID. Separate
runs receive separate database and deterministic ARQ job IDs, so they can be
processed independently.

## Real-Estate Detail Projection

Real-estate detail keeps the existing latest-attempt monitoring fields:

- `advertisement_generation_job_id`
- `advertisement_generation_state`
- `advertisement_generation_error`

These fields come from the newest generation run by creation time and ID.

`advertisement_description` comes from the newest successful generation run,
not necessarily the newest attempt. A queued, processing, or failed manual run
therefore does not hide the previous successful description. It becomes the
displayed description only after it succeeds.

No new response fields are required.

## Components Changed

- API route: add the real-estate-scoped POST operation and map missing or
  unavailable input to `404` and `409`.
- Advertisement generation service: separate idempotent automatic creation
  from always-new manual creation.
- Advertisement repository: distinguish missing real estates from unavailable
  snapshots and atomically allocate manual run numbers.
- Advertisement model and Alembic migration: add `run_number` and replace the
  unique constraint.
- Advertisement read schema: expose `run_number`.
- Real-estate service: project latest attempt diagnostics separately from the
  latest successful description.
- HTTPie/README documentation: document the manual generation endpoint.

## Error And Concurrency Handling

- Concurrent automatic creation remains idempotent through the run `1` unique
  constraint.
- Concurrent manual requests are serialized by the real-estate row lock and
  each create a different run.
- Manual generation is allowed while another run is queued or processing.
- A failed immediate Redis dispatch does not fail the HTTP request because the
  persisted queued job can be reconciled later.
- Database failures propagate through the existing application error handling.

## Testing

Add focused coverage for:

- API success returning `201` and the new job.
- API `404` for a missing real estate.
- API `409` for no photos, incomplete latest processing, and no eligible
  real-estate photos.
- Repeated manual requests creating distinct sequential runs for the same
  snapshot.
- Concurrent manual requests allocating unique run numbers.
- Automatic creation and reconciliation returning run `1` rather than creating
  additional runs.
- Manual creation using the latest ready snapshot and current generation
  settings.
- Dispatch failure leaving the new job queued.
- Previous jobs and descriptions remaining unchanged.
- Real-estate detail exposing newest attempt status while retaining the newest
  successful description.
- Alembic upgrade and downgrade behavior for `run_number` and the replacement
  unique constraint.

## Out Of Scope

- Cancelling an active generation run.
- Deduplicating repeated manual requests.
- Choosing an older photo snapshot for a new run.
- Explicitly selecting or publishing a specific successful description.
- Authorization, rate limiting, and generation-cost quotas.
