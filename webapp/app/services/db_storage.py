from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

from flask import current_app

from .db_shared import (
    _PDF_BUCKET_SEPARATOR,
    _client,
    _current_owner,
    _current_processor,
)

# ---- Supabase storage helpers ----

def _storage():
    return _client().storage


def _safe_filename(name: str, default: str) -> str:
    def _sanitize_component(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value or "")
        ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
        ascii_value = ascii_value.replace(" ", "_")
        ascii_value = re.sub(r"[^A-Za-z0-9._-]", "_", ascii_value)
        ascii_value = re.sub(r"_+", "_", ascii_value)
        ascii_value = re.sub(r"-+", "-", ascii_value)
        return ascii_value.strip("._-")

    base = (name or "").strip() or default
    base_name = Path(base).name
    fallback_name = Path(default or "invoice.pdf").name

    base_path = Path(base_name)
    fallback_path = Path(fallback_name)

    stem = _sanitize_component(base_path.stem) or _sanitize_component(fallback_path.stem) or "invoice"
    ext_candidate = base_path.suffix or fallback_path.suffix or ".pdf"
    ext = _sanitize_component(ext_candidate.lstrip(".")) or "pdf"

    sanitized = f"{stem}.{ext.lower()}"
    return sanitized[:255] if sanitized else fallback_name


def _bucket_component_slug(value: Optional[str], *, max_length: int = 32) -> str:
    raw = (value or "").strip()
    if not raw:
        return "default"
    slug = re.sub(r"[^a-z0-9-]", "-", raw.lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    if not slug:
        slug = "default"
    if len(slug) <= max_length:
        return slug
    try:
        digest = hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]
    except TypeError:
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    trimmed = slug[: max_length - 11].rstrip("-")
    return f"{trimmed}-{digest}" if trimmed else digest


def _invoice_bucket_name(owner: Optional[str], processor: Optional[str]) -> str:
    prefix = (current_app.config.get("SUPABASE_BUCKET_PREFIX") or current_app.config.get("SUPABASE_BUCKET") or "invoices").strip()
    if not owner or not processor:
        return prefix or "invoices"
    owner_part = _bucket_component_slug(owner, max_length=24)
    processor_part = _bucket_component_slug(processor, max_length=24)
    bucket = f"{prefix}-{owner_part}-{processor_part}".lower()
    return bucket[:63]


def _ensure_invoice_bucket(bucket: str) -> None:
    storage = _storage()
    try:
        storage.get_bucket(bucket)
        return
    except Exception:
        pass
    try:
        storage.create_bucket(
            bucket,
            options={
                "public": False,
                "allowed_mime_types": ["application/pdf"],
            },
        )
    except Exception as exc:
        message = str(exc) if isinstance(exc, Exception) else ""
        if "already exists" not in message.lower():
            raise


