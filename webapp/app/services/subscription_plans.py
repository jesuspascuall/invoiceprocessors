from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .db import supabase_client
from .i18n import get_translations


def _normalize_plan_slug(value: Any) -> str:
    if not isinstance(value, str):
        value = str(value or "")
    slug = value.strip().lower()
    if not slug:
        return ""
    slug = re.sub(r"[^a-z0-9]+", "_", slug)
    return slug.strip("_")


def _plan_slug_candidates(plan: Dict[str, Any] | None) -> List[str]:
    if not isinstance(plan, dict):
        return []
    slugs: List[str] = []
    for key in ("translation_key", "code", "slug", "name", "display_name", "label"):
        raw = plan.get(key)
        if raw in (None, ""):
            continue
        slug = _normalize_plan_slug(raw)
        if slug:
            slugs.append(slug)
            if slug.startswith("plan_"):
                trimmed = slug[5:]
                if trimmed:
                    slugs.append(trimmed)
    return slugs


def localized_plan_name(
    plan: Dict[str, Any] | None,
    *,
    strings: Dict[str, Any] | None = None,
    language: str | None = None,
) -> str:
    subscription_strings: Dict[str, Any] = strings if isinstance(strings, dict) else {}
    if not subscription_strings and language:
        translations = get_translations(language)
        if isinstance(translations, dict):
            subscription_strings = translations.get("subscription", {}) or {}

    fallback = (subscription_strings.get("plan_unknown") or subscription_strings.get("title") or "Plan") if subscription_strings else "Plan"
    translation_map = subscription_strings.get("plan_names") if isinstance(subscription_strings.get("plan_names"), dict) else {}

    for slug in _plan_slug_candidates(plan):
        localized = translation_map.get(slug)
        if isinstance(localized, str) and localized.strip():
            return localized.strip()

    if isinstance(plan, dict):
        for key in ("display_name", "label", "name"):
            raw = plan.get(key)
            if isinstance(raw, str) and raw.strip():
                if key == "name":
                    return raw.replace("_", " ").strip().title()
                return raw.strip()

    return fallback


def get_subscription_plan(plan_id: str | None) -> Optional[Dict[str, Any]]:
    if not plan_id:
        return None
    sb = supabase_client()
    try:
        response = (
            sb.table("subscription_plans")
            .select("id,name,price,invoices_per_month,stripe_price_id")
            .eq("id", plan_id)
            .limit(1)
            .execute()
        )
    except Exception:
        return None
    data = getattr(response, "data", None)
    if isinstance(data, list) and data:
        return dict(data[0])
    if isinstance(data, dict) and data:
        return dict(data)
    return None


def list_subscription_plans(order_key: str = "plan_order") -> List[Dict[str, Any]]:
    """
    Fetch every available subscription plan ordered by the provided column.

    Returns an empty list if the query fails so callers can show a fallback message.
    """
    from flask import current_app

    sb = supabase_client()
    try:
        query = (
            sb.table("subscription_plans")
            .select("id,name,price,invoices_per_month,plan_order,stripe_price_id")
        )
        if order_key:
            query = query.order(order_key, desc=False)
        response = query.execute()
    except Exception as e:
        current_app.logger.error(f"[SUBSCRIPTION] Error fetching subscription plans: {e}", exc_info=True)
        return []

    data = getattr(response, "data", None)
    if not isinstance(data, list):
        current_app.logger.error(f"[SUBSCRIPTION] Invalid response type from subscription_plans: {type(data)}")
        return []

    current_app.logger.info(f"[SUBSCRIPTION] Successfully fetched {len(data)} plans from database")
    return [dict(item) for item in data if isinstance(item, dict)]


def get_subscription_plan_by_stripe_price_id(stripe_price_id: str) -> Optional[Dict[str, Any]]:
    """
    Fetch a subscription plan by its Stripe Price ID.
    """
    if not stripe_price_id:
        return None
    
    sb = supabase_client()
    try:
        response = (
            sb.table("subscription_plans")
            .select("id,name,price,invoices_per_month,stripe_price_id")
            .eq("stripe_price_id", stripe_price_id)
            .limit(1)
            .execute()
        )
    except Exception:
        return None
        
    data = getattr(response, "data", None)
    if isinstance(data, list) and data:
        return dict(data[0])
    return None
