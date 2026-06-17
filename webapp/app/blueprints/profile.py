from __future__ import annotations

import calendar
import json
from datetime import date, datetime
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any, Dict, List, Tuple

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..auth_utils import current_supabase_user, require_supabase_user, extract_bearer_token
from ..services import profiles as profiles_service
from ..services import subscription_plans as subscription_service
from ..services import suggestions as suggestions_service
from ..services.i18n import get_language_label, get_translations, normalize_language, translate
from ..services.db import supabase_client
from supabase import create_client
from ..utils.csrf import validate_csrf_token

bp = Blueprint("profile", __name__, url_prefix="/profile")

_MIN_PASSWORD_LENGTH = 8


def _load_profile(owner_id: str | None) -> Dict[str, Any]:
    if not owner_id:
        return {}
    cached = getattr(g, "cached_profile", None)
    if isinstance(cached, dict) and (cached.get("id") == owner_id or not cached.get("id")):
        return cached
    profile = profiles_service.get_profile(owner_id) or {}
    g.cached_profile = profile
    lang = normalize_language(profile.get("language"))
    if lang and session.get("profile_language") != lang:
        session["profile_language"] = lang
        session.modified = True
    return profile


def _safe_redirect_target(target: str | None) -> str:
    if target and isinstance(target, str):
        # Prevent open redirects via "//" (protocol-relative URLs)
        if target.startswith("/") and not target.startswith("//") and "\\" not in target:
            return target
        if target.startswith(request.host_url):
            return "/" + target.replace(request.host_url, "", 1)
    return url_for("profile.account")


def _language_response(ok: bool, message: str | None, *, language: str | None = None, status: int = 200, redirect_to: str | None = None):
    if request.is_json:
        payload = {"ok": ok}
        if language:
            payload["language"] = language
        if message:
            payload["message"] = message
        return jsonify(payload), status
    target = _safe_redirect_target(redirect_to or request.referrer)
    return redirect(target)


@bp.route("/language", methods=["POST"])
def change_language():
    payload = request.get_json(silent=True) if request.is_json else request.form
    payload = payload or {}
    csrf_token = payload.get("csrf_token") or request.headers.get("X-CSRF-Token")
    current_lang = getattr(g, "current_language", "es")
    if not validate_csrf_token(csrf_token):
        message = translate(current_lang, "errors.validation_error", default="Invalid request")
        if not request.is_json:
            flash(message, "error")
        return _language_response(False, message, status=400)

    requested_lang = payload.get("language") or payload.get("lang")
    new_language = normalize_language(requested_lang)
    if not new_language:
        message = translate(current_lang, "language.change_error", default="Error changing language")
        if not request.is_json:
            flash(message, "error")
        return _language_response(False, message, status=400)

    # Try to get authenticated user, but allow unauthenticated users to change language
    user = current_supabase_user(force=False) or {}
    owner_id = user.get("id") or getattr(g, "supabase_owner_id", None)

    # If user is authenticated, update database preference
    if owner_id:
        if not profiles_service.update_language(owner_id, new_language):
            message = translate(current_lang, "language.change_error", default="Error changing language")
            if not request.is_json:
                flash(message, "error")
            return _language_response(False, message, status=500)

    # Update session for both authenticated and unauthenticated users
    session["profile_language"] = new_language
    session["preferred_language"] = new_language
    session.modified = True
    g.current_language = new_language
    g.current_language_label = get_language_label(new_language)
    g.language_cookie_to_set = new_language
    cached = getattr(g, "cached_profile", None)
    if isinstance(cached, dict):
        cached["language"] = new_language
    success_message = translate(new_language, "language.changed", default="Language updated successfully")
    if not request.is_json:
        flash(success_message, "success")
    next_target = payload.get("next") or request.referrer
    return _language_response(True, success_message, language=new_language, redirect_to=next_target)


