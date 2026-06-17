"""Service utilities to manage invoice usage limits and counters."""

from __future__ import annotations

from typing import Dict, Optional, Tuple, Any, List
from flask import g, has_request_context, session

from .db import supabase_client
from .i18n import translate
from .normalization import coerce_int as _coerce_int, maybe_to_dict as _maybe_to_dict


def invalidate_user_cache(user_id: str) -> None:
    """
    Invalidate the session cache for a specific user.

    This should be called whenever user data changes that affects:
    - Profile information
    - Subscription plan
    - Usage counters

    Args:
        user_id: The user ID whose cache should be invalidated
    """
    if not has_request_context():
        return

    cache_key = f"user_cache_{user_id}_timestamp"
    if cache_key in session:
        session.pop(cache_key, None)
        session.modified = True


def _current_language() -> Optional[str]:
    """Return the active language code if the request context is available."""
    try:
        return getattr(g, "current_language", None)
    except RuntimeError:
        return None


def _current_user_id() -> Optional[str]:
    """Return the current user ID from the Flask context."""
    if not has_request_context():
        return None
    return getattr(g, "supabase_user_id", None)


def _get_user_profile(user_id: str) -> Optional[Dict]:
    """
    Fetch the user profile along with subscription plan metadata.

    Returns:
        Profile dictionary with plan data, or None if unavailable.
    """
    try:
        client = supabase_client()

        # First, get the profile data
        profile_response = (
            client.table("profiles")
            .select("id, subscription_plan_id, current_month_invoice_count")
            .eq("id", user_id)
            .single()
            .execute()
        )

        if not profile_response.data:
            return None

        profile = dict(profile_response.data)

        # If user has a plan assigned, fetch the plan details
        plan_id = profile.get("subscription_plan_id")
        if plan_id:
            try:
                plan_response = (
                    client.table("subscription_plans")
                    .select("invoices_per_month")
                    .eq("id", plan_id)
                    .single()
                    .execute()
                )
                if plan_response.data:
                    profile["subscription_plans"] = dict(plan_response.data)
            except Exception:
                # If plan fetch fails, continue without it (treated as no plan)
                pass

        return profile

    except Exception as e:
        # Log the error for debugging
        try:
            from flask import current_app
            current_app.logger.error(f"Error fetching user profile for {user_id}: {e}", exc_info=True)
        except Exception:
            pass
        return None


def can_process_invoice(user_id: Optional[str] = None, is_reprocessing: bool = False) -> Tuple[bool, Optional[str]]:
    """
    Check whether the user can process another invoice according to their plan.

    IMPORTANT: Both the initial processing and any reprocessing attempts count towards
    the monthly limit if they result in a new invoice record or a duplicate error.

    Args:
        user_id: Optional explicit user identifier (falls back to request context).
        is_reprocessing: Legacy flag, still counts toward the limit.

    Returns:
        Tuple (can_process: bool, error_message: str | None)
    """
    uid = user_id or _current_user_id()
    if not uid:
        return False, translate(
            _current_language(),
            "errors.unauthorized",
            default="You must sign in to continue.",
        )

    profile = _get_user_profile(uid)
    if not profile:
        return False, translate(
            _current_language(),
            "usage.profile_not_found",
            default="We couldn't load your usage profile. Please try again.",
        )

    # Retrieve plan limits
    plan_data = profile.get("subscription_plans")

    # If user has no plan assigned (subscription_plan_id is NULL), treat as unlimited
    # This allows new users to process invoices before being assigned a plan
    if not plan_data:
        return True, None

    invoices_limit = plan_data.get("invoices_per_month")

    # NULL plan limit => unlimited
    if invoices_limit is None:
        return True, None

    # Inspect current counter
    current_count = profile.get("current_month_invoice_count", 0)

    if current_count > invoices_limit:
        return False, translate(
            _current_language(),
            "usage.limit_reached",
            default=f"You've reached your monthly limit of {invoices_limit} invoices.",
            limit=invoices_limit,
        )

    return True, None


