from __future__ import annotations

from functools import wraps
from typing import Any, Dict, Optional
from urllib.parse import quote

from flask import abort, g, redirect, request, url_for

from .services.db import supabase_client


def extract_bearer_token() -> Optional[str]:
    """Extract JWT bearer token from request headers or cookies."""
    header = (request.headers.get("Authorization") or "").strip()
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    fallback = (request.headers.get("X-Supabase-Auth") or "").strip()
    if fallback:
        return fallback
    cookie_token = (request.cookies.get("sb-access-token") or "").strip()
    return cookie_token or None


# Backwards compatibility alias
_extract_bearer_token = extract_bearer_token


def _user_to_dict(user: Any) -> Optional[Dict[str, Any]]:
    if user is None:
        return None
    if isinstance(user, dict):
        return dict(user)
    for attr in ("model_dump", "dict"):
        if hasattr(user, attr):
            try:
                return dict(getattr(user, attr)())  # type: ignore[call-arg]
            except Exception:
                continue
    data: Dict[str, Any] = {}
    for key in ("id", "email", "aud", "role"):
        if hasattr(user, key):
            data[key] = getattr(user, key)
    return data or None


def current_supabase_user(force: bool = False) -> Optional[Dict[str, Any]]:
    cached = getattr(g, "supabase_user", None)
    if cached is not None or hasattr(g, "supabase_user"):
        # Allow explicit None cache to avoid repeated lookups
        if force and cached is None:
            abort(401)
        return cached

    token = _extract_bearer_token()
    if not token:
        g.supabase_user = None
        if force:
            abort(401)
        return None

    try:
        response = supabase_client().auth.get_user(token)
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Auth error: {e}", exc_info=True)
        g.supabase_user = None
        if force:
            abort(401)
        return None

    user_obj = getattr(response, "user", None)
    if user_obj is None and isinstance(response, dict):
        user_obj = response.get("user")
    user = _user_to_dict(user_obj)
    g.supabase_user = user
    if user:
        g.supabase_owner_id = user.get("id")
    if force and user is None:
        abort(401)
    return user


def require_supabase_user(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_supabase_user(force=False)
        if not user:
            wants_html = False
            try:
                wants_html = request.accept_mimetypes.accept_html
            except Exception:
                wants_html = False
            if wants_html and request.method in {"GET", "HEAD"}:
                login_url = url_for("auth.login")
                path = request.full_path if request.query_string else request.path
                redirect_param = quote(path or "/", safe="/?=&")
                return redirect(f"{login_url}?redirect={redirect_param}")
            abort(401)
        return fn(*args, **kwargs)

    return wrapper


def require_owner_and_processor(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_supabase_user(force=True) or {}
        processor_id = kwargs.get("processor_id") or kwargs.get("mailbox_id")
        if not processor_id and request and request.view_args:
            processor_id = request.view_args.get("processor_id")
        pid = (processor_id or "").strip()
        if not pid:
            abort(400, description="processor_id is required")
        g.supabase_owner_id = user.get("id")
        g.supabase_processor_id = pid
        return fn(*args, **kwargs)

    return wrapper