@bp.route("/account", methods=["GET", "POST"])
@require_supabase_user
def account():
    user = current_supabase_user(force=False) or {}
    owner_id = user.get("id") or getattr(g, "supabase_owner_id", None)
    profile = _load_profile(owner_id)
    language = getattr(g, "current_language", "es")
    translations = get_translations(language)
    account_strings = translations.get("account", {})
    common_strings = translations.get("common", {})
    errors_section = translations.get("errors", {})
    subscription_strings = translations.get("subscription", {})

    change_errors: List[str] = []
    recover_error: str | None = None
    status_code = 200

    if request.method == "POST":
        if not validate_csrf_token(request.form.get("csrf_token")):
            flash(
                account_strings.get("csrf_failed") or errors_section.get("validation_error", "Invalid request"),
                "error",
            )
            return redirect(url_for("profile.account"))

        action = (request.form.get("action") or "").strip()
        if action == "change_password":
            success, change_errors = _handle_password_change(user, account_strings)
            if success:
                # Clear session and redirect to login after password change
                session.clear()
                # Store success message in URL parameter since we're logging out
                response = redirect(url_for("auth.login", _external=False, password_changed="1"))
                # Clear the Supabase auth cookie
                response.set_cookie("sb-access-token", "", max_age=0, path="/", samesite="Lax")
                return response
            status_code = 400
        elif action == "recover_password":
            success, recover_error = _handle_password_reset(user, account_strings)
            if success:
                flash(account_strings.get("password_reset_sent", "We sent you a recovery email"), "success")
                return redirect(url_for("profile.account"))
            status_code = 400
        else:
            abort(400)

    plan_name: str | None = None
    plan_id = (profile.get("subscription_plan_id") or "").strip() if isinstance(profile, dict) else None
    if plan_id:
        plan = subscription_service.get_subscription_plan(plan_id)
        if isinstance(plan, dict):
            plan_name = subscription_service.localized_plan_name(plan, strings=subscription_strings)
    if not plan_name:
        plan_name = subscription_service.localized_plan_name({"name": "free"}, strings=subscription_strings)
    if not plan_name:
        plan_name = account_strings.get("free_plan_label", "Free")

    context = {
        "menu_active": "profile",
        "title": account_strings.get("title", "Perfil"),
        "account_strings": account_strings,
        "common_strings": common_strings,
        "profile_email": user.get("email"),
        "language_code": language,
        "language_label": get_language_label(language),
        "plan_name": plan_name,
        "profile_data": profile,
        "change_errors": change_errors,
        "recover_error": recover_error,
        "min_password_length": _MIN_PASSWORD_LENGTH,
    }
    return render_template("profile/account.html", **context), status_code


