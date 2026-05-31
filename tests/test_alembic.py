import os
import sqlite3
import subprocess
import sys
from pathlib import Path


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


def sqlite_table_names(database_path: Path) -> set[str]:
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()

    return {row[0] for row in rows}


def sqlite_column_names(database_path: Path, table_name: str) -> list[str]:
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()

    return [row[1] for row in rows]


def test_alembic_upgrade_and_downgrade_uploads_table(tmp_path: Path) -> None:
    database_path = tmp_path / "alembic.sqlite3"
    database_url = f"sqlite:///{database_path}"

    upgrade = run_alembic("upgrade", "head", database_url)

    assert upgrade.returncode == 0, upgrade.stderr
    assert "uploads" in sqlite_table_names(database_path)
    assert "image_processing_jobs" in sqlite_table_names(database_path)
    assert sqlite_column_names(database_path, "uploads") == [
        "id",
        "original_filename",
        "stored_filename",
        "file_path",
        "content_type",
        "size_bytes",
        "created_at",
    ]
    assert sqlite_column_names(database_path, "image_processing_jobs") == [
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
    ]

    downgrade = run_alembic("downgrade", "base", database_url)

    assert downgrade.returncode == 0, downgrade.stderr
    assert "uploads" not in sqlite_table_names(database_path)
    assert "image_processing_jobs" not in sqlite_table_names(database_path)
