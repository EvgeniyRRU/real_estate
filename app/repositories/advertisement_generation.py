"""
SQLAlchemy persistence for durable advertisement-generation jobs.

This module coordinates database access required by the final advertisement
generation stage. It stores immutable input snapshots, atomically claims due
jobs for workers, identifies real estates ready for generation, and recovers
jobs left in progress by interrupted workers.
"""

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.advertisement_generation import AdvertisementGenerationJob, AdvertisementGenerationState
from app.models.image_processing import ImageProcessingJob
from app.models.normalization import NormalizationJob, NormalizationState
from app.models.upload import Upload


class SqlAlchemyAdvertisementGenerationJobRepository:
    """
    Persist and coordinate advertisement-generation jobs with SQLAlchemy.

    The repository owns transaction boundaries for advertisement-generation
    records. Its claim and recovery operations use SQL updates so multiple ARQ
    workers or reconciliation passes cannot process the same queued job
    concurrently.

    Attributes:
        _db: Async SQLAlchemy session used for queries and transactions.

    """

    def __init__(self, db: AsyncSession) -> None:
        """
        Initialize the repository.

        Args:
            db: Async SQLAlchemy session used for all repository operations.

        """
        self._db = db

    async def add(self, job: AdvertisementGenerationJob) -> AdvertisementGenerationJob:
        """
        Persist an advertisement-generation job idempotently.

        A real estate and snapshot hash uniquely identify generation work. If a
        concurrent transaction inserts the same snapshot first, this method
        rolls back the failed insert and returns the already-persisted job.

        Args:
            job: New advertisement-generation job to persist.

        Returns:
            The committed and refreshed job, or the existing job for the same
            real-estate snapshot.

        Raises:
            IntegrityError: If insertion fails for a constraint other than the
                expected duplicate snapshot constraint.

        """
        self._db.add(job)
        try:
            await self._db.commit()
        except IntegrityError:
            await self._db.rollback()
            existing = await self.get_for_snapshot(job.real_estate_id, job.snapshot_hash)
            if existing is None:
                raise
            return existing
        await self._db.refresh(job)
        return job

    async def get(self, job_id: int) -> AdvertisementGenerationJob | None:
        """
        Return an advertisement-generation job by primary key.

        Args:
            job_id: Primary key of the job to load.

        Returns:
            The matching job, or ``None`` when it does not exist.

        """
        return await self._db.get(AdvertisementGenerationJob, job_id)

    async def get_for_snapshot(self, real_estate_id: int, snapshot_hash: str) -> AdvertisementGenerationJob | None:
        """
        Return generation work for an immutable real-estate snapshot.

        Args:
            real_estate_id: Primary key of the real estate owning the snapshot.
            snapshot_hash: Deterministic hash of eligible normalization-job IDs.

        Returns:
            The matching advertisement-generation job, or ``None`` when the
            snapshot has not been persisted.

        """
        return await self._db.scalar(
            select(AdvertisementGenerationJob).where(
                AdvertisementGenerationJob.real_estate_id == real_estate_id,
                AdvertisementGenerationJob.snapshot_hash == snapshot_hash,
            )
        )

    async def get_ready_snapshot(self, real_estate_id: int) -> list[NormalizationJob] | None:
        """
        Load the complete latest successful normalization snapshot.

        The latest image-processing job is selected independently for every
        photo assigned to the real estate. A snapshot is ready only when every
        current photo has a corresponding normalization job and every selected
        normalization job succeeded. Non-real-estate classifications remain in
        this snapshot so the service layer can exclude them or log that no
        eligible photos exist.

        Results are ordered by photo creation time and photo ID to provide a
        deterministic input order for snapshot hashing and LLM requests.

        Args:
            real_estate_id: Primary key of the real estate to evaluate.

        Returns:
            Ordered latest successful normalization jobs for every current
            photo, or ``None`` when the real estate has no photos or any photo
            is not ready.

        """
        rows = list(
            await self._db.scalars(
                select(NormalizationJob)
                .join(ImageProcessingJob)
                .join(Upload)
                .where(
                    Upload.real_estate_id == real_estate_id,
                    ImageProcessingJob.id
                    == select(func.max(ImageProcessingJob.id))
                    .where(ImageProcessingJob.upload_id == Upload.id)
                    .correlate(Upload)
                    .scalar_subquery(),
                )
                .order_by(Upload.created_at, Upload.id)
            )
        )
        photo_count = await self._db.scalar(
            select(func.count(Upload.id)).where(Upload.real_estate_id == real_estate_id)
        )
        if not photo_count or len(rows) != photo_count:
            return None
        if any(job.state != NormalizationState.SUCCEEDED.value for job in rows):
            return None
        return rows

    async def list_candidate_real_estate_ids(self) -> list[int]:
        """
        List real estates that have at least one assigned photo.

        The reconciler uses this list to re-evaluate readiness and recover
        advertisement jobs whose direct normalization-success handoff was
        missed.

        Returns:
            Distinct non-null real-estate primary keys with assigned uploads.

        """
        ids = await self._db.scalars(select(Upload.real_estate_id).where(Upload.real_estate_id.is_not(None)).distinct())
        return [real_estate_id for real_estate_id in ids if real_estate_id is not None]

    async def save(self, job: AdvertisementGenerationJob) -> AdvertisementGenerationJob:
        """
        Commit and refresh changes to an existing generation job.

        Args:
            job: Tracked advertisement-generation job containing state or
                result changes.

        Returns:
            The committed and refreshed job.

        """
        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def claim_due(self, job_id: int, now: datetime) -> AdvertisementGenerationJob | None:
        """
        Atomically claim one due queued job for worker execution.

        Claiming succeeds only when the job remains queued, its scheduled
        attempt time has arrived, and attempts remain. The update increments
        the attempt counter and records the first start time before loading the
        owning real estate required to construct the final LLM input.

        Args:
            job_id: Primary key of the job a worker is attempting to claim.
            now: Current timestamp used for due checks and state timestamps.

        Returns:
            The claimed processing job with its real estate loaded, or ``None``
            when the job is missing, not due, already claimed, or exhausted.

        """
        claimed = await self._db.scalar(
            update(AdvertisementGenerationJob)
            .where(
                AdvertisementGenerationJob.id == job_id,
                AdvertisementGenerationJob.state == AdvertisementGenerationState.QUEUED.value,
                AdvertisementGenerationJob.next_attempt_at <= now,
                AdvertisementGenerationJob.attempt_count < AdvertisementGenerationJob.max_attempts,
            )
            .values(
                state=AdvertisementGenerationState.PROCESSING.value,
                attempt_count=AdvertisementGenerationJob.attempt_count + 1,
                started_at=func.coalesce(AdvertisementGenerationJob.started_at, now),
                updated_at=now,
            )
            .returning(AdvertisementGenerationJob.id)
        )
        await self._db.commit()
        if not claimed:
            return None
        return await self._db.get(
            AdvertisementGenerationJob,
            claimed,
            options=(selectinload(AdvertisementGenerationJob.real_estate),),
        )

    async def list_due(self, now: datetime) -> list[AdvertisementGenerationJob]:
        """
        List queued generation jobs ready for dispatch.

        Args:
            now: Current timestamp used to determine whether scheduled attempts
                are due.

        Returns:
            Queued jobs whose next attempt time has arrived and whose maximum
            attempt count has not been reached.

        """
        return list(
            await self._db.scalars(
                select(AdvertisementGenerationJob).where(
                    AdvertisementGenerationJob.state == AdvertisementGenerationState.QUEUED.value,
                    AdvertisementGenerationJob.next_attempt_at <= now,
                    AdvertisementGenerationJob.attempt_count < AdvertisementGenerationJob.max_attempts,
                )
            )
        )

    async def reset_stale(self, cutoff: datetime, now: datetime) -> None:
        """
        Recover generation jobs left processing by interrupted workers.

        Stale jobs with attempts remaining are returned to the queue for
        another attempt. Jobs interrupted during their final allowed attempt
        are marked failed so reconciliation does not dispatch them forever.

        Args:
            cutoff: Processing jobs updated before this timestamp are stale.
            now: Current timestamp used for recovery state transitions.

        """
        await self._db.execute(
            update(AdvertisementGenerationJob)
            .where(
                AdvertisementGenerationJob.state == AdvertisementGenerationState.PROCESSING.value,
                AdvertisementGenerationJob.updated_at < cutoff,
                AdvertisementGenerationJob.attempt_count < AdvertisementGenerationJob.max_attempts,
            )
            .values(state=AdvertisementGenerationState.QUEUED.value, next_attempt_at=now, updated_at=now)
        )
        await self._db.execute(
            update(AdvertisementGenerationJob)
            .where(
                AdvertisementGenerationJob.state == AdvertisementGenerationState.PROCESSING.value,
                AdvertisementGenerationJob.updated_at < cutoff,
                AdvertisementGenerationJob.attempt_count >= AdvertisementGenerationJob.max_attempts,
            )
            .values(
                state=AdvertisementGenerationState.FAILED.value,
                completed_at=now,
                updated_at=now,
                error_message="Advertisement worker stopped during the final attempt",
            )
        )
        await self._db.commit()

    async def get_normalizations(self, job_ids: list[int]) -> list[NormalizationJob]:
        """
        Load normalization jobs in immutable snapshot order.

        SQL ``IN`` queries do not preserve caller order, so the loaded jobs are
        indexed and then reconstructed according to ``job_ids``. Missing IDs
        are omitted; the service will fail the generation attempt if required
        snapshot data cannot produce a valid request.

        Args:
            job_ids: Ordered normalization-job primary keys stored on a
                generation snapshot.

        Returns:
            Existing normalization jobs ordered to match ``job_ids``.

        """
        jobs = list(await self._db.scalars(select(NormalizationJob).where(NormalizationJob.id.in_(job_ids))))
        jobs_by_id = {job.id: job for job in jobs}
        return [jobs_by_id[job_id] for job_id in job_ids if job_id in jobs_by_id]
