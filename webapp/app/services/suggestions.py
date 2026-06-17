from __future__ import annotations

from typing import Any, Dict, List, Optional

from flask import current_app
from supabase import create_client

from .db import supabase_client

MAX_SUGGESTION_LENGTH = 2000


def _normalize_language(language: str | None) -> str | None:
    if not language:
        return None
    return language.split("-")[0].lower()


def _sanitize_text(text: str | None) -> str:
    return (text or "").strip()


def create_suggestion(user_id: str | None, text: str | None, language: str | None = None, access_token: Optional[str] = None) -> bool:
    """
    Insert a suggestion row on behalf of the provided user.

    Returns True on success, False on validation errors or Supabase failures.

    Args:
        user_id: The user ID to associate with the suggestion
        text: The suggestion text
        language: Optional language code
        access_token: Optional JWT access token for RLS authentication
    """
    if not user_id:
        return False
    suggestion_text = _sanitize_text(text)
    if not suggestion_text or len(suggestion_text) > MAX_SUGGESTION_LENGTH:
        return False

    payload: Dict[str, Any] = {
        "user_id": user_id,
        "suggestion": suggestion_text,
    }

    # If access_token is provided, create an authenticated client for RLS
    if access_token:
        try:
            url = current_app.config.get("SUPABASE_URL", "").strip()
            anon_key = current_app.config.get("SUPABASE_ANON_KEY", "").strip()
            if not url or not anon_key:
                return False
            # Create a client with the anon key and set the access token
            sb = create_client(url, anon_key)
            # Set the auth header manually
            sb.postgrest.auth(access_token)
        except Exception:
            return False
    else:
        sb = supabase_client()

    try:
        sb.table("suggestions").insert(payload).execute()
    except Exception:
        return False
    return True


def list_user_suggestions(user_id: str | None, limit: int = 20) -> List[Dict[str, Any]]:
    if not user_id:
        return []
    max_rows = max(1, min(100, int(limit or 20)))
    sb = supabase_client()
    try:
        response = (
            sb.table("suggestions")
            .select("id,suggestion,status,created_at")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(max_rows)
            .execute()
        )
    except Exception:
        return []
    data = getattr(response, "data", None)
    if not isinstance(data, list):
        return []
    return [dict(item) for item in data if isinstance(item, dict)]
