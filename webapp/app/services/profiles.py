from __future__ import annotations

from typing import Any, Dict, Optional

from .db import supabase_client
from .i18n import normalize_language
from .usage_tracker import invalidate_user_cache


def get_profile(user_id: str | None) -> Optional[Dict[str, Any]]:
    if not user_id:
        return None
    sb = supabase_client()
    try:
        response = sb.table("profiles").select("*").eq("id", user_id).limit(1).execute()
    except Exception:
        return None

    data = getattr(response, "data", None)
    if isinstance(data, list) and data:
        payload = data[0]
    elif isinstance(data, dict):
        payload = data
    else:
        return None
    return dict(payload)


def ensure_profile_exists(user_id: str | None) -> Optional[Dict[str, Any]]:
    """
    Ensures a profile exists for the given user_id. Creates one if it doesn't exist.
    This is a fallback in case the Supabase trigger fails.
    """
    if not user_id:
        return None

    # Try to get existing profile
    profile = get_profile(user_id)
    if profile:
        return profile

    # Profile doesn't exist, try to create it
    sb = supabase_client()
    try:
        response = sb.table("profiles").insert({"id": user_id}).execute()
        data = getattr(response, "data", None)
        if isinstance(data, list) and data:
            return dict(data[0])
        elif isinstance(data, dict):
            return dict(data)
    except Exception as e:
        # Log the error but don't crash - maybe it was created by another request
        import logging
        logging.warning(f"Could not create profile for user {user_id}: {e}")
        # Try to get it one more time in case it was created by the trigger
        return get_profile(user_id)

    return None


def update_language(user_id: str | None, language: str | None) -> bool:
    lang = normalize_language(language)
    if not user_id or not lang:
        return False
    sb = supabase_client()
    try:
        sb.table("profiles").update({"language": lang}).eq("id", user_id).execute()

        # Invalidate session cache to reflect updated language preference immediately
        invalidate_user_cache(user_id)
    except Exception:
        return False
    return True
