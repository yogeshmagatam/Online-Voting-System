"""Tests for BehaviorTracker guards, deterministic hashing, /api/auth/me, and voting."""

from __future__ import annotations

import app_mongodb
import bcrypt
from behavior_tracker import BehaviorTracker
from flask_jwt_extended import create_access_token
from fraud_detection import FraudDetector
from random_forest_fraud import stable_hash_int


def _seed_voter(mock_db, username: str = "voter1", identity_verified: bool = False):
    hashed = bcrypt.hashpw(b"Secret123!", bcrypt.gensalt())
    mock_db["users"].insert_one(
        {
            "username": username,
            "password": hashed,
            "role": "voter",
            "email": f"{username}@example.com",
            "mfa_type": "none",
            "identity_verified": identity_verified,
            "age": 28,
        }
    )


def test_behavior_tracker_disabled_is_safe():
    tracker = BehaviorTracker(None)
    assert tracker.get_recent_votes("u1") == 0
    assert tracker.get_voter_history("u1") == []
    assert tracker.get_fraud_assessments() == []
    assert tracker.export_training_data() == []
    tracker.track_vote_attempt("u1", "s1", {}, {})
    tracker.store_fraud_assessment({"voter_id": "u1"})


def test_export_training_data_emits_fraud_label_and_admin_route_counts_it(client, mock_db):
    tracker = BehaviorTracker(mock_db)
    tracker.track_vote_attempt("alice", "sess-1", {"login_attempts": 1}, {"ip_address": "1.2.3.4"})
    tracker.store_fraud_assessment({"voter_id": "alice", "risk_level": "high"})

    exported = tracker.export_training_data(labeled_only=True)
    assert len(exported) == 1
    assert exported[0]["fraud_label"] == 1

    with app_mongodb.app.app_context():
        admin_token = create_access_token(identity="admin", additional_claims={"role": "admin"})

    resp = client.get(
        "/api/admin/export-training-data",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["total_records"] == 1
    assert body["labeled_records"] == 1


def test_deterministic_feature_hashing():
    assert stable_hash_int("192.168.1.10") == stable_hash_int("192.168.1.10")
    assert stable_hash_int("192.168.1.10") != stable_hash_int("192.168.1.11")

    detector = FraudDetector()
    f1 = detector.extract_model_features(
        {"voter_id": "V001", "age": 30},
        {"ip_address": "10.0.0.1", "user_agent": "Mozilla/5.0", "session_duration": 45},
        [],
    )
    f2 = detector.extract_model_features(
        {"voter_id": "V001", "age": 30},
        {"ip_address": "10.0.0.1", "user_agent": "Mozilla/5.0", "session_duration": 45},
        [],
    )
    assert f1 == f2


def test_auth_me_reflects_verification_and_vote_status(client, mock_db):
    _seed_voter(mock_db, username="dana", identity_verified=False)
    with app_mongodb.app.app_context():
        token = create_access_token(identity="dana", additional_claims={"role": "voter"})

    me_before = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_before.status_code == 200
    assert me_before.get_json()["identity_verified"] is False
    assert me_before.get_json()["has_voted"] is False

    # Unverified voter cannot cast vote
    blocked = client.post(
        "/api/cast-vote",
        headers={"Authorization": f"Bearer {token}"},
        json={"vote": {"candidate_id": "Congress"}},
    )
    assert blocked.status_code == 403

    # Simulate completed face verification
    mock_db["users"].update_one({"username": "dana"}, {"$set": {"identity_verified": True}})

    me_verified = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_verified.status_code == 200
    assert me_verified.get_json()["identity_verified"] is True

    cast_resp = client.post(
        "/api/cast-vote",
        headers={"Authorization": f"Bearer {token}"},
        json={"vote": {"candidate_id": "Congress"}, "behavior_data": {"timeSpent": 42}},
    )
    assert cast_resp.status_code == 200
    assert "transaction_id" in cast_resp.get_json()

    me_after = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_after.status_code == 200
    assert me_after.get_json()["has_voted"] is True

    # Second vote must be rejected
    second_vote = client.post(
        "/api/cast-vote",
        headers={"Authorization": f"Bearer {token}"},
        json={"vote": {"candidate_id": "BJP"}},
    )
    assert second_vote.status_code == 400

