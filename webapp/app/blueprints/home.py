# Home page blueprint

from __future__ import annotations

from typing import Any, Optional

from flask import Blueprint, jsonify, render_template, request, g, session, current_app, abort

from ..auth_utils import require_owner_and_processor, require_supabase_user
from ..services import processor_info, db as db_service
from ..services.normalization import normalize_string, normalize_boolean
from ..utils import get_error_message
from ..utils.csrf import validate_csrf_token

bp = Blueprint("home", __name__)


@bp.before_request
def check_csrf():
    """
    CSRF protection for state-changing methods using Global CSRF utility.
    Checks X-CSRF-Token header.
    """
    if request.method not in {"GET", "HEAD", "OPTIONS", "TRACE"}:
        token = request.headers.get("X-CSRF-Token")
        if not validate_csrf_token(token):
            abort(403, "CSRF check failed")








def _clear_active_processor():
    if "active_processor" in session:
        session.pop("active_processor", None)
        session.modified = True


def _normalize_processor(row):
    data = dict(row or {})
    processor_id = normalize_string(data.get("processor_id") or data.get("id"))
    if not processor_id:
        return {}
    return {
        "id": processor_id,
        "owner_id": normalize_string(data.get("owner_id")) or None,
        "title": normalize_string(data.get("title") or "Processor") or "Processor",
        "description": normalize_string(data.get("description")),
        "company_name": normalize_string(data.get("company_name")),
        "company_tax_id": normalize_string(data.get("company_tax_id")),
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
        "last_invoice_at": data.get("last_invoice_at"),
        "archivo": normalize_boolean(data.get("archivo")) is True,
    }


def _store_active_processor(data):
    norm = _normalize_processor(data)
    if not norm:
        return None
        
    session["active_processor"] = norm
    session.modified = True
    return norm


def _active_processor_id():
    active = session.get("active_processor") or {}
    if not isinstance(active, dict):
        return None
    pid = normalize_string(active.get("id") or active.get("processor_id"))
    return pid or None





@bp.get("/")
@require_supabase_user
def index():
    owner_id = getattr(g, "supabase_owner_id", None)
    rows = processor_info.list_for_owner(owner_id, archivo=False)
    
    # Bulk fetch last invoice timestamps (O(1) query instead of O(N))
    processors = []
    pids = []
    for row in rows:
         norm = _normalize_processor(row)
         if norm:
             processors.append(norm)
             pids.append(norm["id"])
             
    if pids and owner_id:
        timestamps = db_service.fetch_last_invoice_bulk(pids, owner_id=owner_id)
        for p in processors:
            p["last_invoice_at"] = timestamps.get(p["id"])

    return render_template(
        "home.html",
        processors=processors,
        title="Home",
        menu_active="home",
        active_processor_id=_active_processor_id(),
    )


@bp.get("/api/processors")
@require_supabase_user
def api_list_processors():
    owner_id = getattr(g, "supabase_owner_id", None)
    archivo_param = request.args.get("archivo")
    archivo_filter = None
    
    if archivo_param is not None:
        val_str = str(archivo_param).strip().lower()
        if val_str in {"all", "todos"}:
            archivo_filter = None
        else:
            archivo_filter = normalize_boolean(val_str)
            
    rows = processor_info.list_for_owner(owner_id, archivo=archivo_filter) if owner_id else []
    
    processors = []
    pids = []
    for row in rows:
        norm = _normalize_processor(row)
        if norm:
            processors.append(norm)
            pids.append(norm["id"])
            
    if pids and owner_id:
        timestamps = db_service.fetch_last_invoice_bulk(pids, owner_id=owner_id)
        for p in processors:
            p["last_invoice_at"] = timestamps.get(p["id"])
            
    return jsonify({"processors": processors, "active_processor_id": _active_processor_id()})