def increment_invoice_count(user_id: Optional[str] = None) -> bool:
    """
    Increment the user's monthly counter for processed invoices.

    IMPORTANT: Only call this when:
    - The invoice is processed successfully (status "ok" or "success").
    - The invoice is flagged as duplicate (code "duplicada").

    This applies to both initial processing and reprocessing attempts.

    DO NOT call this when:
    - There's any error other than duplicate (timeout, gpt_error, conversion_failed, etc.).

    Args:
        user_id: Optional explicit user identifier (falls back to request context).

    Returns:
        True if the counter increased successfully, False otherwise.
    """
    uid = user_id or _current_user_id()
    if not uid:
        return False

    try:
        client = supabase_client()
        # Call the SQL function that increments the usage counter
        client.rpc("increment_user_invoice_count", {"p_user_id": uid}).execute()

        # Invalidate session cache to reflect updated usage immediately
        invalidate_user_cache(uid)

        return True
    except Exception:
        return False


def get_usage_info(
    user_id: Optional[str] = None,
    profile_override: Optional[Dict] = None,
    plan_override: Optional[Dict] = None,
) -> Dict:
    """
    Retrieve information about the user's current usage.

    Args:
        user_id: Optional explicit user identifier (falls back to request context).
        profile_override: Optional dict with profile data (optimization).
        plan_override: Optional dict with plan data (optimization).

    Returns:
        Dict with:
            "current_count": int,
            "limit": int | None (None = unlimited),
            "remaining": int | None (None = unlimited),
            "percentage": float | None (None = unlimited),
            "status": "ok" | "warn" | "limit"
    """
    if profile_override:
        profile = profile_override
    else:
        uid = user_id or _current_user_id()
        if not uid:
            return {
                "current_count": 0,
                "limit": None,
                "remaining": None,
                "percentage": None,
                "status": "ok",
            }
        profile = _get_user_profile(uid)

    if not profile:
        return {
            "current_count": 0,
            "limit": None,
            "remaining": None,
            "percentage": None,
            "status": "ok",
        }

    current_count = int(profile.get("current_month_invoice_count") or 0)
    
    # Use plan_override if provided, otherwise check inside profile
    plan_data = plan_override or profile.get("subscription_plans")
    invoices_limit = None
    if plan_data and isinstance(plan_data, dict):
        val = plan_data.get("invoices_per_month")
        if val is not None:
            try:
                invoices_limit = int(val)
            except (ValueError, TypeError):
                invoices_limit = None
    
    # Only treat as limited if limit > 0.
    if invoices_limit is not None and invoices_limit <= 0:
        invoices_limit = None

    if invoices_limit is None:
        # Unlimited plan
        return {
            "current_count": current_count,
            "limit": None,
            "remaining": None,
            "percentage": None,
            "status": "ok",
        }

    remaining = max(0, invoices_limit - current_count)
    ratio = current_count / max(invoices_limit, 1)
    percentage = min(100.0, max(0.0, ratio * 100))
    
    status = "ok"
    if ratio >= 1:
        status = "limit"
    elif ratio >= 0.8:
        status = "warn"

    return {
        "current_count": current_count,
        "limit": invoices_limit,
        "remaining": remaining,
        "percentage": round(percentage, 1),
        "status": status,
    }