def _resolve_bucket_path(
    stored: Optional[str],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Tuple[str, str]:
    if not stored:
        raise ValueError("storage path is required")
    if _PDF_BUCKET_SEPARATOR in stored:
        bucket, _, path = stored.partition(_PDF_BUCKET_SEPARATOR)
        if not bucket or not path:
            raise ValueError("Invalid PDF storage path format")
        return bucket, path
    bucket = current_app.config.get("SUPABASE_BUCKET", "invoices")
    return bucket, stored


def storage_upload_invoice_pdf(
    source: Path | bytes | bytearray,
    invoice_number: str | None = None,
    preferred_name: str | None = None,
    *,
    invoice_id: Optional[int] = None,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> str:
    """Upload a PDF to the owner/processor bucket and return bucket::path."""
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    bucket = _invoice_bucket_name(owner, processor)
    _ensure_invoice_bucket(bucket)
    ts = datetime.utcnow()
    if isinstance(source, Path):
        data = source.read_bytes()
        source_stem = source.stem
    else:
        data = bytes(source)
        source_stem = None

    base_name = (invoice_number or source_stem or (Path(preferred_name).stem if preferred_name else None) or "invoice")
    default_name = base_name if str(base_name).lower().endswith(".pdf") else f"{base_name}.pdf"
    preferred_candidate = preferred_name or default_name
    if not str(preferred_candidate).lower().endswith(".pdf"):
        preferred_candidate = f"{Path(preferred_candidate).stem or base_name}.pdf"
    filename = _safe_filename(str(preferred_candidate), default_name)

    # Prefix filename with invoice_id if provided
    if invoice_id is not None:
        filename = f"{invoice_id}_{filename}"

    dest_path = f"{ts.year:04d}/{ts.month:02d}/{filename}"
    _storage().from_(bucket).upload(
        dest_path,
        data,
        {"content-type": "application/pdf", "x-upsert": "true"},
    )
    return f"{bucket}{_PDF_BUCKET_SEPARATOR}{dest_path}"


def storage_upload_temp_file(
    file_bytes: bytes,
    filename: str,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> str:
    """Upload a file to a temporary folder in the bucket and return bucket::path."""
    import uuid
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    bucket = _invoice_bucket_name(owner, processor)
    _ensure_invoice_bucket(bucket)

    unique_id = str(uuid.uuid4())
    safe_name = _safe_filename(filename, "temp_file")
    dest_path = f"temp/{unique_id}_{safe_name}"

    # Detect MIME type based on file extension
    extension = Path(filename).suffix.lower()
    mime_type_map = {
        '.pdf': 'application/pdf',
        '.xml': 'application/xml',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.png': 'image/png',
        '.tif': 'image/tiff',
        '.tiff': 'image/tiff',
    }
    content_type = mime_type_map.get(extension, 'application/pdf')  # Default to PDF

    _storage().from_(bucket).upload(
        dest_path,
        file_bytes,
        {"content-type": content_type, "x-upsert": "true"},
    )
    return f"{bucket}{_PDF_BUCKET_SEPARATOR}{dest_path}"


def storage_signed_url(
    path: str,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> str | None:
    bucket, file_path = _resolve_bucket_path(
        path,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    expires = int(current_app.config.get("SUPABASE_SIGNED_URL_EXPIRES", 3600))
    st = _storage().from_(bucket)
    for fn in ("create_signed_url", "get_public_url"):
        try:
            r = getattr(st, fn)(file_path, expires) if fn == "create_signed_url" else getattr(st, fn)(file_path)
            url = (
                r.get("signedURL") if isinstance(r, dict) and "signedURL" in r else
                r.get("publicURL") if isinstance(r, dict) and "publicURL" in r else
                getattr(r, "signed_url", None) or getattr(r, "public_url", None) or (r if isinstance(r, str) else None)
            )
            if isinstance(url, str):
                return url
        except Exception:
            continue
    return None


def storage_delete_invoice_pdf(
    path: str | None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> None:
    if not path:
        return
    try:
        bucket, file_path = _resolve_bucket_path(
            path,
            owner_id=owner_id,
            processor_id=processor_id,
        )
    except Exception:
        bucket = current_app.config.get("SUPABASE_BUCKET", "invoices")
        file_path = path
    try:
        _storage().from_(bucket).remove([file_path])
    except Exception:
        pass


def storage_download_invoice_pdf(
    path: str | None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bytes | None:
    if not path:
        return None
    bucket, file_path = _resolve_bucket_path(
        path,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    try:
        data = _storage().from_(bucket).download(file_path)
        if hasattr(data, "read"):
            try:
                return data.read()
            except Exception:
                return None
        if isinstance(data, bytes):
            return data
        if isinstance(data, dict):
            payload = data.get("data") or data.get("content")
            return payload if isinstance(payload, bytes) else None
        content = getattr(data, "data", None) or getattr(data, "content", None)
        return content if isinstance(content, bytes) else None
    except Exception:
        return None