@bp.route("/subscription", methods=["GET"])
@require_supabase_user
def subscription():
    user = current_supabase_user(force=False) or {}
    owner_id = user.get("id") or getattr(g, "supabase_owner_id", None)
    profile = _load_profile(owner_id)
    language = getattr(g, "current_language", "es")

    translations = get_translations(language)
    subscription_strings = translations.get("subscription", {})
    common_strings = translations.get("common", {})
    stripe_strings = translations.get("stripe", {})

    plans = subscription_service.list_subscription_plans()
    current_app.logger.info(f"[SUBSCRIPTION] Loaded {len(plans)} plans for user {owner_id}")
    if not plans:
        current_app.logger.error("[SUBSCRIPTION] No subscription plans found in database!")
    current_plan_id = _safe_str((profile or {}).get("subscription_plan_id"))
    current_plan = _find_current_plan(plans, current_plan_id)
    if not current_plan and current_plan_id:
        current_plan = subscription_service.get_subscription_plan(current_plan_id)
    if not current_plan and plans:
        current_plan = plans[0]

    # Get scheduled plan info (for downgrades)
    scheduled_plan_id = _safe_str((profile or {}).get("scheduled_plan_id"))
    scheduled_plan = None
    scheduled_plan_info = None
    next_billing_date = None

    if scheduled_plan_id:
        scheduled_plan = subscription_service.get_subscription_plan(scheduled_plan_id)
        if scheduled_plan:
            scheduled_plan_info = {
                "id": scheduled_plan.get("id"),
                "name": scheduled_plan.get("name"),
                "price": scheduled_plan.get("price", 0),
            }

    # Get next billing date from Stripe if available
    stripe_subscription_id = _safe_str((profile or {}).get("stripe_subscription_id"))
    if stripe_subscription_id:
        try:
            from ..services import stripe_service
            stripe_service.initialize_stripe()
            subscription = stripe_service.stripe.Subscription.retrieve(stripe_subscription_id)
            next_billing_timestamp = subscription.get("current_period_end")
            if next_billing_timestamp:
                next_billing_date = datetime.fromtimestamp(next_billing_timestamp).strftime("%d/%m/%Y")
        except Exception as e:
            current_app.logger.warning(f"Could not retrieve Stripe subscription: {e}")

    currency_code = (current_app.config.get("SUBSCRIPTION_CURRENCY") or "EUR").upper()
    plan_rows = _serialize_plans(plans, current_plan_id, currency_code, subscription_strings, scheduled_plan_id)
    current_plan_summary = _build_current_plan_summary(current_plan, currency_code, subscription_strings)
    usage_summary = _build_usage_summary(profile, current_plan, subscription_strings, language)
    usage_history = _build_usage_history(profile, language)

    plans_error = len(plans) == 0
    stripe_checkout_enabled = bool(
        current_app.config.get("STRIPE_SECRET_KEY") and current_app.config.get("STRIPE_PUBLISHABLE_KEY")
    )

    context = {
        "menu_active": "profile",
        "title": subscription_strings.get("title", "Subscription"),
        "subscription_strings": subscription_strings,
        "common_strings": common_strings,
        "stripe_strings": stripe_strings,
        "plan_rows": plan_rows,
        "plans_error": plans_error,
        "current_plan": current_plan_summary,
        "usage": usage_summary,
        "usage_history": usage_history,
        "plans_anchor_id": "available-plans",
        "stripe_checkout_enabled": stripe_checkout_enabled,
        "currency_code": currency_code,
        "scheduled_plan": scheduled_plan_info,
        "next_billing_date": next_billing_date,
    }
    return render_template("profile/subscription.html", **context)


@bp.route("/feedback", methods=["GET", "POST"])
@require_supabase_user
def feedback():
    user = current_supabase_user(force=False) or {}
    owner_id = user.get("id") or getattr(g, "supabase_owner_id", None)
    profile = _load_profile(owner_id)
    language = getattr(g, "current_language", "es")

    translations = get_translations(language)
    feedback_strings = translations.get("feedback", {})
    common_strings = translations.get("common", {})
    errors_strings = translations.get("errors", {})

    form_errors: List[str] = []
    form_value = ""

    if request.method == "POST":
        if not validate_csrf_token(request.form.get("csrf_token")):
            flash(
                errors_strings.get("validation_error") or "Invalid request",
                "error",
            )
            return redirect(url_for("profile.feedback"))

        form_value = (request.form.get("suggestion") or "").strip()
        if not form_value:
            form_errors.append(feedback_strings.get("empty") or "Please write a suggestion before submitting.")
        elif len(form_value) > suggestions_service.MAX_SUGGESTION_LENGTH:
            form_errors.append(feedback_strings.get("too_long") or "Suggestion is too long.")

        if not form_errors:
            access_token = extract_bearer_token()
            created = suggestions_service.create_suggestion(owner_id, form_value, language, access_token)
            if created:
                flash(feedback_strings.get("success") or "Suggestion submitted successfully.", "success")
                return redirect(url_for("profile.feedback"))
            form_errors.append(feedback_strings.get("error") or "Error submitting suggestion. Please try again.")

    history = _build_feedback_history(owner_id, language, feedback_strings)

    context = {
        "menu_active": "profile",
        "title": feedback_strings.get("title", "Suggestion box"),
        "feedback_strings": feedback_strings,
        "common_strings": common_strings,
        "history": history,
        "form_value": form_value or "",
        "form_errors": form_errors,
        "max_length": suggestions_service.MAX_SUGGESTION_LENGTH,
    }
    return render_template("profile/feedback.html", **context), (400 if form_errors else 200)