def check_and_send_usage_notifications(user_id: Optional[str] = None) -> None:
    """
    Check usage thresholds and record notifications if required.

    Notifications are triggered when the user reaches:
    - 80% of the limit (usage_80)
    - 90% of the limit (usage_90)
    - 100% of the limit (usage_100)

    Entries are stored in the usage_notifications table to avoid duplicates
    within the same billing period.

    Args:
        user_id: Optional explicit user identifier (falls back to request context).
    """
    uid = user_id or _current_user_id()
    if not uid:
        return

    usage = get_usage_info(uid)

    # Skip unlimited plans (no limit available)
    if usage["limit"] is None or usage["percentage"] is None:
        return

    percentage = usage["percentage"]

    # Decide which notification should be recorded for the current percentage
    notification_type = None
    if percentage >= 100:
        notification_type = "usage_100"
    elif percentage >= 90:
        notification_type = "usage_90"
    elif percentage >= 80:
        notification_type = "usage_80"

    if not notification_type:
        return

    try:
        client = supabase_client()
        profile = _get_user_profile(uid)
        if not profile:
            return

        # Determine the current billing period
        current_period = profile.get("current_month_period")
        if not current_period:
            return

        # Insert the notification (fails if constraint already satisfied)
        notification_data = {
            "user_id": uid,
            "notification_type": notification_type,
            "month_period": current_period,
        }

        client.table("usage_notifications").insert(notification_data).execute()

    except Exception:
        # If the insert fails (duplicate notification), ignore silently.
        pass


def reset_monthly_counters() -> None:
    """
    Reset monthly counters for all accounts via the Supabase RPC helper.

    Designed to be triggered at the beginning of every month (cron job or similar).
    The RPC performs:
    - Archive of the previous month's usage in monthly_invoice_usage (JSON).
    - Reset of current_month_invoice_count to 0.
    - Update of current_month_period to the current date.
    """
    try:
        client = supabase_client()
        client.rpc("reset_monthly_invoice_counts").execute()
    except Exception:
        # TODO: log error once structured logging is centralized.
        pass


def extract_usage_tokens(response_obj: Any) -> Tuple[Optional[int], Optional[int]]:
    """Extract (input_tokens, output_tokens) from an OpenAI response payload."""
    candidates: List[Any] = []
    direct_usage = getattr(response_obj, "usage", None)
    if direct_usage is not None:
        candidates.append(direct_usage)
    response_dict = _maybe_to_dict(response_obj)
    if response_dict:
        if response_dict.get("usage") is not None:
            candidates.append(response_dict.get("usage"))
        outputs = response_dict.get("output") or response_dict.get("outputs")
        if isinstance(outputs, list):
            for item in outputs:
                if isinstance(item, dict) and item.get("usage") is not None:
                    candidates.append(item.get("usage"))
    output_seq = getattr(response_obj, "output", None) or getattr(response_obj, "outputs", None)
    if isinstance(output_seq, list):
        candidates.extend(output_seq)

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None

    preferred_input_keys = (
        "input_tokens",
        "cached_input_tokens",
        "prompt_tokens",
        "inputTokens",
        "promptTokens",
    )
    preferred_output_keys = (
        "output_tokens",
        "completion_tokens",
        "outputTokens",
        "completionTokens",
    )

    for cand in candidates:
        container = cand
        container_dict = _maybe_to_dict(container)
        if container_dict is not None:
            container = container_dict
        if isinstance(container, dict):
            if input_tokens is None:
                for key in preferred_input_keys:
                    val = container.get(key)
                    coerced = _coerce_int(val)
                    if coerced is not None:
                        input_tokens = coerced
                        break
            if output_tokens is None:
                for key in preferred_output_keys:
                    val = container.get(key)
                    coerced = _coerce_int(val)
                    if coerced is not None:
                        output_tokens = coerced
                        break
        else:
            if input_tokens is None:
                for key in preferred_input_keys:
                    val = getattr(container, key, None)
                    coerced = _coerce_int(val)
                    if coerced is not None:
                        input_tokens = coerced
                        break
            if output_tokens is None:
                for key in preferred_output_keys:
                    val = getattr(container, key, None)
                    coerced = _coerce_int(val)
                    if coerced is not None:
                        output_tokens = coerced
                        break
        if input_tokens is not None and output_tokens is not None:
            break

    return input_tokens, output_tokens
