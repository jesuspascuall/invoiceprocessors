from __future__ import annotations

import time
import secrets
import json
import threading
import math
from pathlib import Path
from copy import deepcopy
from datetime import datetime, timezone
from contextlib import nullcontext
from typing import List, Dict, Tuple, Any, Optional

from flask import (
    current_app,
    flash,
    jsonify,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.utils import secure_filename

from app.services.invoices import compute_validation, process_invoice
from app.services.db_exceptions import is_duplicate_error
# Note: process_invoice needed for Reprocess action
from app.services.contact_match import (
    refresh_contact_embeddings_for_invoice,
    retry_contact_match_for_invoice,
)
from app.services.processing_state import tracker as processing_tracker
from app.services.mailboxes import get_mailbox
from app.services.usage_tracker import can_process_invoice
from app.services import db as db_service
from app.utils import get_error_message, get_success_message

from . import bp, _ctx, _t, _coerce_bool, allowed_file

MAX_DRAWER_PERF_WINDOW_MS = 600_000.0  # 10 minutos
VALIDATION_JOBS: dict[str, dict[str, object]] = {}
VALIDATION_JOB_LOCK = threading.Lock()
VALIDATION_JOB_TTL = 600.0  # segundos

DUPLICATE_CHECK_JOBS: dict[str, dict[str, object]] = {}
DUPLICATE_CHECK_JOB_LOCK = threading.Lock()
DUPLICATE_CHECK_JOB_TTL = 600.0  # segundos

def _cleanup_validation_jobs(now: float | None = None) -> None:
    reference = time.time() if now is None else now
    with VALIDATION_JOB_LOCK:
        expired = [
            key
            for key, entry in VALIDATION_JOBS.items()
            if reference - float(entry.get("created_at", 0)) > VALIDATION_JOB_TTL
        ]
        for key in expired:
            VALIDATION_JOBS.pop(key, None)

def _register_validation_job(job_id: str, payload: dict[str, object]) -> None:
    with VALIDATION_JOB_LOCK:
        VALIDATION_JOBS[job_id] = payload

def _get_validation_job(job_id: str) -> dict[str, object] | None:
    _cleanup_validation_jobs()
    with VALIDATION_JOB_LOCK:
        job = VALIDATION_JOBS.get(job_id)
        return dict(job) if job else None

def _cleanup_duplicate_check_jobs(now: float | None = None) -> None:
    reference = time.time() if now is None else now
    with DUPLICATE_CHECK_JOB_LOCK:
        expired = [
            key
            for key, entry in DUPLICATE_CHECK_JOBS.items()
            if reference - float(entry.get("created_at", 0)) > DUPLICATE_CHECK_JOB_TTL
        ]
        for key in expired:
            DUPLICATE_CHECK_JOBS.pop(key, None)

def _register_duplicate_check_job(job_id: str, payload: dict[str, object]) -> None:
    with DUPLICATE_CHECK_JOB_LOCK:
        DUPLICATE_CHECK_JOBS[job_id] = payload

def _get_duplicate_check_job(job_id: str) -> dict[str, object] | None:
    _cleanup_duplicate_check_jobs()
    with DUPLICATE_CHECK_JOB_LOCK:
        job = DUPLICATE_CHECK_JOBS.get(job_id)
        return dict(job) if job else None

def _candidate_tokens(invoice_number: str) -> List[str]:
    s = (invoice_number or "").strip()
    if not s:
        return []
    toks = set()
    toks.add(s)
    toks.add(s.replace("/", "_").replace("\\", "_").replace(" ", "_"))
    toks.add(s.replace("/", "-").replace("\\", "-").replace(" ", "-"))
    toks.add("".join(ch for ch in s if ch.isalnum()))
    # Lowercase variants
    toks |= {t.lower() for t in list(toks)}
    return [t for t in toks if t]

def _find_pdf_for_invoice(invoice_number: str) -> Path | None:
    """Heuristic: find a PDF in UPLOAD_DIR whose filename contains the invoice number."""
    upload_dir = Path(current_app.config["UPLOAD_DIR"]) if current_app else Path("uploads")
    if not upload_dir.exists():
        return None
    tokens = _candidate_tokens(invoice_number)
    if not tokens:
        return None
    tokens_l = [t.lower() for t in tokens]
    # Prefer exact-ish matches first by scanning once and scoring
    best: tuple[int, Path] | None = None
    for p in upload_dir.glob("*.pdf"):
        name_l = p.name.lower()
        score = 0
        for t in tokens_l:
            if t and t in name_l:
                # longer token matches score higher
                score = max(score, len(t))
        if score > 0:
            if best is None or score > best[0]:
                best = (score, p)
    return best[1] if best else None


def _trigger_dynamics_export(
    invoice_id: int,
    processor_id: str,
    owner_id: str,
) -> None:
    """
    Trigger async export of a verified invoice to Dynamics 365 Business Central.

    This is called when an invoice is marked as verified. The export only proceeds
    if Dynamics integration is enabled for the processor.
    """
    try:
        from app.services.dynamics import get_dynamics_config
        from app.services.dynamics.tasks import export_invoice_to_dynamics_task

        # Check if Dynamics is configured and export is enabled
        config = get_dynamics_config(processor_id, owner_id)
        if not config:
            return
        if not config.get("enabled"):
            return
        if not config.get("invoice_export_enabled"):
            return

        # Queue the export task
        export_invoice_to_dynamics_task.delay(
            invoice_id=str(invoice_id),
            processor_id=processor_id,
            owner_id=owner_id,
            is_retry=False,
        )
    except ImportError:
        # Dynamics module not available
        pass
    except Exception:
        # Log but don't fail the verification
        pass


def _trigger_factusol_export(
    invoice_id: int,
    processor_id: str,
    owner_id: str,
) -> None:
    """
    Trigger async export of a verified invoice to Factusol Cloud.

    This is called when an invoice is marked as verified. The export only proceeds
    if Factusol integration is enabled for the processor.
    """
    try:
        from app.services.factusol import get_factusol_config
        from app.services.factusol.tasks import export_factura_task

        # Check if Factusol is configured and export is enabled
        config = get_factusol_config(processor_id, owner_id)
        if not config:
            return
        if not config.get("enabled"):
            return
        if not config.get("factura_export_enabled"):
            return

        # Queue the export task
        export_factura_task.delay(
            invoice_id=int(invoice_id),
            processor_id=processor_id,
            owner_id=owner_id,
            is_retry=False,
        )
    except ImportError:
        # Factusol module not available
        pass
    except Exception:
        # Log but don't fail the verification
        pass


def _fetch_invoice_payload(
    mailbox_id: str,
    invoice_id: int,
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> dict[str, object]:
    header = db_service.fetch_invoice_by_id(
        invoice_id,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    if not header:
        raise ValueError("invoice_not_found")
    invoice_no = (header.get("invoice_number") or "").strip()
    try:
        items = db_service.fetch_invoice_items(
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except Exception:
        items = []
    pdf_url: str | None = None
    try:
        pdf_path = header.get("pdf_path")
        if pdf_path:
            pdf_url = db_service.storage_signed_url(
                pdf_path,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        if not pdf_url and invoice_no and _find_pdf_for_invoice(invoice_no):
            pdf_url = url_for("mailbox.mailbox_document_pdf", mailbox_id=mailbox_id, invoice_id=invoice_id)
    except Exception:
        pdf_url = None

    # Include active custom/default fields for the drawer
    active_fields: list[dict[str, object]] = []
    try:
        active_fields = db_service.get_custom_fields(
            owner_id=owner_id,
            processor_id=processor_id,
            active_only=True,
            include_defaults=True,
        )
    except Exception:
        pass

    return {
        "invoice": header,
        "items": items,
        "pdf_url": pdf_url,
        "active_fields": active_fields,
    }

def _schedule_contact_rematch(
    header: Dict[str, Any],
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> None:
    invoice_id = (header or {}).get("id")
    contact_id = (header or {}).get("contact_id")
    if invoice_id in (None, "") or contact_id in (None, ""):
        return

    contact_payload = (header or {}).get("contact") or {}
    verified_flag = _coerce_bool(contact_payload.get("verified"))
    if verified_flag is None:
        verified_flag = _coerce_bool(header.get("contact_verified"))
    if verified_flag is True:
        return

    app_obj = current_app._get_current_object() if current_app else None
    
    # Needs has_request_context check? usually yes but here we are in request.
    # But for thread:
    
    def _run() -> None:
        ctx = app_obj.app_context() if app_obj else nullcontext()
        try:
            with ctx:
                retry_contact_match_for_invoice(
                    invoice_id,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
        except Exception:
            if app_obj:
                try:
                    app_obj.logger.exception(
                        "Error remachando contacto para invoice_id %s",
                        invoice_id,
                    )
                except Exception:
                    pass

    thread = threading.Thread(
        target=_run,
        name=f"contact-rematch-{invoice_id}",
        daemon=True,
    )
    thread.start()

def _schedule_contact_embedding_refresh(
    invoice: Dict[str, Any] | None,
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> None:
    if not invoice:
        return
    try:
        app = current_app._get_current_object()
    except RuntimeError:
        return
    payload = deepcopy(invoice)

    def _job() -> None:
        with app.app_context():
            try:
                refresh_contact_embeddings_for_invoice(
                    payload,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
            except Exception:  # pylint: disable=broad-except
                app.logger.exception(
                    "Failed to regenerate contact embeddings for invoice %s",
                    payload.get("invoice_number"),
                )

    try:
        threading.Thread(
            target=_job,
            name="contact-embedding-refresh",
            daemon=True,
        ).start()
    except Exception:  # pylint: disable=broad-except
        app.logger.exception(
            "Unable to launch async embedding refresh for invoice %s",
            payload.get("invoice_number"),
        )

def _coerce_perf_duration(value: object) -> float | None:
    if value is None:
        return None
    try:
        duration = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(duration) or duration < 0:
        return None
    capped = min(duration, MAX_DRAWER_PERF_WINDOW_MS)
    return round(capped, 2)

def _coerce_perf_string(value: object, *, limit: int = 64) -> str | None:
    if value is None:
        return None
    try:
        normalized = str(value).strip()
    except Exception:  # pylint: disable=broad-except
        return None
    if not normalized:
        return None
    if len(normalized) > limit:
        normalized = normalized[:limit]
    return normalized

def _coerce_perf_timestamp(value: object) -> int | None:
    if value is None:
        return None
    try:
        ts_value = int(float(value))
    except (TypeError, ValueError):
        return None
    if ts_value <= 0:
        return None
    return ts_value

def _normalize_perf_metric_entry(entry: dict[str, object]) -> dict[str, object] | None:
    drawer_to_form = _coerce_perf_duration(entry.get("drawer_to_form_ms"))
    if drawer_to_form is None:
        return None
    normalized: dict[str, object] = {
        "drawer_to_form_ms": drawer_to_form,
        "form_to_pdf_ms": _coerce_perf_duration(entry.get("form_to_pdf_ms")),
        "drawer_to_pdf_ms": _coerce_perf_duration(entry.get("drawer_to_pdf_ms")),
        "context": _coerce_perf_string(entry.get("context"), limit=32),
        "invoice_id": _coerce_perf_string(entry.get("invoice_id"), limit=64),
        "invoice_number": _coerce_perf_string(entry.get("invoice_number"), limit=64),
        "client_ts": _coerce_perf_timestamp(entry.get("ts")),
    }
    return normalized

@bp.get("/<mailbox_id>/documentos")
def mailbox_documentos(mailbox_id: str):
    per_page = 50
    try:
        fields = [
            "id", "id_user", "doc_name", "invoice_number", "issue_date", "due_date",
            "gross_worth", "contact", "contact_name", "verified", "pdf_path",
        ]
        owner_id, processor_id = _ctx(mailbox_id)
        records, total = db_service.fetch_verified_invoices_paginated(
            per_page,
            offset=0,
            fields=fields,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        has_more = total > len(records)
        if total == 0:
            flash(_t("documents.no_processed", "No documents processed yet."), "warn")
    except Exception as e:
        current_app.logger.error(f"Error al leer base de datos: {e}", exc_info=True)
        flash(get_error_message('database_error'), "error")
        records = []
        has_more = False
        total = 0

    return render_template(
        "mailbox.html",
        mailbox_id=mailbox_id,
        mailbox_name=get_mailbox(mailbox_id).get("name"),
        active_tab="documentos",
        resultados=None,
        allowed=sorted(current_app.config.get("ALLOWED_EXTENSIONS", [])),
        records=records,
        docs_total=total,
        docs_has_more=has_more,
        docs_page_size=per_page,
        title=_t("menu.documents", "Documents"),
    )

@bp.get("/<mailbox_id>/documentos/list.json")
def mailbox_documentos_list_json(mailbox_id: str):
    try:
        limit = int(request.args.get("limit", 50))
    except Exception:
        limit = 50
    if limit <= 0:
        limit = 50
    if limit > 500:
        limit = 500
    try:
        offset = int(request.args.get("offset", 0))
    except Exception:
        offset = 0
    if offset < 0:
        offset = 0
    fields = [
        "id", "id_user", "doc_name", "invoice_number", "issue_date", "due_date",
        "gross_worth", "contact", "contact_name", "verified", "pdf_path",
    ]
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        records, total = db_service.fetch_verified_invoices_paginated(
            limit,
            offset=offset,
            fields=fields,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        has_more = total > offset + len(records)
        next_offset = offset + len(records)
        return jsonify({
            "ok": True,
            "records": records,
            "total": total,
            "has_more": has_more,
            "next_offset": next_offset,
        })
    except Exception as e:
        current_app.logger.error(f"Error al cargar documentos: {e}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400

@bp.post("/<mailbox_id>/documentos/manual")
def mailbox_document_manual_create(mailbox_id: str):
    payload_raw = request.form.get("payload")
    if not payload_raw:
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400
    try:
        data = json.loads(payload_raw)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400

    invoice_data = dict(data.get("invoice") or {})
    invoice_number = (invoice_data.get("invoice_number") or "").strip()
    if not invoice_number:
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400

    owner_id, processor_id = _ctx(mailbox_id)

    contact_id_raw = data.get("contact_id")
    contact_id_int: Optional[int] = None
    if contact_id_raw not in (None, "", "null"):
        try:
            contact_id_int = int(contact_id_raw)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": get_error_message('database_error')}), 400

    duplicate_contact = contact_id_int if contact_id_int is not None else invoice_data.get("contact_id")
    # duplicate_type = (invoice_data.get("type_invoice") or "").strip()
    existing_invoice_id: Optional[Any] = None
    existing_invoice: dict[str, Any] | None = None
    if duplicate_contact not in (None, ""):
        existing_invoice_id = db_service.locate_invoice_id(
            invoice_number,
            duplicate_contact,
            owner_id=owner_id,
            processor_id=processor_id,
            verified_only=True,
        )
        if existing_invoice_id is not None:
            existing_invoice = db_service.fetch_invoice_by_id(
                existing_invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
            ) or {}
    if existing_invoice_id is not None:
        contact_payload = existing_invoice.get("contact") if existing_invoice else None
        contact_name = (
            (contact_payload or {}).get("name")
            or invoice_data.get("contact_name")
            or invoice_data.get("contact_full_name")
            or "-"
        )
        duplicate_number = (existing_invoice.get("invoice_number") if existing_invoice else invoice_number) or ""
        duplicate_number = str(duplicate_number).strip()
        error_message = (
            f'An invoice already exists with invoice number: "{duplicate_number}" '
            f'asociado a este "{contact_name}".'
        )
        return jsonify({
            "ok": False,
            "error": "invoice_exists",
            "message": error_message,
            "invoice_id": existing_invoice_id,
            "invoice_number": duplicate_number,
            "contact_name": contact_name,
        }), 409

    if not invoice_data.get("doc_name"):
        invoice_data["doc_name"] = invoice_number
    # Las facturas creadas manualmente se consideran verificadas de inmediato
    invoice_data["verified"] = True

    if contact_id_int is not None:
        invoice_data["contact_id"] = contact_id_int

    items_payload = data.get("items") or []
    pdf_file = request.files.get("pdf")
    pdf_bytes: bytes | None = None

    try:
        if pdf_file and pdf_file.filename:
            try:
                try:
                    pdf_file.stream.seek(0)
                except Exception:
                    pass
                pdf_bytes = pdf_file.read()
            except Exception as exc:
                current_app.logger.error(f"Error al leer PDF: {exc}", exc_info=True)
                return jsonify({"ok": False, "error": get_error_message('upload_failed')}), 400
            storage_path = db_service.storage_upload_invoice_pdf(
                pdf_bytes,
                invoice_number=invoice_number,
                preferred_name=pdf_file.filename,
                owner_id=owner_id,
                processor_id=processor_id,
            )
            invoice_data["pdf_path"] = storage_path

        inv_id = db_service.insert_invoice(
            invoice_data,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        if items_payload:
            prepared_items: list[dict[str, Any]] = []
            for item in items_payload:
                entry = dict(item or {})
                prepared_items.append(entry)
            if prepared_items and inv_id is not None:
                db_service.insert_invoice_items(
                    prepared_items,
                    invoice_id=inv_id,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )

        invoice = (
            db_service.fetch_invoice_by_id(
                inv_id,
                owner_id=owner_id,
                processor_id=processor_id,
            ) if inv_id is not None else {}
        ) or {}
        fetched_items = (
            db_service.fetch_invoice_items(
                inv_id,
                owner_id=owner_id,
                processor_id=processor_id,
            ) if inv_id is not None else []
        )
        contact = {}
        if invoice.get("contact_id") is not None:
            contact = db_service.fetch_contact_by_id(
                invoice.get("contact_id"),
                owner_id=owner_id,
                processor_id=processor_id,
            ) or {}
        pdf_url = None
        if invoice.get("pdf_path"):
            pdf_url = db_service.storage_signed_url(
                invoice["pdf_path"],
                owner_id=owner_id,
                processor_id=processor_id,
            )
        return jsonify({
            "ok": True,
            "invoice": invoice,
            "items": fetched_items,
            "contact": contact,
            "pdf_url": pdf_url,
        })
    except ValueError as exc:
        current_app.logger.error(f"Validation error: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": f"VAL_ERROR: {str(exc)}", "message": str(exc)}), 400
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.exception("Error creando factura manual en mailbox %s", mailbox_id)
        if is_duplicate_error(exc):
            return jsonify({
                "ok": False,
                "error": "invoice_exists",
                "message": get_error_message('invoice_exists', "This invoice is already registered for this contact.")
            }), 409
        return jsonify({"ok": False, "error": f"GEN_ERROR: {str(exc)}", "message": f"Global error: {str(exc)}"}), 500
    finally:
        if pdf_file and pdf_bytes is None:
            try:
                pdf_file.stream.seek(0)
            except Exception:
                pass

@bp.get("/<mailbox_id>/documentos/<int:invoice_id>/form.json")
def mailbox_document_form_json(mailbox_id: str, invoice_id: int):
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        payload = _fetch_invoice_payload(
            mailbox_id,
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except ValueError:
        return jsonify({"error": get_error_message('invoice_not_found')}), 404
    return jsonify(payload)

@bp.get("/<mailbox_id>/documentos/<int:invoice_id>/json")
def mailbox_document_detail_json(mailbox_id: str, invoice_id: int):
    """Return full invoice details (header + items) as JSON for the drawer UI."""
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        payload = _fetch_invoice_payload(
            mailbox_id,
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except ValueError:
        return jsonify({"error": get_error_message('invoice_not_found')}), 404
    header = payload.get("invoice") or {}
    include_raw = request.args.get("include") or request.args.get("fields") or ""
    include_tokens: set[str] = set()
    if include_raw:
        for part in include_raw.split(","):
            token = (part or "").strip().lower()
            if not token:
                continue
            if token in {"invoice", "header"}:
                include_tokens.add("invoice")
            elif token in {"items", "lines", "lineas"}:
                include_tokens.add("items")
            elif token in {"validation", "validations", "checks"}:
                include_tokens.add("validation")
            elif token in {"pdf", "pdf_url", "pdfurl"}:
                include_tokens.add("pdf")
    include_all = not include_tokens
    needs_items = include_all or "items" in include_tokens or "validation" in include_tokens
    needs_validation = include_all or "validation" in include_tokens
    needs_pdf = include_all or "pdf" in include_tokens

    items: list[dict[str, object]] = payload.get("items") if needs_items else []
    if not needs_items:
        items = []
    # Compute validation status for coloring in UI
    validation: dict[str, object] | None = None
    if needs_validation:
        try:
            validation = compute_validation(
                {
                    # Map DB 'vat' to 'total_vat' for consistency with extraction
                    **header,
                    "total_vat": header.get("total_vat", header.get("vat")),
                },
                items,
            )
        except Exception:
            validation = {"header": {}, "items": []}
    if validation:
        try:
            vh = dict(validation.get("header") or {})
            contact_id = header.get("contact_id")
            invoice_type = "purchase"
            if contact_id is not None:
                if invoice_type == "sale":
                    target_fields = ("buyer_name", "buyer_tax_id")
                else:
                    target_fields = ("seller_name", "seller_tax_id")
                for k in target_fields:
                    if vh.get(k) != "fail":
                        vh[k] = "ok"
            validation["header"] = vh
        except Exception:
            pass
    pdf_url: str | None = payload.get("pdf_url") if needs_pdf else None

    should_schedule_rematch = include_all or "validation" in include_tokens
    if should_schedule_rematch:
        try:
            _schedule_contact_rematch(
                header,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception:  # pylint: disable=broad-except
            current_app.logger.debug(
                "Fallo programando rematch de contacto para invoice_id %s",
                invoice_id,
                exc_info=True,
            )

    response_payload: dict[str, object] = {"invoice": header}
    if include_all or "items" in include_tokens:
        response_payload["items"] = items
    if validation is not None:
        response_payload["validation"] = validation
    if needs_pdf:
        response_payload["pdf_url"] = pdf_url

    # Include active custom/default fields for the drawer
    try:
        active_fields = db_service.get_custom_fields(
            owner_id=owner_id,
            processor_id=processor_id,
            active_only=True,
            include_defaults=True,
        )
        response_payload["active_fields"] = active_fields
    except Exception:
        response_payload["active_fields"] = []

    return jsonify(response_payload)

def _run_validation_job(job_id: str, mailbox_id: str, invoice: dict[str, Any], items: list[dict[str, Any]]) -> None:
    try:
        validation = compute_validation(
            {
                **invoice,
                "total_vat": invoice.get("total_vat", invoice.get("vat")),
            },
            items,
        )
    except Exception as exc:
        with VALIDATION_JOB_LOCK:
            entry = VALIDATION_JOBS.get(job_id)
            if entry is not None:
                entry["status"] = "error"
                entry["error"] = str(exc)
        return
    with VALIDATION_JOB_LOCK:
        entry = VALIDATION_JOBS.get(job_id)
        if entry is not None:
            entry["status"] = "ready"
            entry["validation"] = validation

def _start_validation_job(
    mailbox_id: str,
    invoice_id: int,
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> str:
    payload = _fetch_invoice_payload(
        mailbox_id,
        invoice_id,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    job_id = secrets.token_urlsafe(12)
    job_entry: dict[str, object] = {
        "created_at": time.time(),
        "invoice_id": invoice_id,
        "owner_id": owner_id,
        "processor_id": processor_id,
        "status": "pending",
    }
    _register_validation_job(job_id, job_entry)

    def _worker() -> None:
        try:
            _run_validation_job(job_id, mailbox_id, payload["invoice"], payload["items"])
            _schedule_contact_rematch(
                payload["invoice"],
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception as exc:
            with VALIDATION_JOB_LOCK:
                entry = VALIDATION_JOBS.get(job_id)
                if entry is not None:
                    entry["status"] = "error"
                    entry["error"] = str(exc)

    threading.Thread(target=_worker, name=f"validation-job-{job_id}", daemon=True).start()
    return job_id

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/validation")
def mailbox_document_validation_start(mailbox_id: str, invoice_id: int):
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        job_id = _start_validation_job(
            mailbox_id,
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except ValueError:
        return jsonify({"ok": False, "error": get_error_message('invoice_not_found')}), 404
    return jsonify({"ok": True, "job_id": job_id})

@bp.get("/<mailbox_id>/documentos/<int:invoice_id>/validation/<job_id>.json")
def mailbox_document_validation_job(mailbox_id: str, invoice_id: int, job_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    job = _get_validation_job(job_id)
    if not job or job.get("invoice_id") != invoice_id:
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 404
    if job.get("owner_id") != owner_id or job.get("processor_id") != processor_id:
        return jsonify({"ok": False, "error": get_error_message('no_permission')}), 403
    status = str(job.get("status") or "pending")
    response: dict[str, object] = {
        "ok": True,
        "status": status,
        "job_id": job_id,
    }
    if status == "ready":
        response["validation"] = job.get("validation")
    elif status == "error":
        response["error"] = job.get("error") or "validation_failed"
    return jsonify(response)

def _run_duplicate_check_job(
    job_id: str,
    invoice_number: Optional[str],
    contact_id: Optional[str],
    invoice_id: Optional[int],
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> None:
    """Worker function that runs duplicate check in background thread."""
    from app.services.db_invoice import check_duplicate_invoice

    try:
        result = check_duplicate_invoice(
            invoice_number=invoice_number,
            contact_id=contact_id,
            owner_id=owner_id,
            processor_id=processor_id,
            exclude_invoice_id=invoice_id,
        )

        with DUPLICATE_CHECK_JOB_LOCK:
            entry = DUPLICATE_CHECK_JOBS.get(job_id)
            if entry is not None:
                entry["status"] = "ready"
                entry["result"] = result
    except Exception as exc:
        with DUPLICATE_CHECK_JOB_LOCK:
            entry = DUPLICATE_CHECK_JOBS.get(job_id)
            if entry is not None:
                entry["status"] = "error"
                entry["error"] = str(exc)

def _start_duplicate_check_job(
    invoice_number: Optional[str],
    contact_id: Optional[str],
    invoice_id: Optional[int],
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> str:
    """Start a background job to check for duplicate invoices."""
    job_id = secrets.token_urlsafe(12)
    job_entry: dict[str, object] = {
        "created_at": time.time(),
        "invoice_id": invoice_id,
        "owner_id": owner_id,
        "processor_id": processor_id,
        "status": "pending",
    }
    _register_duplicate_check_job(job_id, job_entry)

    def _worker() -> None:
        _run_duplicate_check_job(
            job_id=job_id,
            invoice_number=invoice_number,
            contact_id=contact_id,
            invoice_id=invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )

    threading.Thread(target=_worker, name=f"duplicate-check-job-{job_id}", daemon=True).start()
    return job_id

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/duplicate-check")
def mailbox_document_duplicate_check_start(mailbox_id: str, invoice_id: int):
    """Start async duplicate check job for an invoice."""
    owner_id, processor_id = _ctx(mailbox_id)

    # Get invoice data to check
    try:
        payload = _fetch_invoice_payload(
            mailbox_id,
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except ValueError:
        return jsonify({"ok": False, "error": get_error_message('invoice_not_found')}), 404

    invoice = payload.get("invoice") or {}
    invoice_number = invoice.get("invoice_number")
    contact_id = invoice.get("contact_id")

    # If missing critical fields, return no duplicate
    if not invoice_number or not contact_id:
        return jsonify({
            "ok": True,
            "job_id": None,
            "status": "ready",
            "result": {"is_duplicate": False, "duplicates": []}
        })

    job_id = _start_duplicate_check_job(
        invoice_number=invoice_number,
        contact_id=contact_id,
        invoice_id=invoice_id,
        owner_id=owner_id,
        processor_id=processor_id,
    )

    return jsonify({"ok": True, "job_id": job_id})

@bp.get("/<mailbox_id>/documentos/<int:invoice_id>/duplicate-check/<job_id>.json")
def mailbox_document_duplicate_check_job(mailbox_id: str, invoice_id: int, job_id: str):
    """Get status of duplicate check job."""
    owner_id, processor_id = _ctx(mailbox_id)
    job = _get_duplicate_check_job(job_id)

    if not job or job.get("invoice_id") != invoice_id:
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 404
    if job.get("owner_id") != owner_id or job.get("processor_id") != processor_id:
        return jsonify({"ok": False, "error": get_error_message('no_permission')}), 403

    status = str(job.get("status") or "pending")
    response: dict[str, object] = {
        "ok": True,
        "status": status,
        "job_id": job_id,
    }

    if status == "ready":
        response["result"] = job.get("result") or {"is_duplicate": False, "duplicates": []}
    elif status == "error":
        response["error"] = job.get("error") or "duplicate_check_failed"

    return jsonify(response)

@bp.post("/<mailbox_id>/perf-metrics")
def mailbox_perf_metrics(mailbox_id: str):
    """Record dashboard performance metrics for analysis."""
    payload = request.get_json(silent=True)
    if payload is None:
        raw_body = (request.data or b"").strip()
        if raw_body:
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except Exception:
                payload = None
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "invalid_payload"}), 400

    metrics_payload = payload.get("metrics")
    if not isinstance(metrics_payload, list):
        return jsonify({"ok": False, "error": "invalid_metrics"}), 400

    owner_id, processor_id = _ctx(mailbox_id)
    accepted: list[dict[str, object]] = []
    for raw_entry in metrics_payload:
        if not isinstance(raw_entry, dict):
            continue
        normalized = _normalize_perf_metric_entry(raw_entry)
        if not normalized:
            continue
        normalized.update(
            {
                "mailbox_id": mailbox_id,
                "owner_id": owner_id,
                "processor_id": processor_id,
            }
        )
        accepted.append(normalized)

    if not accepted:
        return jsonify({"ok": False, "error": "no_valid_metrics"}), 400

    for record in accepted:
        current_app.logger.info(
            "mailbox_perf_metric mailbox=%s context=%s invoice_id=%s invoice_number=%s drawer_to_form_ms=%.2f form_to_pdf_ms=%s drawer_to_pdf_ms=%s client_ts=%s",
            mailbox_id,
            record.get("context") or "-",
            record.get("invoice_id") or "-",
            record.get("invoice_number") or "-",
            record["drawer_to_form_ms"],
            record.get("form_to_pdf_ms"),
            record.get("drawer_to_pdf_ms"),
            record.get("client_ts"),
        )
    return jsonify({"ok": True, "accepted": len(accepted)})

@bp.get("/<mailbox_id>/documentos/<int:invoice_id>/pdf")
def mailbox_document_pdf(mailbox_id: str, invoice_id: int):
    """Serve the associated PDF for an invoice, if found in uploads."""
    owner_id, processor_id = _ctx(mailbox_id)
    header = db_service.fetch_invoice_by_id(
        invoice_id,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    invoice_number = (header or {}).get("invoice_number")
    if not invoice_number:
        return jsonify({"error": "not_found", "message": "PDF no encontrado"}), 404
    p = _find_pdf_for_invoice(invoice_number)
    if not p or not p.exists():
        return jsonify({"error": "not_found", "message": "PDF no encontrado"}), 404
    return send_file(p, mimetype="application/pdf", as_attachment=False, download_name=p.name)

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/actualizar")
def mailbox_document_update(mailbox_id: str, invoice_id: int):
    """Update invoice header fields, including verified flag."""
    try:
        payload = request.get_json(silent=True) or {}
        owner_id, processor_id = _ctx(mailbox_id)
        updater = db_service.update_invoice
        updated = updater(
            invoice_id,
            payload,
            owner_id=owner_id,
            processor_id=processor_id,
            touch_updated_at=True,
        )
        try:
            if _coerce_bool(payload.get("verified")) or _coerce_bool((updated or {}).get("verified")):
                refresh_contact_embeddings_for_invoice(
                    updated,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
        except Exception:
            pass

        # Trigger Dynamics 365 export when invoice is verified
        try:
            if _coerce_bool(payload.get("verified")):
                _trigger_dynamics_export(
                    invoice_id,
                    processor_id=processor_id,
                    owner_id=owner_id,
                )
        except Exception:
            pass  # Don't fail the update if export trigger fails

        # Trigger Factusol export when invoice is verified
        try:
            if _coerce_bool(payload.get("verified")):
                _trigger_factusol_export(
                    invoice_id,
                    processor_id=processor_id,
                    owner_id=owner_id,
                )
        except Exception:
            pass  # Don't fail the update if export trigger fails

        # Refetch full payload to return validation
        items = []
        try:
            items = db_service.fetch_invoice_items(
                invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception:
            items = []
        
        validation = {"header": {}, "items": []}
        try:
             validation = compute_validation(
                {
                    **(updated or {}),
                    "total_vat": (updated or {}).get("total_vat", (updated or {}).get("vat")),
                },
                items,
            )
        except Exception:
            pass

        return jsonify({
            "ok": True, 
            "invoice": updated,
            "items": items,
            "validation": validation
        })
    except Exception as e:
        if is_duplicate_error(e):
            return jsonify({"ok": False, "error": "duplicate_invoice_number", "message": "Invoice number already exists"}), 409
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/contacto/crear")
def mailbox_document_create_contact(mailbox_id: str, invoice_id: int):
    """Crear un nuevo contacto verificado y asignarlo a la factura."""
    try:
        payload = request.get_json(silent=True) or {}
        owner_id, processor_id = _ctx(mailbox_id)
        invoice, contact = db_service.create_contact_for_invoice(
            invoice_id,
            payload,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        try:
            items = db_service.fetch_invoice_items(
                invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception:
            items = []
        try:
            validation = compute_validation(
                {
                    **invoice,
                    "total_vat": invoice.get("total_vat", invoice.get("vat")),
                },
                items,
            )
        except Exception:
            validation = {"header": {}, "items": []}
        try:
            vh = dict(validation.get("header") or {})
            contact_id = invoice.get("contact_id")
            invoice_type = (invoice.get("type_invoice") or "").lower()
            if contact_id is not None:
                if invoice_type == "sale":
                    target_fields = ("buyer_name", "buyer_tax_id")
                else:
                    target_fields = ("seller_name", "seller_tax_id")
                for key in target_fields:
                    if vh.get(key) != "fail":
                        vh[key] = "ok"
            validation["header"] = vh
        except Exception:
            pass
        response = jsonify({
            "ok": True,
            "invoice": invoice,
            "contact": contact,
            "items": items,
            "validation": validation,
        })
        _schedule_contact_embedding_refresh(
            invoice,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return response
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.exception("Error creando contacto para factura %s", invoice_id)
        return jsonify({"ok": False, "error": "contact_create_failed"}), 500

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/contacto/asignar")
def mailbox_document_assign_contact(mailbox_id: str, invoice_id: int):
    """Reutiliza un contacto verificado existente para la factura actual."""
    try:
        payload = request.get_json(silent=True) or {}
        contact_id = payload.get("contact_id")
        owner_id, processor_id = _ctx(mailbox_id)
        invoice, contact = db_service.reuse_contact_for_invoice(
            invoice_id,
            contact_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        try:
            items = db_service.fetch_invoice_items(
                invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception:
            items = []
        try:
            validation = compute_validation(
                {**invoice, "total_vat": invoice.get("total_vat", invoice.get("vat"))},
                items,
            )
        except Exception:
            validation = {"header": {}, "items": []}
        response = jsonify({
            "ok": True,
            "invoice": invoice,
            "contact": contact,
            "items": items,
            "validation": validation,
        })
        _schedule_contact_embedding_refresh(
            invoice,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return response
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.exception("Error asignando contacto verificado a factura %s", invoice_id)
        return jsonify({"ok": False, "error": "contact_assign_failed"}), 500

@bp.post("/<mailbox_id>/documentos/manual/asignar-contacto")
def mailbox_document_manual_assign_contact(mailbox_id: str):
    payload = request.get_json(silent=True) or {}
    contact_id = payload.get("contact_id")
    if contact_id in (None, "", "null"):
        return jsonify({"ok": False, "error": "contact_id_required"}), 400
    try:
        contact_id_int = int(contact_id)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_contact_id"}), 400
    owner_id, processor_id = _ctx(mailbox_id)
    contact = db_service.fetch_contact_by_id(
        contact_id_int,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    if not contact:
        return jsonify({"ok": False, "error": "contact_not_found"}), 404
    return jsonify({"ok": True, "contact": contact})

@bp.delete("/<mailbox_id>/documentos/<int:invoice_id>")
def mailbox_document_delete(mailbox_id: str, invoice_id: int):
    """Delete an invoice, its items, and related unverified contacts."""
    try:
        owner_id, processor_id = _ctx(mailbox_id)
        removed = db_service.delete_invoice(
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        if not removed:
            return jsonify({"ok": False, "error": "not_found"}), 404
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/reprocesar")
def mailbox_document_reprocess(mailbox_id: str, invoice_id: int):
    """Reprocesa una factura reutilizando el PDF original."""
    owner_id, processor_id = _ctx(mailbox_id)
    current_app.logger.info(f"Reprocess: invoice_id={invoice_id}, owner_id={owner_id}, processor_id={processor_id}")
    header = db_service.fetch_invoice_by_id(
        invoice_id,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    if not header:
        current_app.logger.warning(f"Invoice not found: invoice_id={invoice_id}, owner_id={owner_id}, processor_id={processor_id}")
        return jsonify({"ok": False, "error": "not_found"}), 404
    original_no = (header.get("invoice_number") or "").strip()
    if not original_no:
        return jsonify({"ok": False, "error": "invalid_invoice_number"}), 400

    doc_label = (header.get("doc_name") or original_no or "Document").strip() or "Document"
    tracker = None
    tracking_token: str | None = None
    tracker_snapshot: Dict[str, Any] | None = None
    try:
        tracker = processing_tracker(owner_id=owner_id, processor_id=processor_id)
        tracking_token = tracker.start(doc_label)
    except Exception:
        tracker = None
        tracking_token = None

    def _record_failure(code: str, detail: Optional[str] = None) -> None:
        if not tracker:
            return
        try:
            tracker.record_error(tracking_token, doc_label, code, detail or "")
        except Exception:
            pass

    can_process, limit_error = can_process_invoice(owner_id)
    if not can_process:
        detail = limit_error or _t(
            "usage.limit_reached",
            "You've reached your monthly limit of invoices.",
        )
        _record_failure("usage_limit", detail)
        return jsonify({"ok": False, "error": "usage_limit", "detail": detail}), 429

    original_pdf_path = header.get("pdf_path")
    try:
        original_items = db_service.fetch_invoice_items(
            invoice_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except Exception:
        original_items = []

    pdf_bytes = None
    if original_pdf_path:
        try:
            pdf_bytes = db_service.storage_download_invoice_pdf(
                original_pdf_path,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception as e:
            current_app.logger.warning(f"Failed to download PDF from storage: {e}, path={original_pdf_path}")
    invoice_deleted = False
    processing_ok = False

    def _restore_original() -> None:
        if not invoice_deleted or processing_ok:
            return
        try:
            restore_header = dict(header or {})
            for key in ("id", "invoice_id", "owner_id", "processor_id", "created_at", "updated_at"):
                restore_header.pop(key, None)
            restore_header["invoice_number"] = original_no
            if not (restore_header.get("doc_name") or "").strip():
                restore_header["doc_name"] = header.get("doc_name") or original_no
            if original_pdf_path:
                restore_header["pdf_path"] = original_pdf_path
            new_inv_id = db_service.insert_invoice(
                restore_header,
                owner_id=owner_id,
                processor_id=processor_id,
            )
            if original_items and new_inv_id is not None:
                restore_items: List[Dict[str, Any]] = []
                for item in original_items:
                    restored = dict(item or {})
                    restored.pop("id", None)
                    restored.pop("invoice_id", None)
                    restore_items.append(restored)
                if restore_items:
                    db_service.insert_invoice_items(
                        restore_items,
                        invoice_id=new_inv_id,
                        owner_id=owner_id,
                        processor_id=processor_id,
                    )
        except Exception:
            pass

    try:
        if not pdf_bytes:
            existing = _find_pdf_for_invoice(original_no)
            if existing and existing.exists():
                try:
                    pdf_bytes = existing.read_bytes()
                except Exception:
                    pdf_bytes = None
        if not pdf_bytes:
            error_detail = f"PDF not available. Storage path: {original_pdf_path or 'None'}"
            _record_failure("pdf_not_found", error_detail)
            return jsonify({"ok": False, "error": "pdf_not_found", "detail": error_detail}), 404

        # Rename old invoice temporarily to avoid duplicate constraint
        temp_invoice_number = f"REPROCESSING_{invoice_id}_{int(time.time())}"
        try:
            db_service.update_invoice(
                invoice_id,
                {"invoice_number": temp_invoice_number},
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception as e:
            _record_failure("rename_failed", f"Failed to rename old invoice: {e}")
            return jsonify({"ok": False, "error": "rename_failed", "detail": str(e)}), 500

        doc_name = header.get("doc_name") or original_no
        # Ensure .pdf extension since we're reprocessing from stored PDF
        from pathlib import Path
        pdf_name = doc_name
        if not pdf_name.lower().endswith('.pdf'):
            pdf_name = str(Path(doc_name).with_suffix('.pdf'))
        try:
            result = process_invoice(
                pdf_bytes,
                original_name=pdf_name,
                owner_id=owner_id,
                processor_id=processor_id,
                replace_existing=False,
            )
        except Exception as exc:
            # Restore original invoice number on failure
            try:
                db_service.update_invoice(
                    invoice_id,
                    {"invoice_number": original_no},
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
            except Exception:
                pass
            _record_failure("process_exception", str(exc))
            return jsonify({"ok": False, "error": "process_exception", "detail": str(exc)}), 500

        estado = (result or {}).get("estado")
        if estado != "ok":
            # Restore original invoice number on failure
            try:
                db_service.update_invoice(
                    invoice_id,
                    {"invoice_number": original_no},
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
            except Exception:
                pass
            failure_code = str((result or {}).get("codigo") or "process_failed")
            error_msg = (result or {}).get("mensaje") or (result or {}).get("message") or failure_code
            current_app.logger.error(f"Reprocess failed for invoice {invoice_id}: code={failure_code}, result={result}")
            _record_failure(failure_code, error_msg)
            return jsonify({"ok": False, "error": "process_failed", "detail": error_msg, "codigo": failure_code}), 400

        resultado = dict(result or {})
        refreshed = None

        new_invoice_id = resultado.get("invoice_id")
        if new_invoice_id is not None:
            try:
                refreshed = db_service.fetch_invoice_by_id(
                    new_invoice_id,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
            except Exception:
                refreshed = None

        invoice_number_new = str(resultado.get("invoice_number") or "").strip()
        if refreshed is None:
            search_numbers: List[str] = []
            if invoice_number_new:
                search_numbers.append(invoice_number_new)
            if original_no and original_no not in search_numbers:
                search_numbers.append(original_no)
            candidate_contacts: List[Any] = []
            candidate_contact_id = resultado.get("contact_id")
            if candidate_contact_id not in (None, ""):
                candidate_contacts.append(candidate_contact_id)
            header_contact_id = header.get("contact_id")
            if header_contact_id not in (None, "") and header_contact_id not in candidate_contacts:
                candidate_contacts.append(header_contact_id)
            candidate_type = (resultado.get("type_invoice") or header.get("type_invoice") or "").strip()
            located_invoice_id: Optional[Any] = None
            if candidate_type and candidate_contacts and search_numbers:
                for contact_option in candidate_contacts:
                    for number_option in search_numbers:
                        located_invoice_id = db_service.locate_invoice_id(
                            number_option,
                            contact_option,
                            candidate_type,
                            owner_id=owner_id,
                            processor_id=processor_id,
                        )
                        if located_invoice_id is not None:
                            break
                    if located_invoice_id is not None:
                        break
            if located_invoice_id is not None:
                try:
                    refreshed = db_service.fetch_invoice_by_id(
                        located_invoice_id,
                        owner_id=owner_id,
                        processor_id=processor_id,
                    )
                except Exception:
                    refreshed = None
        if not refreshed:
            # Restore original invoice number on failure
            try:
                db_service.update_invoice(
                    invoice_id,
                    {"invoice_number": original_no},
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
            except Exception:
                pass
            _record_failure("reinsert_failed", "Failed to find the reprocessed invoice")
            return jsonify({"ok": False, "error": "reinsert_failed"}), 500

        # Update new invoice with original PDF path to reuse the same PDF
        new_invoice_id = refreshed.get("id") or refreshed.get("invoice_id")
        if original_pdf_path and new_invoice_id:
            try:
                db_service.update_invoice(
                    new_invoice_id,
                    {"pdf_path": original_pdf_path},
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
                # Re-fetch to get updated data
                refreshed = db_service.fetch_invoice_by_id(
                    new_invoice_id,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
            except Exception as e:
                current_app.logger.warning(f"Failed to update pdf_path for new invoice: {e}")

        # Success! Now delete the old invoice (but NOT the PDF - we're reusing it)
        try:
            db_service.delete_invoice(
                invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
                delete_pdf=False,  # Don't delete PDF - it's being reused by new invoice
                prune_contact=False,
            )
            invoice_deleted = True
        except Exception as e:
            current_app.logger.warning(f"Failed to delete old invoice after reprocessing: {e}")

        processing_ok = True
        if tracker and tracking_token:
            try:
                tracker.finish_success(tracking_token)
            except Exception:
                pass
        if tracker:
            try:
                tracker.clear_for_name(doc_label)
            except Exception:
                pass
            try:
                tracker_snapshot = tracker.snapshot()
            except Exception:
                tracker_snapshot = None
        payload: Dict[str, Any] = {"ok": True, "resultado": result, "invoice": refreshed}
        if tracker_snapshot is not None:
            payload["tracker"] = tracker_snapshot
        return jsonify(payload)
    except Exception as exc:  # pylint: disable=broad-except
        _restore_original()
        _record_failure("unexpected_error", str(exc))
        return jsonify({"ok": False, "error": "unexpected_error", "detail": str(exc)}), 500
    finally:
        pdf_bytes = None

@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/items/<int:line_number>/actualizar")
def mailbox_document_item_update(mailbox_id: str, invoice_id: int, line_number: int):
    """Update a single line item fields for a given invoice."""
    try:
        payload = request.get_json(silent=True) or {}
        owner_id, processor_id = _ctx(mailbox_id)
        updated_item = db_service.update_invoice_item(
            invoice_id,
            line_number,
            payload,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        
        # Refetch header and all items for validation
        invoice = db_service.fetch_invoice_by_id(
             invoice_id,
             owner_id=owner_id,
             processor_id=processor_id
        ) or {}
        
        items = []
        try:
            items = db_service.fetch_invoice_items(
                invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception:
            items = []
            
        validation = {"header": {}, "items": []}
        try:
             validation = compute_validation(
                {
                    **invoice,
                    "total_vat": invoice.get("total_vat", invoice.get("vat")),
                },
                items,
            )
        except Exception:
            pass
            
        return jsonify({
            "ok": True, 
            "item": updated_item,
            "invoice": invoice,
            "items": items,
            "validation": validation
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.get("/<mailbox_id>/documentos/verified")
def mailbox_documents_verified(mailbox_id: str):
    try:
        owner_id, processor_id = _ctx(mailbox_id)
        rows = db_service.fetch_all_verified(
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify(rows)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.post("/<mailbox_id>/documentos/<int:invoice_id>/assign_identity")
def mailbox_document_assign_identity(mailbox_id: str, invoice_id: int):
    owner_id, processor_id = _ctx(mailbox_id)
    data = request.get_json(silent=True) or {}
    identity_id = data.get("identity_id")

    try:
        # verify exists
        header = db_service.fetch_invoice_by_id(invoice_id, owner_id=owner_id, processor_id=processor_id)
        if not header:
             return jsonify({"ok": False, "error": get_error_message('invoice_not_found')}), 404

        updated = db_service.update_invoice(
            invoice_id,
            {"processor_identity_id": identity_id},
            owner_id=owner_id,
            processor_id=processor_id
        )

        # Fetch items for validation
        try:
            items = db_service.fetch_invoice_items(
                invoice_id,
                owner_id=owner_id,
                processor_id=processor_id,
            )
        except Exception:
            items = []

        # Compute validation
        validation = {"header": {}, "items": []}
        try:
            validation = compute_validation(
                {
                    **(updated or {}),
                    "total_vat": (updated or {}).get("total_vat", (updated or {}).get("vat")),
                },
                items,
            )
        except Exception:
            pass

        return jsonify({
            "ok": True,
            "invoice": updated,
            "items": items,
            "validation": validation
        })
    except Exception as e:
        current_app.logger.error(f"Error assigning identity: {e}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 500

