from __future__ import annotations

import hmac
import secrets
from functools import wraps
from typing import Optional

from flask import jsonify, request, session

_SESSION_KEY = "_csrf_token"


def generate_csrf_token() -> str:
    token = session.get(_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[_SESSION_KEY] = token
    return token


def validate_csrf_token(token: Optional[str]) -> bool:
    expected = session.get(_SESSION_KEY)
    if not expected or not token:
        return False
    try:
        return hmac.compare_digest(str(expected), str(token))
    except Exception:
        return False


def rotate_csrf_token() -> str:
    token = secrets.token_urlsafe(32)
    session[_SESSION_KEY] = token
    return token


def csrf_protected(fn):
    """
    Decorator to validate CSRF token on POST/PUT/DELETE/PATCH requests.

    Checks for token in X-CSRF-Token header.
    Returns 403 with JSON error if validation fails.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if request.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
            token = request.headers.get('X-CSRF-Token')
            if not validate_csrf_token(token):
                return jsonify({"error": "Invalid CSRF token"}), 403
        return fn(*args, **kwargs)
    return wrapper
