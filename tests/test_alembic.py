import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect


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


def test_alembic_upgrade_and_downgrade_uploads_table(postgres_database_url: str) -> None:
    upgrade = run_alembic("upgrade", "head", postgres_database_url)

    assert upgrade.returncode == 0, upgrade.stderr
    assert "uploads" in table_names(postgres_database_url)
    assert "image_processing_jobs" in table_names(postgres_database_url)
    assert "real_estates" in table_names(postgres_database_url)
    assert "normalization_jobs" in table_names(postgres_database_url)
    assert "advertisement_generation_jobs" in table_names(postgres_database_url)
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
    ]

    downgrade = run_alembic("downgrade", "base", postgres_database_url)

    assert downgrade.returncode == 0, downgrade.stderr
    assert "uploads" not in table_names(postgres_database_url)
    assert "image_processing_jobs" not in table_names(postgres_database_url)
    assert "real_estates" not in table_names(postgres_database_url)
    assert "normalization_jobs" not in table_names(postgres_database_url)
    assert "advertisement_generation_jobs" not in table_names(postgres_database_url)
