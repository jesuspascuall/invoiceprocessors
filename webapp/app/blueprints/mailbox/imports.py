from __future__ import annotations

import time
import secrets
import os
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Tuple, Any

from flask import (
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from werkzeug.utils import secure_filename

from app.services.invoices import process_invoice
from app.services.processing_state import tracker as processing_tracker, error_label
from app.services.mailboxes import get_mailbox
from app.services import db as db_service
from app.utils import get_error_message
from app import limiter

from . import bp, _ctx, _t, allowed_file, _coerce_bool

NEW_WINDOW = timedelta(hours=6)

def _parse_iso_dt(raw: object) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            return raw.replace(tzinfo=timezone.utc)
        return raw.astimezone(timezone.utc)
    if isinstance(raw, str):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None
    return None

def _load_unreviewed(limit: int = 200, mailbox_id: str | None = None) -> List[Dict[str, object]]:
    try:
        unreviewed_fields = [
            "doc_name",
            "invoice_number",
            "id",
            "id_user",
            "created_at",
            "contact",
            "supplier",
            "gross_worth",
            "verified",
            "seller_similarity",
        ]
        owner_id, processor_id = _ctx(mailbox_id)
        last_rows = db_service.fetch_last_invoices(
            limit,
            fields=unreviewed_fields,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        now_utc = datetime.now(timezone.utc)
        window_start = now_utc - NEW_WINDOW
        unreviewed: List[Dict[str, object]] = []
        for row in last_rows or []:
            if _coerce_bool(row.get("verified")):
                continue
            entry = dict(row or {})
            try:
                sim_val = entry.get("seller_similarity")
                entry["seller_similarity"] = float(sim_val) if sim_val is not None else None
            except Exception:
                entry["seller_similarity"] = None
            created_dt = _parse_iso_dt(entry.get("created_at"))
            entry["_is_new"] = bool(created_dt and created_dt >= window_start)
            if created_dt:
                entry["created_at_display"] = created_dt.astimezone(timezone.utc).strftime("%d/%m/%Y")
            else:
                entry["created_at_display"] = "-"
            unreviewed.append(entry)
    except Exception:
        unreviewed = []
    return unreviewed

@bp.get("/<mailbox_id>")
def mailbox_redirect(mailbox_id: str):
    return redirect(url_for("mailbox.mailbox_import", mailbox_id=mailbox_id))

@bp.get("/<mailbox_id>/importar/pending.json")
def mailbox_import_pending_json(mailbox_id: str):
    try:
        raw_limit = request.args.get("limit")
        limit = int(raw_limit) if raw_limit else 200
    except Exception:
        limit = 200
    pending = _load_unreviewed(limit, mailbox_id)
    return jsonify({"pending": pending})

@bp.get("/<mailbox_id>/importar/tracker.json")
def mailbox_import_tracker_json(mailbox_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    if not owner_id or not processor_id:
        return jsonify({"ok": False, "error": get_error_message('authentication_required')}), 400
    try:
        snapshot = processing_tracker(owner_id=owner_id, processor_id=processor_id).snapshot()
        return jsonify({"ok": True, "tracker": snapshot})
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.error(f"Error en tracker: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 500

@bp.get("/<mailbox_id>/importar/digest.json")
def mailbox_import_digest_json(mailbox_id: str):
    try:
        raw_limit = request.args.get("limit")
        limit = int(raw_limit) if raw_limit else 200
    except Exception:
        limit = 200
    pending = _load_unreviewed(limit, mailbox_id)
    owner_id, processor_id = _ctx(mailbox_id)
    tracker_snapshot: dict[str, object] = {
        "processing": [],
        "processing_count": 0,
        "errors": [],
        "error_count": 0,
    }
    if owner_id and processor_id:
        try:
            tracker_snapshot = processing_tracker(owner_id=owner_id, processor_id=processor_id).snapshot()
        except Exception:  # pylint: disable=broad-except
            tracker_snapshot = {
                "processing": [],
                "processing_count": 0,
                "errors": [],
                "error_count": 0,
            }
    stats = {
        "pending": len(pending),
        "new": sum(1 for row in pending if row.get("_is_new")),
        "processing": int(tracker_snapshot.get("processing_count", 0) or 0),
        "errors": int(tracker_snapshot.get("error_count", 0) or 0),
    }
    return jsonify({
        "ok": True,
        "pending": pending,
        "tracker": tracker_snapshot,
        "stats": stats,
    })

@bp.route("/<mailbox_id>/importar_async", methods=["POST"])
@limiter.limit("50 per minute")
def mailbox_import_async(mailbox_id: str):
    """
    Async endpoint to upload files and trigger Celery processing.
    """
    owner_id, processor_id = _ctx(mailbox_id)
    if not owner_id or not processor_id:
        return jsonify({"ok": False, "error": get_error_message('authentication_required')}), 401

    from app.services.usage_tracker import can_process_invoice
    if not can_process_invoice(owner_id):
        return jsonify({"ok": False, "error": get_error_message('usage_limit_reached')}), 403

    uploaded_files = request.files.getlist("files")
    if not uploaded_files:
         return jsonify({"ok": False, "error": get_error_message('no_files_uploaded')}), 400

    results = []
    batch_id = f"batch_{int(time.time())}_{secrets.token_hex(4)}"

    # Import task here to avoid circular imports at module level (common in Flask)
    from app.services.invoices import process_invoice_job

    # Initialize tracker
    state = processing_tracker(owner_id=owner_id, processor_id=processor_id)

    for file in uploaded_files:
        if not file or not file.filename:
            continue
        if not allowed_file(file.filename):
             results.append({"filename": file.filename, "status": "error", "message": "Invalid extension"})
             continue

        try:
            # 1. Start tracking
            display_name = (file.filename or "").strip() or "Document"
            token = state.start(display_name)

            # 2. Upload to Temp Storage (Secure)
            file_bytes = file.read()
            storage_path = db_service.storage_upload_temp_file(
                file_bytes,
                file.filename,
                owner_id=owner_id,
                processor_id=processor_id
            )

            # 3. Trigger Async Job with processor_id and tracking_token
            task = process_invoice_job.delay(
                storage_path,
                owner_id,
                processor_id,
                batch_id=batch_id,
                original_filename=file.filename,
                tracking_token=token
            )

            results.append({
                "filename": file.filename,
                "status": "queued",
                "task_id": task.id,
                "storage_path": storage_path
            })

        except Exception as e:
            current_app.logger.error(f"Async Upload Error: {e}")
            results.append({"filename": file.filename, "status": "error", "message": str(e)})

    return jsonify({"ok": True, "batch_id": batch_id, "results": results}), 202


@bp.route("/<mailbox_id>/importar", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def mailbox_import(mailbox_id: str):
    resultados: List[Dict[str, str]] | None = None
    rechazados: List[Tuple[str, str]] = []
    accepts = request.accept_mimetypes or {}
    json_weight = 0.0
    html_weight = 0.0
    try:
        json_weight = accepts["application/json"]  # type: ignore[index]
    except Exception:
        json_weight = 0.0
    try:
        html_weight = accepts["text/html"]  # type: ignore[index]
    except Exception:
        html_weight = 0.0
    header_accept = (request.headers.get("Accept") or "").lower()
    wants_json = False
    if json_weight > 0 or "application/json" in header_accept:
        wants_json = json_weight >= html_weight or "text/html" not in header_accept
    owner_id, processor_id = _ctx(mailbox_id)
    if request.method == "POST":
        if "files" not in request.files:
            flash(get_error_message('no_file_selected'), "error")
            if wants_json:
                return jsonify({"ok": False, "error": get_error_message('no_file_selected')}), 400
            return redirect(url_for("mailbox.mailbox_import", mailbox_id=mailbox_id))

        files = request.files.getlist("files")
        if not files or all((f.filename or "").strip() == "" for f in files):
            flash(get_error_message('no_file_selected'), "error")
            if wants_json:
                return jsonify({"ok": False, "error": get_error_message('no_file_selected')}), 400
            return redirect(url_for("mailbox.mailbox_import", mailbox_id=mailbox_id))

        resultados = []
        usage_limit_notified = False

        state = processing_tracker(owner_id=owner_id, processor_id=processor_id)
        # Pre-registra cada archivo válido para reflejar todo el lote en invoice_processing_status.
        prepared_files: List[Dict[str, Any]] = []

        for f in files:
            nombre = f.filename or ""
            if nombre.strip() == "":
                continue
            safe_label = nombre.strip() or "Document"
            if not allowed_file(nombre):
                reason = _t("import.invalid_extension", "Extension not allowed")
                rechazados.append((nombre, reason))
                state.record_error(None, safe_label, "extension_denegada", reason)
                continue

            safe_name = secure_filename(nombre)
            suffix = "." + safe_name.rsplit(".", 1)[1].lower() if "." in safe_name else ""
            display_name = (nombre or "").strip() or safe_name or "Document"
            token = state.start(display_name)
            prepared_files.append({
                "file": f,
                "source_name": nombre,
                "safe_label": safe_label,
                "safe_name": safe_name,
                "suffix": suffix,
                "display_name": display_name,
                "original_name": nombre,
                "token": token,
            })

        for entry in prepared_files:
            f = entry["file"]
            nombre = entry["source_name"]
            safe_label = entry["safe_label"]
            safe_name = entry["safe_name"]
            suffix = entry["suffix"]
            display_name = entry["display_name"]
            token = entry["token"]
            original_name = entry["original_name"]
            try:
                try:
                    f.stream.seek(0)
                except Exception:
                    pass
                file_bytes = f.read()
            except Exception as e:
                motivo = f"Unable to read file: {e}"
                rechazados.append((nombre, motivo))
                state.record_error(token, display_name, "upload_failed", motivo)
                continue

            try:
                # ASYNC PIPELINE SWITCH
                use_async = _coerce_bool(current_app.config.get("USE_ASYNC_PIPELINE")) or _coerce_bool(os.environ.get("USE_ASYNC_PIPELINE"))

                if use_async:
                    # Async Flow
                    from app.services.invoices import process_invoice_job
                    # file_bytes already read above

                    # Upload to Temp
                    try:
                        storage_path = db_service.storage_upload_temp_file(
                            file_bytes,
                            nombre,
                            owner_id=owner_id,
                            processor_id=processor_id
                        )
                    except Exception as upload_err:
                        current_app.logger.error(f"Storage upload failed: {upload_err}", exc_info=True)
                        raise Exception(f"Storage upload error: {upload_err}")

                    batch_id = f"batch_{int(time.time())}"

                    # Need trackable definition here.
                    # The original code has display_name_for_tracking defined in else block, but here it breaks?
                    display_name_for_tracking = (original_name or safe_name or safe_label)

                    # Queue Task with processor_id and tracking_token
                    try:
                        task = process_invoice_job.apply_async(
                            args=[
                                storage_path,
                                owner_id,
                                processor_id
                            ],
                            kwargs={
                                "batch_id": batch_id,
                                "original_filename": nombre,
                                "tracking_token": token
                            },
                            queue='manual_queue'
                        )
                        current_app.logger.info(f"Task queued: {task.id} for file {nombre}")
                    except Exception as queue_err:
                        current_app.logger.error(f"Task queuing failed: {queue_err}", exc_info=True)
                        raise Exception(f"Task queue error: {queue_err}")

                    payload = {
                        "archivo": display_name_for_tracking,
                        "estado": "queued",
                        "detalle": "Processing queued in background",
                        "codigo": "queued",
                        "etiqueta": "info",
                    }
                    resultados.append(payload)
                    # We assume async success for queuing
                else:
                    # Sync Flow (Legacy)
                    if not (original_name or "").strip():
                        original_name = safe_name or display_name or safe_label
                    display_name_for_tracking = (original_name or safe_name or safe_label)
                    
                    # Need to read bytes if not read yet (in async block we read it)
                    try:
                        f.stream.seek(0)
                        file_bytes = f.read()
                    except Exception:
                        file_bytes = b"" # handling in catch block
                        
                    res = process_invoice(
                        file_bytes,
                        original_name=original_name,
                        owner_id=owner_id,
                        processor_id=processor_id,
                    )
                    resultados.append(res)
                    estado = str((res or {}).get("estado") or "").strip().lower()
                    codigo = str((res or {}).get("codigo") or "").strip().lower()
                    detalle = str((res or {}).get("detalle") or "")

                    archivo_res = (res or {}).get("archivo") or display_name_for_tracking
                    if estado in {"ok", "success"}:
                        state.finish_success(token)
                        state.clear_for_name(archivo_res)
                    else:
                        tracker_code = codigo or estado or "unknown"
                        state.record_error(token, archivo_res, tracker_code, detalle)
                        if tracker_code == "duplicada" or estado == "duplicado":
                            flash(
                                f"Duplicate invoice detected: {detalle or 'invoice already processed'}",
                                "warn",
                            )
                        elif tracker_code == "usage_limit" and not usage_limit_notified:
                            usage_limit_notified = True
                            flash(
                                detalle
                                or _t(
                                    "usage.limit_reached",
                                    "You've reached your monthly limit of invoices.",
                                ),
                                "error",
                            )
            except Exception as e:
                detalle_err = f"Error en procesamiento: {e}"
                archivo_res = original_name or safe_label
                payload = {
                    "archivo": archivo_res,
                    "estado": "error",
                    "detalle": detalle_err,
                    "codigo": "unknown",
                    "etiqueta": error_label("unknown"),
                }
                resultados.append(payload)
                state.record_error(token, archivo_res, "unknown", detalle_err)
                rechazados.append((nombre, detalle_err))
            finally:
                try:
                    f.stream.seek(0)
                except Exception:
                    pass

        if rechazados:
            msg = "; ".join([f"{n}: {motivo}" for n, motivo in rechazados])
            flash(f"Some files were rejected: {msg}", "warn")

    unreviewed = _load_unreviewed(mailbox_id=mailbox_id)
    tracker_snapshot = {}
    try:
        tracker_snapshot = processing_tracker(owner_id=owner_id, processor_id=processor_id).snapshot()
    except Exception:
        tracker_snapshot = {
            "processing": [],
            "processing_count": 0,
            "errors": [],
            "error_count": 0,
        }

    def _compute_stats() -> Dict[str, int]:
        res_list = [dict(r or {}) for r in (resultados or [])]
        nuevos = sum(
            1
            for r in res_list
            if str(r.get("estado") or "").strip().lower() in {"ok", "success"}
        )
        return {
            "new": nuevos,
            "pending": len(unreviewed or []),
            "errors": int(tracker_snapshot.get("error_count", 0)),
            "processing": int(tracker_snapshot.get("processing_count", 0)),
        }

    stats = _compute_stats()

    if request.method == "POST" and wants_json:
        return jsonify({
            "ok": True,
            "resultados": resultados or [],
            "rechazados": [{"archivo": n, "motivo": m} for n, m in rechazados],
            "stats": stats,
            "pending": unreviewed,
            "tracker": tracker_snapshot,
        })

    return render_template(
        "mailbox.html",
        mailbox_id=mailbox_id,
        mailbox_name=get_mailbox(mailbox_id).get("name"),
        active_tab="importar",
        resultados=resultados,
        allowed=sorted(current_app.config.get("ALLOWED_EXTENSIONS", [])),
        records=unreviewed,
        stats=stats,
        tracker=tracker_snapshot,
        title=_t("menu.import", "Import"),
    )

@bp.post("/<mailbox_id>/importar/errors/ack")
def mailbox_acknowledge_error(mailbox_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    if not owner_id or not processor_id:
        return jsonify({"ok": False, "error": get_error_message('authentication_required')}), 400

    payload = request.get_json(silent=True) or {}
    token = str(payload.get("token") or "").strip()
    file_name = str(payload.get("file_name") or "").strip()
    if not token and not file_name:
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400

    try:
        state = processing_tracker(owner_id=owner_id, processor_id=processor_id)
    except Exception as exc:
        current_app.logger.error(f"Error en tracker: {exc}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 500

    removed = state.acknowledge_error(token=token or None, file_name=file_name or None)
    tracker_snapshot = state.snapshot()
    return jsonify({"ok": True, "removed": bool(removed), "tracker": tracker_snapshot})
