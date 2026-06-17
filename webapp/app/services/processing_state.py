"""Tracking for invoice processing counters backed by Supabase tables."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, NamedTuple

from flask import g

from .db import supabase_client
from .i18n import translate

_TABLE_NAME = "invoice_processing_status"

class ErrorCopy(NamedTuple):
    label_key: str
    label_default: str
    detail_key: str
    detail_default: str


_ERROR_TRANSLATIONS: Dict[str, ErrorCopy] = {
    "duplicada": ErrorCopy(
        "processing.error_labels.duplicada",
        "Duplicate invoice",
        "processing.errors.duplicada",
        "Duplicate invoice - already exists in the system",
    ),
    "missing_invoice_number": ErrorCopy(
        "processing.error_labels.missing_invoice_number",
        "Missing number",
        "processing.errors.missing_invoice_number",
        "We couldn't identify the invoice number",
    ),
    "timeout": ErrorCopy(
        "processing.error_labels.timeout",
        "Processing timeout",
        "processing.errors.timeout",
        "Processing took too long",
    ),
    "supabase_write_failed": ErrorCopy(
        "processing.error_labels.supabase_write_failed",
        "Save failed",
        "processing.errors.supabase_write_failed",
        "We couldn't save the information",
    ),
    "gpt_error": ErrorCopy(
        "processing.error_labels.gpt_error",
        "AI error",
        "processing.errors.gpt_error",
        "Automatic extraction failed",
    ),
    "conversion_failed": ErrorCopy(
        "processing.error_labels.conversion_failed",
        "Conversion failed",
        "processing.errors.conversion_failed",
        "We couldn't read the file correctly",
    ),
    "config": ErrorCopy(
        "processing.error_labels.config",
        "Config issue",
        "processing.errors.config",
        "System configuration is incomplete",
    ),
    "extension_denegada": ErrorCopy(
        "processing.error_labels.extension_denegada",
        "File blocked",
        "processing.errors.extension_denegada",
        "File type not allowed",
    ),
    "upload_failed": ErrorCopy(
        "processing.error_labels.upload_failed",
        "Upload failed",
        "processing.errors.upload_failed",
        "We couldn't upload the file.",
    ),
    "usage_limit": ErrorCopy(
        "processing.error_labels.usage_limit",
        "Usage limit",
        "processing.errors.usage_limit",
        "You have reached your monthly processing limit",
    ),
    "file_too_large": ErrorCopy(
        "processing.error_labels.file_too_large",
        "File too large",
        "processing.errors.file_too_large",
        "File exceeds the maximum allowed size",
    ),
    "invalid_format": ErrorCopy(
        "processing.error_labels.invalid_format",
        "Invalid format",
        "processing.errors.invalid_format",
        "Document format is not valid",
    ),
    "no_content": ErrorCopy(
        "processing.error_labels.no_content",
        "Empty file",
        "processing.errors.no_content",
        "The document is empty or has no readable content",
    ),
    "pdf_corrupt": ErrorCopy(
        "processing.error_labels.pdf_corrupt",
        "Corrupt PDF",
        "processing.errors.pdf_corrupt",
        "The PDF file is corrupted",
    ),
    "image_error": ErrorCopy(
        "processing.error_labels.image_error",
        "Image error",
        "processing.errors.image_error",
        "Image processing error",
    ),
    "xml_parse_error": ErrorCopy(
        "processing.error_labels.xml_parse_error",
        "XML parse error",
        "processing.errors.xml_parse_error",
        "We couldn't parse the XML file",
    ),
    "missing_required_fields": ErrorCopy(
        "processing.error_labels.missing_required_fields",
        "Missing fields",
        "processing.errors.missing_required_fields",
        "Required fields are missing from the document",
    ),
    "contact_match_error": ErrorCopy(
        "processing.error_labels.contact_match_error",
        "Contact error",
        "processing.errors.contact_match_error",
        "We couldn't identify the contact",
    ),
    "missing_context": ErrorCopy(
        "processing.error_labels.missing_context",
        "Missing context",
        "processing.errors.missing_context",
        "Missing owner or processor context",
    ),
    "read_failed": ErrorCopy(
        "processing.error_labels.read_failed",
        "Read failed",
        "processing.errors.read_failed",
        "We couldn't read the file contents",
    ),
    "unknown": ErrorCopy(
        "processing.error_labels.unknown",
        "Unknown error",
        "processing.errors.unknown",
        "Unexpected error while processing the document",
    ),
}


def _current_language() -> Optional[str]:
    try:
        return getattr(g, "current_language", None)
    except RuntimeError:
        return None


def _label_for(code: str | None, *, language: Optional[str] = None) -> str:
    key = (code or "unknown").strip().lower() or "unknown"
    entry = _ERROR_TRANSLATIONS.get(key)
    default_label = key.replace("_", " ").capitalize()
    if entry:
        return translate(language, entry.label_key, default=entry.label_default)
    return default_label


def _detail_for(code: str | None, *, language: Optional[str] = None) -> str:
    key = (code or "unknown").strip().lower() or "unknown"
    entry = _ERROR_TRANSLATIONS.get(key)
    default_detail = key.replace("_", " ").capitalize()
    if entry:
        return translate(language, entry.detail_key, default=entry.detail_default)
    return translate(language, f"processing.errors.{key}", default=default_detail)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_timestamp(value: object) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return time.time()
        # Normalize ISO strings that might end with Z
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
            if not dt.tzinfo:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except Exception:
            return time.time()
    return time.time()


class InvoiceProcessingTracker:
    """Tracks processing counters and a rolling list of errors stored in Supabase."""

    def __init__(self, owner_id: str, processor_id: str, *, max_errors: int = 100) -> None:
        self.owner_id = owner_id
        self.processor_id = processor_id
        self._max_errors = max_errors

    def _client(self):
        return supabase_client()

    def start(self, name: str) -> str:
        token = uuid.uuid4().hex
        default_name = _default_document_name()
        normalized_name = (name or default_name).strip() or default_name
        now = _now_iso()
        payload = {
            "owner_id": self.owner_id,
            "processor_id": self.processor_id,
            "tracking_token": token,
            "file_name": normalized_name,
            "status": "processing",
            "error_type": None,
            "error_detail": None,
            "error_label": None,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self._client().table(_TABLE_NAME).insert(payload).execute()
        except Exception:
            # Persisting the processing row is best-effort.
            pass
        return token

    def finish_success(self, token: str) -> None:
        if not token:
            return
        try:
            (
                self._client()
                .table(_TABLE_NAME)
                .delete()
                .eq("owner_id", self.owner_id)
                .eq("processor_id", self.processor_id)
                .eq("tracking_token", token)
                .execute()
            )
        except Exception:
            pass

    def record_error(self, token: str | None, name: str, code: str, detail: str) -> Dict[str, object]:
        default_name_en = _default_document_name()
        lang = _current_language()
        localized_default_name = _default_document_name(lang) if lang else default_name_en
        normalized_name = (name or default_name_en).strip() or default_name_en
        display_name = localized_default_name if normalized_name == default_name_en else normalized_name
        error_type = (code or "unknown").strip().lower() or "unknown"
        stored_label = _label_for(error_type)
        display_label = _label_for(error_type, language=lang) or stored_label
        provided_detail = (detail or "").strip()
        stored_detail = (provided_detail or _detail_for(error_type)).strip() or stored_label
        display_detail = (provided_detail or _detail_for(error_type, language=lang)).strip() or display_label
        token_to_use = token or uuid.uuid4().hex
        now = _now_iso()
        update_payload = {
            "file_name": normalized_name,
            "status": "error",
            "error_type": error_type,
            "error_detail": stored_detail,
            "error_label": stored_label,
            "updated_at": now,
        }
        rows: List[Dict[str, object]] = []
        try:
            if token:
                resp = (
                    self._client()
                    .table(_TABLE_NAME)
                    .update(update_payload)
                    .eq("owner_id", self.owner_id)
                    .eq("processor_id", self.processor_id)
                    .eq("tracking_token", token_to_use)
                    .execute()
                )
                rows = list(resp.data or [])
        except Exception:
            rows = []
        if not rows:
            insert_payload = dict(update_payload)
            insert_payload.update({
                "owner_id": self.owner_id,
                "processor_id": self.processor_id,
                "tracking_token": token_to_use,
                "created_at": now,
            })
            try:
                self._client().table(_TABLE_NAME).upsert(insert_payload, on_conflict="tracking_token").execute()
            except Exception:
                pass
        return {
            "name": display_name,
            "code": error_type,
            "detail": display_detail,
            "label": display_label,
            "timestamp": _to_timestamp(now),
            "token": token_to_use,
        }

    def snapshot(self) -> Dict[str, object]:
        rows: List[Dict[str, object]] = []
        try:
            resp = (
                self._client()
                .table(_TABLE_NAME)
                .select("id,tracking_token,file_name,status,error_type,error_detail,error_label,created_at,updated_at")
                .eq("owner_id", self.owner_id)
                .eq("processor_id", self.processor_id)
                .order("updated_at", desc=True)
                .limit(self._max_errors * 2)
                .execute()
            )
            rows = list(resp.data or [])
        except Exception:
            rows = []

        lang = _current_language()
        default_name_en = _default_document_name()
        localized_default_name = _default_document_name(lang) if lang else default_name_en

        processing_names: List[str] = []
        errors: List[Dict[str, object]] = []
        for row in rows:
            status = str(row.get("status") or "").strip().lower()
            raw_name = str(row.get("file_name") or "").strip()
            if not raw_name:
                name = localized_default_name
            elif raw_name == default_name_en:
                name = localized_default_name
            else:
                name = raw_name
            if status == "processing":
                processing_names.append(name)
                continue
            if status == "error":
                if len(errors) >= self._max_errors:
                    continue
                error_type = (str(row.get("error_type") or "unknown").strip().lower() or "unknown")
                stored_label = str(row.get("error_label") or "").strip()
                display_label = _label_for(error_type, language=lang)
                label = display_label or stored_label or _label_for(error_type)
                detail = str(row.get("error_detail") or "").strip()
                default_detail = _detail_for(error_type)
                if (
                    not detail
                    or (stored_label and detail == stored_label)
                    or detail == label
                    or detail == default_detail
                ):
                    detail = _detail_for(error_type, language=lang) or default_detail or label
                timestamp_src = row.get("updated_at") or row.get("created_at")
                token = str(row.get("tracking_token") or "").strip()
                row_id = str(row.get("id") or "").strip()
                errors.append(
                    {
                        "name": name,
                        "code": error_type,
                        "label": label,
                        "detail": detail,
                        "timestamp": _to_timestamp(timestamp_src),
                        "token": token or None,
                        "id": row_id or None,
                    }
                )

        return {
            "processing": processing_names,
            "processing_count": len(processing_names),
            "errors": errors,
            "error_count": len(errors),
        }

    def acknowledge_error(self, *, token: Optional[str] = None, file_name: Optional[str] = None) -> bool:
        if not token and not file_name:
            return False
        query = (
            self._client()
            .table(_TABLE_NAME)
            .delete()
            .eq("owner_id", self.owner_id)
            .eq("processor_id", self.processor_id)
            .eq("status", "error")
        )
        if token:
            query = query.eq("tracking_token", token.strip())
        if file_name:
            query = query.eq("file_name", file_name.strip())
        try:
            resp = query.execute()
            deleted = resp.data if hasattr(resp, "data") else None
            return bool(deleted)
        except Exception:
            return False

    def clear_for_name(self, name: str) -> None:
        if not name:
            return
        normalized_name = name.strip()
        if not normalized_name:
            return
        try:
            (
                self._client()
                .table(_TABLE_NAME)
                .delete()
                .eq("owner_id", self.owner_id)
                .eq("processor_id", self.processor_id)
                .eq("file_name", normalized_name)
                .eq("status", "error")
                .execute()
            )
        except Exception:
            pass


def tracker(
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    *,
    max_errors: int = 100,
) -> InvoiceProcessingTracker:
    owner = (owner_id or getattr(g, "supabase_owner_id", None) or "").strip()
    processor = (processor_id or getattr(g, "supabase_processor_id", None) or "").strip()
    if not owner or not processor:
        raise RuntimeError("owner_id and processor_id are required to track processing state")
    return InvoiceProcessingTracker(owner, processor, max_errors=max_errors)


def error_label(code: str | None, *, language: Optional[str] = None) -> str:
    return _label_for(code, language=language)

def _default_document_name(language: Optional[str] = None) -> str:
    return translate(language, "processing.default_document_name", default="Document")
