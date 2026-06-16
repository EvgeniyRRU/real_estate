from collections.abc import AsyncGenerator, Generator
from pathlib import Path
import sys
from uuid import uuid4

import docker
from docker.errors import DockerException
import pytest
import pytest_asyncio
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.postgres import PostgresContainer


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.models.base import Base
from app.api.v1.dependencies import get_current_session
from app.main import app
from app.schemas.auth import AuthenticatedSession, CurrentUserRead


@pytest.fixture(autouse=True)
def authenticated_api_requests() -> Generator[None]:
    app.dependency_overrides[get_current_session] = lambda: AuthenticatedSession(
        token="test-token",
        user=CurrentUserRead(id=1, username="test-user"),
    )
    try:
        yield
    finally:
        app.dependency_overrides.clear()


def _postgres_url(postgres: PostgresContainer, database: str | None = None) -> str:
    url = make_url(postgres.get_connection_url(driver="psycopg"))
    if database is not None:
        url = url.set(database=database)
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def postgres_container() -> Generator[PostgresContainer]:
    docker_client = None
    try:
        docker_client = docker.from_env()
        docker_client.ping()
    except DockerException as exc:
        pytest.skip(f"Docker is required for PostgreSQL Testcontainers tests: {exc}")
    finally:
        if docker_client is not None:
            docker_client.close()

    with PostgresContainer("postgres:16-alpine", driver="psycopg") as postgres:
        yield postgres


@pytest.fixture()
def postgres_database_url(postgres_container: PostgresContainer) -> Generator[str]:
    database_name = f"test_{uuid4().hex}"
    admin_url = _postgres_url(postgres_container)
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")

    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{database_name}"'))

    try:
        yield _postgres_url(postgres_container, database_name)
    finally:
        with admin_engine.connect() as connection:
            connection.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :database_name"),
                {"database_name": database_name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}"'))
        admin_engine.dispose()


@pytest_asyncio.fixture()
async def db_session(postgres_database_url: str) -> AsyncGenerator[AsyncSession]:
    engine = create_async_engine(postgres_database_url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            yield session
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await engine.dispose()
