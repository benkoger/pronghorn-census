"""Pytest configuration and session-wide fixtures for Airial API testing."""

from __future__ import annotations

import os
from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import fakeredis
import pytest
import redis
from dotenv import load_dotenv
from flask import Flask
from moto import mock_aws

from testing.mock_spicedb import MockSpiceClient

# Patch redis.from_url to in-memory fakeredis instances so Valkey is not needed
_fake_server = fakeredis.FakeServer()
_fake_redis_instances: dict[str, fakeredis.FakeRedis] = {}


def _fake_from_url(url: str, **kwargs: Any) -> fakeredis.FakeRedis:
    if url not in _fake_redis_instances:
        db = kwargs.get("db")
        if db is None:
            db = redis.connection.parse_url(url).get("db")
        _fake_redis_instances[url] = fakeredis.FakeRedis(
            server=_fake_server,
            db=int(db) if db is not None else 0,
        )
    return _fake_redis_instances[url]


redis.from_url = _fake_from_url


# support running on runner or locally with .env.test
if not os.getenv("CI"):
    load_dotenv(".env.test", override=True)


@pytest.fixture(scope="session", autouse=True)
def global_env() -> bool:
    """Ensures test environment variables are loaded and locked for the session.

    This autouse fixture runs once per test session to guarantee that all
    environment variables defined in `.env.test` (when present) are set before
    any test modules or app instances are initialized, without overriding
    container or CI environment variables.

    Returns:
        bool: True indicating the environment configuration has been locked in.
    """
    return True


@pytest.fixture(scope="session")
def database_pool() -> Generator[None]:
    """Opens a dedicated database connection pool and Database instance for the test worker.

    Initializes the worker's Database instance and connection pool,
    mirroring production worker isolation.

    Yields:
        None: Test execution context with an open connection pool.
    """
    from app.extensions import base

    base._spice_client = MockSpiceClient()
    base.create_pool(min_size=1, max_size=1)

    yield

    base.close_pool()


@pytest.fixture(scope="function", autouse=True)
def reset_worker_spice_client(database_pool: None) -> Generator[None]:
    """Ensures MockSpiceClient is freshly reset and permissive before and after each test.

    Resets the worker's SpiceDB client state so that negative-permission tests
    cannot leak state or sticky denial flags across tests.

    Yields:
        None: Test execution context with an isolated, clean MockSpiceClient.
    """
    from app.extensions import base

    if isinstance(base._spice_client, MockSpiceClient):
        base._spice_client.reset()
    else:
        base._spice_client = MockSpiceClient()
    try:
        yield
    finally:
        if isinstance(base._spice_client, MockSpiceClient):
            base._spice_client.reset()
        else:
            base._spice_client = MockSpiceClient()


@pytest.fixture(scope="session")
def shared_app(database_pool: None) -> Generator[Flask]:
    """Instantiates and configures a shared Flask application for the test session.

    Creates the application once per worker session, initializes mock S3
    buckets, and sets up session defaults.

    Args:
        database_pool: The session database pool fixture.

    Yields:
        Flask: The configured Flask application instance.
    """
    os.environ["AWS_ACCESS_KEY_ID"] = "foobar_key"
    os.environ["AWS_SECRET_ACCESS_KEY"] = "foobar_secret"
    os.environ["AWS_SECURITY_TOKEN"] = "foobar_token"
    os.environ["AWS_SESSION_TOKEN"] = "foobar_token"
    os.environ.pop("AWS_ENDPOINT_URL_S3", None)

    with mock_aws(), patch("config.s3_config", None):
        from app import create_app
        from app.extensions import base, login_manager

        app_instance = create_app()

        app_instance.config.update(
            {
                "TESTING": True,
                "SESSION_COOKIE_SECURE": False,
                "SESSION_COOKIE_DOMAIN": None,
                "SESSION_COOKIE_HTTPONLY": False,
                "SERVER_NAME": "localhost",
                "SESSION_PROTECTION": None,
            }
        )
        login_manager.session_protection = None

        with app_instance.app_context():
            base._spice_client = MockSpiceClient()

            s3_client: Any = app_instance.s3
            bucket_name = app_instance.config.get("BUCKET_NAME", "airial-bucket")
            s3_client.create_bucket(Bucket=bucket_name)

            app_instance._s3_dirty = False  # type: ignore[attr-defined]
            for op in (
                "PutObject",
                "CreateMultipartUpload",
                "UploadPart",
                "CompleteMultipartUpload",
                "CopyObject",
            ):
                s3_client.meta.events.register(
                    f"before-call.s3.{op}",
                    lambda **kwargs: setattr(app_instance, "_s3_dirty", True),
                )

        yield app_instance


@pytest.fixture
def app(shared_app: Flask) -> Generator[Flask]:
    """Provides the shared Flask application instance for the test.

    Args:
        shared_app (Flask): The session-scoped Flask application fixture.

    Yields:
        Flask: The configured Flask application instance.
    """
    yield shared_app