def _handle_password_change(user: Dict, strings: Dict[str, str]) -> Tuple[bool, List[str]]:
    errors: List[str] = []
    email = (user or {}).get("email")
    user_id = (user or {}).get("id")
    if not email or not user_id:
        errors.append(strings.get("email_unavailable", "Email not available"))
        return False, errors

    current_password = (request.form.get("current_password") or "").strip()
    new_password = (request.form.get("new_password") or "").strip()
    confirm_password = (request.form.get("confirm_password") or "").strip()

    if not current_password or not new_password or not confirm_password:
        errors.append(strings.get("password_required", "All password fields are required"))
    if new_password and len(new_password) < _MIN_PASSWORD_LENGTH:
        errors.append(
            strings.get("password_too_short", "Password must be at least 8 characters long")
        )
    if new_password and confirm_password and new_password != confirm_password:
        errors.append(strings.get("passwords_must_match", "Passwords must match"))
    if errors:
        return False, errors

    try:
        # CRITICAL: Use a new client instance to avoid polluting the global client's session
        # with this user's sensitive credentials during the check.
        # Global client reuse here causes a race condition where other users might be
        # momentarily authenticated as this user.
        url = current_app.config.get("SUPABASE_URL", "")
        key = current_app.config.get("SUPABASE_KEY", "")
        local_sb = create_client(url, key)
        
        response = local_sb.auth.sign_in_with_password({"email": email, "password": current_password})
        if not getattr(response, "user", None):
            errors.append(strings.get("current_password_invalid", "Invalid current password"))
            return False, errors
    except Exception:
        errors.append(strings.get("current_password_invalid", "Invalid current password"))
        return False, errors

    try:
        # Use the regular user API (via global client/admin if needed, or just the validated session)
        # to update. Actually, we should probably continue using the fresh authenticated local_sb
        # to ensure we are updating the correct user's password, but the original code used 'sb'.
        # However, `update_user` on the global client might not work if it relies on the session we avoided setting.
        # But `sb` in the original code is the global one.
        # The safest bet for "update self" is to use the client we just signed in with.
        
        local_sb.auth.update_user({"password": new_password})
        
        # Explicitly sign out the local client to be safe, though it's garbage collected.
        local_sb.auth.sign_out()
    except Exception:
        current_app.logger.exception("Error updating password via Supabase")
        errors.append(strings.get("password_change_error", "Error changing password"))
        return False, errors

    return True, []


def _handle_password_reset(user: Dict, strings: Dict[str, str]) -> Tuple[bool, str | None]:
    email = (user or {}).get("email")
    if not email:
        return False, strings.get("email_unavailable", "Email not available")
    redirect_url = url_for("auth.login", _external=True)
    sb = supabase_client()
    try:
        sb.auth.reset_password_for_email(email, options={"redirect_to": redirect_url})
    except Exception:
        current_app.logger.exception("Error sending password reset email")
        return False, strings.get("password_change_error", "Error changing password")
    return True, None


def _safe_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _plan_display_name(plan: Dict[str, Any] | None, strings: Dict[str, Any]) -> str:
    return subscription_service.localized_plan_name(plan, strings=strings)


def _plan_limit(plan: Dict[str, Any] | None) -> int | None:
    if not isinstance(plan, dict):
        return None
    value = plan.get("invoices_per_month")
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return None
    return limit if limit > 0 else None


def _currency_symbol(code: str | None) -> str:
    normalized = (code or "EUR").upper()
    mapping = {"EUR": "€", "USD": "$", "GBP": "£"}
    return mapping.get(normalized, normalized or "€")


def _format_price_amount(amount: Any, currency: str) -> str:
    if amount in (None, "", "null"):
        return "—"
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        return str(amount)
    formatted = f"{value:,.2f}"
    symbol = _currency_symbol(currency)
    if len(symbol) == 1:
        return f"{symbol}{formatted}"
    return f"{formatted} {symbol}"


def _limit_label(limit: int | None, strings: Dict[str, Any]) -> str:
    if limit is None:
        return strings.get("unlimited_label") or strings.get("unlimited") or "Unlimited"
    suffix = strings.get("invoices_per_month", "Facturas/mes")
    return f"{limit} {suffix}"


