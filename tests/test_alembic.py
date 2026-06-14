import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_alembic(command: str, revision: str, database_url: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url

    return subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(PROJECT_ROOT / "alembic.ini"),
            command,
            revision,
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def table_names(database_url: str) -> set[str]:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            return set(inspect(connection).get_table_names())
    finally:
        engine.dispose()


def column_names(database_url: str, table_name: str) -> list[str]:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            return [column["name"] for column in inspect(connection).get_columns(table_name)]
    finally:
        engine.dispose()


def constraint_names(database_url: str, table_name: str) -> set[str]:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            names = {
                constraint["name"]
                for constraint in inspector.get_unique_constraints(table_name)
                + inspector.get_check_constraints(table_name)
                if constraint["name"]
            }
            return names
    finally:
        engine.dispose()


def test_alembic_upgrade_and_downgrade_uploads_table(postgres_database_url: str) -> None:
    upgrade = run_alembic("upgrade", "head", postgres_database_url)

    assert upgrade.returncode == 0, upgrade.stderr
    assert "uploads" in table_names(postgres_database_url)
    assert "image_processing_jobs" in table_names(postgres_database_url)
    assert "real_estates" in table_names(postgres_database_url)
    assert "normalization_jobs" in table_names(postgres_database_url)
    assert "advertisement_generation_jobs" in table_names(postgres_database_url)
    assert "users" in table_names(postgres_database_url)
    assert "auth_sessions" in table_names(postgres_database_url)
    assert column_names(postgres_database_url, "users") == [
        "id",
        "username",
        "password_hash",
        "is_active",
        "failed_login_attempts",
        "lockout_count",
        "locked_until",
        "created_at",
        "updated_at",
    ]
    assert column_names(postgres_database_url, "auth_sessions") == [
        "id",
        "user_id",
        "token_digest",
        "expires_at",
        "created_at",
        "revoked_at",
    ]
    assert "ck_users_failed_login_attempts" in constraint_names(postgres_database_url, "users")
    assert column_names(postgres_database_url, "uploads") == [
        "id",
        "original_filename",
        "stored_filename",
        "file_path",
        "content_type",
        "size_bytes",
        "created_at",
        "real_estate_id",
    ]
    assert column_names(postgres_database_url, "real_estates") == [
        "id",
        "name",
        "created_at",
        "updated_at",
    ]
    assert column_names(postgres_database_url, "image_processing_jobs") == [
        "id",
        "upload_id",
        "state",
        "provider",
        "model",
        "prompt",
        "description",
        "raw_response",
        "error_message",
        "created_at",
        "updated_at",
        "started_at",
        "completed_at",
        "attempt_count",
        "max_attempts",
        "next_attempt_at",
    ]
    assert column_names(postgres_database_url, "normalization_jobs") == [
        "id",
        "image_processing_job_id",
        "state",
        "provider",
        "model",
        "prompt",
        "attributes",
        "raw_response",
        "error_message",
        "created_at",
        "updated_at",
        "started_at",
        "completed_at",
        "attempt_count",
        "max_attempts",
        "next_attempt_at",
    ]
    assert column_names(postgres_database_url, "advertisement_generation_jobs") == [
        "id",
        "real_estate_id",
        "state",
        "normalization_job_ids",
        "snapshot_hash",
        "provider",
        "model",
        "prompt",
        "description",
        "raw_response",
        "error_message",
        "created_at",
        "updated_at",
        "started_at",
        "completed_at",
        "attempt_count",
        "max_attempts",
        "next_attempt_at",
        "run_number",
    ]

    downgrade = run_alembic("downgrade", "base", postgres_database_url)

    assert downgrade.returncode == 0, downgrade.stderr
    assert "uploads" not in table_names(postgres_database_url)
    assert "image_processing_jobs" not in table_names(postgres_database_url)
    assert "real_estates" not in table_names(postgres_database_url)
    assert "normalization_jobs" not in table_names(postgres_database_url)
    assert "advertisement_generation_jobs" not in table_names(postgres_database_url)
    assert "users" not in table_names(postgres_database_url)
    assert "auth_sessions" not in table_names(postgres_database_url)


def test_advertisement_run_number_downgrade_refuses_to_delete_rerun_history(postgres_database_url: str) -> None:
    upgrade = run_alembic("upgrade", "head", postgres_database_url)
    assert upgrade.returncode == 0, upgrade.stderr

    engine = create_engine(postgres_database_url)
    try:
        with engine.begin() as connection:
            real_estate_id = connection.execute(
                text(
                    """
                    INSERT INTO real_estates (name, created_at, updated_at)
                    VALUES ('Apartment', now(), now())
                    RETURNING id
                    """
                )
            ).scalar_one()
            for run_number in (1, 2):
                connection.execute(
                    text(
                        """
                        INSERT INTO advertisement_generation_jobs (
                            real_estate_id, state, normalization_job_ids, snapshot_hash, provider, model, prompt,
                            created_at, updated_at, attempt_count, max_attempts, next_attempt_at, run_number
                        )
                        VALUES (
                            :real_estate_id, 'queued', '[]', 'snapshot', 'openrouter', 'model', 'prompt',
                            now(), now(), 0, 3, now(), :run_number
                        )
                        """
                    ),
                    {"real_estate_id": real_estate_id, "run_number": run_number},
                )
    finally:
        engine.dispose()

    downgrade = run_alembic("downgrade", "202606120001", postgres_database_url)

    assert downgrade.returncode != 0
    assert "Cannot downgrade while advertisement generation reruns exist" in downgrade.stderr


def test_advertisement_run_number_upgrade_backfills_existing_jobs_and_replaces_constraints(
    postgres_database_url: str,
) -> None:
    upgrade = run_alembic("upgrade", "202606120001", postgres_database_url)
    assert upgrade.returncode == 0, upgrade.stderr

    engine = create_engine(postgres_database_url)
    try:
        with engine.begin() as connection:
            real_estate_id = connection.execute(
                text(
                    """
                    INSERT INTO real_estates (name, created_at, updated_at)
                    VALUES ('Apartment', now(), now())
                    RETURNING id
                    """
                )
            ).scalar_one()
            job_id = connection.execute(
                text(
                    """
                    INSERT INTO advertisement_generation_jobs (
                        real_estate_id, state, normalization_job_ids, snapshot_hash, provider, model, prompt,
                        created_at, updated_at, attempt_count, max_attempts, next_attempt_at
                    )
                    VALUES (
                        :real_estate_id, 'queued', '[]', 'snapshot', 'openrouter', 'model', 'prompt',
                        now(), now(), 0, 3, now()
                    )
                    RETURNING id
                    """
                ),
                {"real_estate_id": real_estate_id},
            ).scalar_one()
    finally:
        engine.dispose()

    upgrade = run_alembic("upgrade", "head", postgres_database_url)
    assert upgrade.returncode == 0, upgrade.stderr

    engine = create_engine(postgres_database_url)
    try:
        with engine.connect() as connection:
            run_number = connection.execute(
                text("SELECT run_number FROM advertisement_generation_jobs WHERE id = :job_id"),
                {"job_id": job_id},
            ).scalar_one()
    finally:
        engine.dispose()

    constraints = constraint_names(postgres_database_url, "advertisement_generation_jobs")
    assert run_number == 1
    assert "uq_advertisement_generation_snapshot" not in constraints
    assert "uq_advertisement_generation_snapshot_run" in constraints
    assert "ck_advertisement_generation_jobs_run_number" in constraints
