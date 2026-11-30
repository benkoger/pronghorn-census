"""Pytest configuration and session-wide fixtures for Airial API testing."""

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

# Patch redis.from_url to in-memory fakeredis instances so Valkey is not needed
_fake_server = fakeredis.FakeServer()
_fake_redis_instances: dict[str, fakeredis.FakeRedis] = {}


def _fake_from_url(url: str, **kwargs):
    if url not in _fake_redis_instances:
        _fake_redis_instances[url] = fakeredis.FakeRedis(server=_fake_server)
    return _fake_redis_instances[url]


redis.from_url = _fake_from_url


from testing.mock_spicedb import MockSpiceClient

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


@pytest.fixture(scope="session", autouse=True)
def database_pool() -> Generator[None]:
    """Opens the database connection pool once for the session.

    Opening and closing a pool for each test costs about a second; every test
    rolls its transaction back, so they can share one.

    Yields:
        None: The session's tests, run on the open pool.
    """
    # Imported here so the environment above is loaded before the app reads it.
    from app.extensions import base

    base._spice_client = MockSpiceClient()
    base.create_pool()
    yield
    base.close_pool()


@pytest.fixture(scope="session")
def shared_app(database_pool: None) -> Generator[Flask]:
    """Instantiates and configures a shared Flask application for the test session.

    Creates the application once per worker session, pre-authenticates the test
    user, initializes mock S3 buckets, and sets up session defaults.

    Args:
        database_pool: The session database connection pool fixture.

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