def _cost_per_invoice_label(amount: Any, limit: int | None, currency: str) -> str:
    if limit is None or not limit:
        return "—"
    try:
        total = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        return "—"
    try:
        unit_cost = total / Decimal(limit)
    except DivisionByZero:
        return "—"
    return _format_price_amount(unit_cost, currency)


def _serialize_plans(
    plans: List[Dict[str, Any]],
    current_plan_id: str,
    currency: str,
    strings: Dict[str, Any],
    scheduled_plan_id: str | None = None,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        plan_id = _safe_str(plan.get("id"))
        plan_name = _safe_str(plan.get("name")).lower()
        limit = _plan_limit(plan)

        # Special handling for Custom plan
        is_custom = plan_name == "custom"

        rows.append(
            {
                "id": plan_id,
                "name": _plan_display_name(plan, strings),
                "price_label": "—" if is_custom else _format_price_amount(plan.get("price"), currency),
                "limit": None if is_custom else limit,
                "limit_label": "—" if is_custom else _limit_label(limit, strings),
                "cost_per_invoice_label": "—" if is_custom else _cost_per_invoice_label(plan.get("price"), limit, currency),
                "is_current": bool(plan_id and current_plan_id and plan_id == current_plan_id),
                "is_scheduled": bool(plan_id and scheduled_plan_id and plan_id == scheduled_plan_id),
                "is_custom": is_custom,
                "stripe_price_id": _safe_str(plan.get("stripe_price_id")),
            }
        )
    return rows


def _build_current_plan_summary(plan: Dict[str, Any] | None, currency: str, strings: Dict[str, Any]) -> Dict[str, Any]:
    limit = _plan_limit(plan)
    return {
        "id": _safe_str((plan or {}).get("id")),
        "name": _plan_display_name(plan, strings),
        "price_label": _format_price_amount((plan or {}).get("price"), currency),
        "limit_label": _limit_label(limit, strings),
    }


def _find_current_plan(plans: List[Dict[str, Any]], plan_id: str) -> Dict[str, Any] | None:
    if not plan_id:
        return None
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        if _safe_str(plan.get("id")) == plan_id:
            return plan
    return None


def _safe_int(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value.strip()))
        except (ValueError, TypeError):
            return 0
    return 0


def _calculate_period_end_date(period_start: Any) -> str:
    """Calculate the billing period end date (current_month_period + 1 month) and format as dd/mm/yyyy"""
    if not period_start:
        return ""

    if isinstance(period_start, str):
        try:
            period_start = datetime.fromisoformat(period_start.strip()).date()
        except (ValueError, AttributeError):
            return ""
    elif isinstance(period_start, datetime):
        period_start = period_start.date()
    elif not isinstance(period_start, date):
        return ""

    # Add 1 month to current_month_period
    # Handle month overflow (e.g., December -> January next year)
    year = period_start.year
    month = period_start.month + 1
    day = period_start.day

    if month > 12:
        month = 1
        year += 1

    # Handle day overflow (e.g., Jan 31 + 1 month = Feb 28/29)
    max_day_in_target_month = calendar.monthrange(year, month)[1]
    if day > max_day_in_target_month:
        day = max_day_in_target_month

    end_date = date(year, month, day)

    # Format as dd/mm/yyyy
    return end_date.strftime("%d/%m/%Y")


