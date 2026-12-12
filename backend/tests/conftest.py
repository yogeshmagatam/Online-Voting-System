"""Shared pytest fixtures using mongomock so tests never touch a real database."""

from __future__ import annotations

import os

import mongomock
import pytest

# Prevent real MongoDB connection attempts during module import in tests
os.environ.setdefault("SKIP_MONGO_CONNECT", "1")
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-bytes-long")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-bytes")

import app_mongodb  # noqa: E402
from behavior_tracker import initialize_behavior_tracker  # noqa: E402


@pytest.fixture()
def mock_db(tmp_path, monkeypatch):
    """Provide an isolated mongomock database and temp BASE_DIR for each test."""
    client = mongomock.MongoClient()
    db = client["test_election_db"]

    monkeypatch.setattr(app_mongodb, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(app_mongodb, "mongo_client", client)
    monkeypatch.setattr(app_mongodb, "db", db)
    monkeypatch.setattr(app_mongodb, "mongodb_available", True)
    monkeypatch.setattr(app_mongodb, "users_collection", db["users"])
    monkeypatch.setattr(app_mongodb, "login_otp_collection", db["login_otp"])
    monkeypatch.setattr(app_mongodb, "master_voter_list_collection", db["master_voter_list"])
    monkeypatch.setattr(app_mongodb, "votes_collection", db["votes"])

    initialize_behavior_tracker(db)
    app_mongodb.limiter.enabled = False
    app_mongodb.app.config["TESTING"] = True
    return db


@pytest.fixture()
def client(mock_db):
    """Return a Flask test client backed by the isolated mongomock DB."""
    return app_mongodb.app.test_client()

