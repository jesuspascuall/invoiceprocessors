from __future__ import annotations
from flask import Blueprint, jsonify, request, g, current_app
from app.services.i18n import translate
from app.auth_utils import current_supabase_user
from app.utils.csrf import validate_csrf_token
from typing import Optional

bp = Blueprint("mailbox", __name__, url_prefix="/mailbox")

def _current_language() -> str | None:
    try:
        return getattr(g, "current_language", None)
    except RuntimeError:
        return None

def _t(key: str, default: str | None = None, **params: object) -> str:
    return translate(_current_language(), key, default=default, **params)

def _bool_label(value: bool) -> str:
    key = "common.yes" if value else "common.no"
    fallback = "Yes" if value else "No"
    return _t(key, fallback)

def _ctx(mailbox_id: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
    owner = getattr(g, "supabase_owner_id", None)
    processor = mailbox_id or getattr(g, "supabase_processor_id", None)
    processor = str(processor).strip() if processor else None
    return owner, processor

def allowed_file(filename: str) -> bool:
    exts = current_app.config.get("ALLOWED_EXTENSIONS", set())
    return "." in filename and filename.rsplit(".", 1)[1].lower() in exts

def _coerce_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "si", "yes", "y"}
    return False

@bp.before_request
def ensure_supabase_context():
    current_supabase_user(force=True)
    view_args = request.view_args or {}
    processor_id = view_args.get("processor_id") or view_args.get("mailbox_id")
    if processor_id:
        g.supabase_processor_id = str(processor_id).strip()

    # CSRF validation for state-changing methods
    if request.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
        token = request.headers.get('X-CSRF-Token')
        if not validate_csrf_token(token):
            return jsonify({"error": "Invalid CSRF token"}), 403

@bp.route("/<mailbox_id>/mailbox-page.js")
def serve_mailbox_page_js(mailbox_id: str):
    """Serve the mailbox page JavaScript as a rendered template."""
    from flask import render_template, make_response
    owner, processor = _ctx(mailbox_id)
    if not owner or not processor:
        return "Not authorized", 403

    js_content = render_template("mailbox-page.js", mailbox_id=mailbox_id)
    response = make_response(js_content)
    response.headers["Content-Type"] = "application/javascript; charset=utf-8"
    response.headers["Cache-Control"] = "public, max-age=3600"  # Cache for 1 hour
    return response

# Import submodules to register routes
from . import imports, documents, fields, export, contacts, custom_fields
