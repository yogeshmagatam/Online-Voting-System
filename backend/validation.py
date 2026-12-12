"""Boundary validation and consistent JSON error helpers for Flask endpoints."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from bson.objectid import ObjectId
from flask import Request, Response, jsonify


def error_response(
    error: str,
    code: str,
    status_code: int,
    message: str | None = None,
    details: dict[str, Any] | None = None,
) -> tuple[Response, int]:
    """Return a consistent JSON error envelope across all API routes."""
    payload: dict[str, Any] = {
        "error": error,
        "code": code,
        "message": message or error,
    }
    if details is not None:
        payload["details"] = details
    return jsonify(payload), status_code


def parse_json_body(
    req: Request,
    required_fields: Sequence[str] = (),
) -> tuple[dict[str, Any] | None, tuple[Response, int] | None]:
    """Parse a JSON object request body and validate required non-empty fields."""
    data = req.get_json(silent=True)
    if not isinstance(data, dict):
        return None, error_response(
            "Invalid or missing JSON request body",
            "invalid_json",
            400,
        )

    missing: list[str] = []
    for field in required_fields:
        value = data.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field)

    if missing:
        return None, error_response(
            f"Missing required fields: {', '.join(missing)}",
            "missing_fields",
            400,
            details={"missing": missing},
        )

    return data, None


def validate_object_id(raw_id: Any) -> ObjectId | None:
    """Safely convert a string ID to a BSON ObjectId, returning None if invalid."""
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    try:
        return ObjectId(raw_id.strip())
    except Exception:
        return None