def _build_usage_summary(
    profile: Dict[str, Any],
    plan: Dict[str, Any] | None,
    strings: Dict[str, Any],
    language: str,
) -> Dict[str, Any]:
    count = _safe_int((profile or {}).get("current_month_invoice_count"))
    limit = _plan_limit(plan)
    period_key = _normalize_period_key((profile or {}).get("current_month_period"))
    period_label = _history_label(period_key, language) if period_key else ""
    period_end_date = _calculate_period_end_date((profile or {}).get("current_month_period"))

    if not limit:
        label_template = strings.get("usage_unlimited", "Procesadas este mes: {count}")
        try:
            label = label_template.format(count=count)
        except Exception:
            label = label_template
        return {
            "count": count,
            "limit": None,
            "label": label,
            "status": "ok",
            "message": "",
            "bar_percentage": None,
            "is_unlimited": True,
            "period_label": period_label,
            "period_end_date": period_end_date,
        }

    ratio = count / max(limit, 1)
    percentage = min(100.0, max(0.0, ratio * 100))
    status = "ok"
    message = ""
    if ratio >= 1:
        # Red: at or exceeds 100%
        status = "limit"
        message = strings.get("usage_100_error", "")
    elif ratio >= 0.8:
        # Orange: between 80% and 100%
        status = "warn"
        message = strings.get("usage_80_warning", "")
    # Green: < 80% (default status = "ok")

    label_template = strings.get("usage_this_month", "Procesadas este mes: {count} / {limit}")
    try:
        label = label_template.format(count=count, limit=limit)
    except Exception:
        label = label_template

    return {
        "count": count,
        "limit": limit,
        "label": label,
        "status": status,
        "message": message,
        "bar_percentage": round(percentage, 2),
        "is_unlimited": False,
        "period_label": period_label,
        "period_end_date": period_end_date,
    }


def _build_usage_history(profile: Dict[str, Any], language: str) -> List[Dict[str, Any]]:
    history_map = _coerce_history_map((profile or {}).get("monthly_invoice_usage"))
    entries: List[Dict[str, Any]] = []
    for raw_period, count in history_map.items():
        period_key = _normalize_period_key(raw_period)
        if not period_key:
            continue
        entries.append(
            {
                "period": _history_label(period_key, language),
                "raw_period": period_key,
                "count": _safe_int(count),
                "is_current": False,
            }
        )
    entries.sort(key=lambda item: item["raw_period"], reverse=True)

    current_period = _normalize_period_key((profile or {}).get("current_month_period"))
    current_count = _safe_int((profile or {}).get("current_month_invoice_count"))
    if current_period:
        entries = [item for item in entries if item["raw_period"] != current_period]
        entries.insert(
            0,
            {
                "period": _history_label(current_period, language),
                "raw_period": current_period,
                "count": current_count,
                "is_current": True,
            },
        )

    return entries[:6]


def _coerce_history_map(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except Exception:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _normalize_period_key(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if len(text) >= 7:
            candidate = text[:7]
            if candidate.count("-") == 1:
                return candidate
        try:
            parsed = datetime.fromisoformat(text)
            return parsed.strftime("%Y-%m")
        except ValueError:
            return None
    return None


_MONTH_NAMES = {
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
}


def _history_label(period_key: str | None, language: str) -> str:
    if not period_key:
        return ""
    lang = (language or "es").split("-")[0].lower()
    month_names = _MONTH_NAMES.get(lang) or _MONTH_NAMES["en"]
    try:
        parsed = datetime.strptime(f"{period_key}-01", "%Y-%m-%d")
        name = month_names[parsed.month - 1]
        if lang == "es":
            name = name.capitalize()
        return f"{name} {parsed.year}"
    except ValueError:
        return period_key


def _format_feedback_timestamp(value: Any, language: str) -> str:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return ""
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return text
    else:
        return ""

    if dt.tzinfo:
        dt = dt.astimezone().replace(tzinfo=None)
    locale = (language or "es").split("-")[0].lower()
    try:
        if locale == "es":
            return dt.strftime("%d/%m/%Y %H:%M")
        return dt.strftime("%b %d, %Y %H:%M")
    except Exception:
        return dt.isoformat(timespec="minutes")


def _build_feedback_history(user_id: str | None, language: str, strings: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries = suggestions_service.list_user_suggestions(user_id, limit=20)
    history: List[Dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        status_raw = _safe_str(entry.get("status")) or "received"
        status_key = status_raw.lower().replace(" ", "_")
        history.append(
            {
                "id": entry.get("id"),
                "text": entry.get("suggestion") or "",
                "status": status_key,
                "status_label": strings.get(f"status_{status_key}") or status_raw.title(),
                "created_label": _format_feedback_timestamp(entry.get("created_at"), language),
            }
        )
    return history