@bp.post("/api/processors")
@require_supabase_user
def api_create_processor():
    owner_id = getattr(g, "supabase_owner_id", None)
    if not owner_id:
        return jsonify({"ok": False, "error": get_error_message('authentication_required')}), 400
        
    data = request.get_json(silent=True) or request.form or {}
    
    # Validated field priority: 'title'
    title = normalize_string(data.get("title"))
    description = normalize_string(data.get("description") or data.get("desc"))
    company_name = normalize_string(data.get("company_name"))
    company_tax_id = normalize_string(data.get("company_tax_id"))
    company_identities = data.get("company_identities")
    if not isinstance(company_identities, list):
         company_identities = None
    
    try:
        payload = processor_info.create_processor(
            owner_id=owner_id,
            title=title,
            description=description,
            company_name=company_name,
            company_tax_id=company_tax_id,
            company_identities=company_identities,
        )
    except ValueError as exc:
        current_app.logger.error(f"Validation error while creating processor: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400
    except RuntimeError as exc:
        current_app.logger.error(f"Unexpected error creating processor: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 500
        
    norm = _normalize_processor(payload)
    if norm:
        # New processor has no invoices yet, no need to hydrate
        _store_active_processor(norm)
    return jsonify({"ok": True, "processor": norm or payload, "active_processor_id": _active_processor_id()})


@bp.post("/api/processors/<processor_id>")
@require_owner_and_processor
def save_processor(processor_id: str):
    data = request.get_json(silent=True) or request.form or {}
    owner_id = getattr(g, "supabase_owner_id", None)
    
    # Consistent with create logic: 'title' required
    title = normalize_string(data.get("title"))
    description = normalize_string(data.get("description") or data.get("desc"))
    company_name = normalize_string(data.get("company_name"))
    company_tax_id = normalize_string(data.get("company_tax_id"))
    company_identities = data.get("company_identities")
    if not isinstance(company_identities, list):
         company_identities = None
    
    if not title:
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400
        
    # Security check: Ensure processor exists before upserting to prevent arbitrary ID creation
    current = processor_info.get_one(processor_id, owner_id=owner_id)
    if not current:
        return jsonify({"ok": False, "error": get_error_message('processor_not_found')}), 404
        
    try:
        payload = processor_info.upsert(
            processor_id,
            owner_id=owner_id,
            title=title,
            description=description,
            company_name=company_name,
            company_tax_id=company_tax_id,
            company_identities=company_identities,
        )
    except ValueError as exc:
        current_app.logger.error(f"Validation error while saving processor: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('processor_not_found')}), 400
    except RuntimeError as exc:
        current_app.logger.error(f"Unexpected error saving processor: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 500
        
    norm = _normalize_processor(payload)
    if norm:
        # Hydrate for correctness in response
        last_at = db_service.fetch_last_invoice_timestamp(owner_id=owner_id, processor_id=processor_id)
        norm["last_invoice_at"] = last_at
        
    active_id = _active_processor_id()
    if norm and active_id and norm.get("id") == active_id:
        _store_active_processor(norm)
        
    return jsonify({"ok": True, "processor": norm or payload, "active_processor_id": _active_processor_id()})


@bp.post("/api/processors/<processor_id>/select")
@require_owner_and_processor
def api_select_processor(processor_id: str):
    owner_id = getattr(g, "supabase_owner_id", None)
    if not owner_id:
        return jsonify({"ok": False, "error": get_error_message('authentication_required')}), 400
        
    info = processor_info.get_one(processor_id, owner_id=owner_id)
    if not info:
        return jsonify({"ok": False, "error": get_error_message('processor_not_found')}), 404
        
    norm = _normalize_processor(info)
    # Hydrate single processor for selection
    last_at = db_service.fetch_last_invoice_timestamp(owner_id=owner_id, processor_id=processor_id)
    norm["last_invoice_at"] = last_at
    if norm.get("archivo"):
        return jsonify({"ok": False, "error": get_error_message('processor_archived')}), 400
        
    _store_active_processor(norm)
    return jsonify({"ok": True, "processor": norm, "active_processor_id": _active_processor_id()})


@bp.post("/api/processors/<processor_id>/archive")
@require_owner_and_processor
def api_archive_processor(processor_id: str):
    return _set_archive_status(processor_id, True)


@bp.post("/api/processors/<processor_id>/unarchive")
@require_owner_and_processor
def api_unarchive_processor(processor_id: str):
    return _set_archive_status(processor_id, False)


def _set_archive_status(processor_id: str, status: bool):
    owner_id = getattr(g, "supabase_owner_id", None)
    try:
        payload = processor_info.set_archivo(processor_id, owner_id=owner_id, archivo=status)
    except ValueError as exc:
        current_app.logger.error(f"Validation error while setting archive status: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('processor_not_found')}), 400
    except RuntimeError as exc:
        current_app.logger.error(f"Unexpected error setting archive status: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 500
        
    norm = _normalize_processor(payload)
    if norm:
         # Hydrate single processor
        last_at = db_service.fetch_last_invoice_timestamp(owner_id=owner_id, processor_id=processor_id)
        norm["last_invoice_at"] = last_at
        
    active_id = _active_processor_id()
    if norm and active_id and norm.get("id") == active_id:
        if status: # if archiving
            _clear_active_processor()
        # if unarchiving, we don't automatically select it, so no action needed
        
    return jsonify({"ok": True, "processor": norm or payload, "active_processor_id": _active_processor_id()})

    return jsonify({"ok": True, "processor": norm or payload, "active_processor_id": _active_processor_id()})


@bp.get("/api/processors/<processor_id>/identities")
@require_owner_and_processor
def api_get_processor_identities(processor_id: str):
    owner_id = getattr(g, "supabase_owner_id", None)
    identities = processor_info.get_processor_identities(processor_id, owner_id=owner_id)
    return jsonify({"ok": True, "identities": identities})

