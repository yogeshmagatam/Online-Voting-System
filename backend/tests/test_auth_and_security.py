"""Security, auth, OTP, ballot secrecy, and boundary validation tests."""

from __future__ import annotations

import base64
import io

import app_mongodb
import bcrypt
from flask_jwt_extended import create_access_token
from PIL import Image


def _make_test_photo_data_url() -> str:
    img = Image.new("RGB", (64, 64), color=(120, 160, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _seed_user(
    mock_db,
    *,
    username: str,
    password: str = "StrongPass123!",
    role: str = "voter",
    email: str = "user@example.com",
    mfa_type: str = "email",
    identity_verified: bool = False,
    is_authorized_admin: bool = True,
):
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    doc = {
        "username": username,
        "password": hashed,
        "role": role,
        "email": email,
        "mfa_type": mfa_type,
        "identity_verified": identity_verified,
    }
    if role == "admin":
        doc["is_authorized_admin"] = is_authorized_admin
    return mock_db["users"].insert_one(doc).inserted_id


def test_malformed_json_returns_consistent_400_shape(client):
    resp = client.post(
        "/api/login",
        data="not-json",
        content_type="application/json",
    )
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["code"] == "invalid_json"
    assert "error" in body and "message" in body


def test_login_fails_closed_when_db_unavailable(client, monkeypatch):
    monkeypatch.setattr(app_mongodb, "mongodb_available", False)
    monkeypatch.setattr(app_mongodb, "users_collection", None)

    # Previously hardcoded admin/admin@123 or voter/voter123 bypassed DB auth
    for username, password in [("admin", "admin@123"), ("voter", "voter123")]:
        resp = client.post("/api/login", json={"username": username, "password": password})
        assert resp.status_code == 503
        assert resp.get_json()["code"] == "database_unavailable"


def test_register_voter_saves_photo_under_base_dir(client, mock_db, tmp_path):
    resp = client.post(
        "/api/register/voter",
        json={
            "username": "alice",
            "password": "Password123!",
            "voter_id": "V101",
            "email": "alice@example.com",
            "photo": _make_test_photo_data_url(),
        },
    )
    assert resp.status_code == 201
    user = mock_db["users"].find_one({"username": "alice"})
    assert user is not None
    expected_prefix = str(tmp_path / "uploads" / "user_photos")
    assert user["photo_path"].startswith(expected_prefix)


def test_otp_lockout_after_max_attempts_and_no_otp_in_logs(client, mock_db, capsys):
    user_id = _seed_user(mock_db, username="bob", mfa_type="email")

    login_resp = client.post("/api/login", json={"username": "bob", "password": "StrongPass123!"})
    assert login_resp.status_code == 200
    assert login_resp.get_json()["mfa_required"] is True

    otp_doc = mock_db["login_otp"].find_one({"user_id": str(user_id)})
    assert otp_doc is not None
    real_otp = otp_doc["otp_code"]

    # Ensure OTP and email were not printed to stdout logs
    captured = capsys.readouterr()
    assert real_otp not in captured.out
    assert "user@example.com" not in captured.out

    wrong_otp = "0000" if real_otp != "0000" else "9999"
    for _ in range(app_mongodb.OTP_MAX_ATTEMPTS):
        bad_resp = client.post(
            "/api/verify-otp",
            json={"user_id": str(user_id), "otp": wrong_otp},
        )
        assert bad_resp.status_code == 401

    # Even the real OTP must now fail because the OTP record was invalidated
    locked_resp = client.post(
        "/api/verify-otp",
        json={"user_id": str(user_id), "otp": real_otp},
    )
    assert locked_resp.status_code == 401
    assert "Too many failed" in locked_resp.get_json()["error"]


def test_verify_otp_rejects_invalid_object_id_with_400(client):
    resp = client.post("/api/verify-otp", json={"user_id": "not-an-objectid", "otp": "1234"})
    assert resp.status_code == 400
    assert resp.get_json()["code"] == "invalid_user_id"


def test_clear_otps_requires_admin(client, mock_db):
    mock_db["login_otp"].insert_one({"user_id": "u1", "verified": False})

    unauth = client.delete("/api/clear-otps")
    assert unauth.status_code == 401

    with app_mongodb.app.app_context():
        voter_token = create_access_token(identity="alice", additional_claims={"role": "voter"})
        admin_token = create_access_token(identity="admin", additional_claims={"role": "admin"})

    forbidden = client.delete(
        "/api/clear-otps",
        headers={"Authorization": f"Bearer {voter_token}"},
    )
    assert forbidden.status_code == 403

    allowed = client.delete(
        "/api/clear-otps",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert allowed.status_code == 200
    assert mock_db["login_otp"].count_documents({}) == 0


def test_votes_endpoints_enforce_ballot_secrecy(client, mock_db):
    mock_db["votes"].insert_one(
        {
            "user_id": "alice",
            "candidate": "Congress",
            "precinct": "Precinct 1",
            "transaction_id": "tx-123",
            "verified": True,
        }
    )

    with app_mongodb.app.app_context():
        voter_token = create_access_token(identity="alice", additional_claims={"role": "voter"})
        admin_token = create_access_token(identity="admin", additional_claims={"role": "admin"})

    # Voter cannot list all votes
    assert (
        client.get("/api/votes", headers={"Authorization": f"Bearer {voter_token}"}).status_code
        == 403
    )

    # Admin gets votes without voter user_id linkage
    admin_resp = client.get("/api/votes", headers={"Authorization": f"Bearer {admin_token}"})
    assert admin_resp.status_code == 200
    votes = admin_resp.get_json()
    assert len(votes) == 1
    assert "user_id" not in votes[0]

    # Public receipt verification hides voter identity and candidate choice
    verify_resp = client.get("/api/votes/verify/tx-123")
    assert verify_resp.status_code == 200
    verify_body = verify_resp.get_json()
    assert verify_body["verified"] is True
    assert verify_body["receipt"]["transaction_id"] == "tx-123"
    assert "user_id" not in verify_body["receipt"]
    assert "candidate" not in verify_body["receipt"]


def test_admin_stub_routes_require_jwt_and_admin_role(client):
    for path in [
        "/api/admin/activity-logs",
        "/api/admin/identity-verifications",
        "/api/admin/security-logs",
    ]:
        assert client.get(path).status_code == 401
        with app_mongodb.app.app_context():
            voter_token = create_access_token(identity="alice", additional_claims={"role": "voter"})
        assert (
            client.get(path, headers={"Authorization": f"Bearer {voter_token}"}).status_code == 403
        )


def test_login_rate_limiter_enforces_429_shape(client, mock_db):
    _seed_user(mock_db, username="carol", mfa_type="none")
    app_mongodb.limiter.enabled = True
    try:
        statuses = []
        for _ in range(12):
            resp = client.post("/api/login", json={"username": "carol", "password": "wrong"})
            statuses.append(resp.status_code)
            if resp.status_code == 429:
                assert resp.get_json()["code"] == "rate_limit_exceeded"
        assert 429 in statuses
    finally:
        app_mongodb.limiter.enabled = False
        app_mongodb.limiter.reset()

