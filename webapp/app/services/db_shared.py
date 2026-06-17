from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from flask import current_app, g, has_request_context
from supabase import create_client

from .normalization import (
    normalize_date_ddmmyyyy,
    normalize_string as _norm,
    normalize_boolean as _bool_flag,
    extract_int_digits as _parse_int,
)

_COLUMN_CACHE: Dict[str, List[str]] = {}
_COLUMN_EXISTS: Dict[Tuple[str, str], bool] = {}
_SB_CLIENT = None
_SB_SERVICE_ROLE_CLIENT = None
_PDF_BUCKET_SEPARATOR = "::"

def _ctx_attr(name: str) -> Any:
    if not has_request_context():
        return None
    return getattr(g, name, None)


def _current_owner(owner_id: Optional[str] = None, *, required: bool = True) -> Optional[str]:
    oid = (owner_id or "").strip() if owner_id else None
    if not oid:
        ctx_owner = _ctx_attr("supabase_owner_id")
        oid = (ctx_owner or "").strip() if ctx_owner else None
    if required and not oid:
        raise RuntimeError("owner_id is required in the current context")
    return oid or None


def _current_processor(processor_id: Optional[str] = None, *, required: bool = True) -> Optional[str]:
    pid = (processor_id or "").strip() if processor_id else None
    if not pid:
        ctx_proc = _ctx_attr("supabase_processor_id")
        pid = (ctx_proc or "").strip() if ctx_proc else None
    if required and not pid:
        raise RuntimeError("processor_id is required in the current context")
    return pid or None


def _client():
    global _SB_CLIENT  # noqa: PLW0603
    if _SB_CLIENT is not None:
        return _SB_CLIENT
    url = current_app.config.get("SUPABASE_URL", "").strip()
    key = current_app.config.get("SUPABASE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("Configure SUPABASE_URL and SUPABASE_API_KEY inside .env")
    
    # Monkey-patch httpx to disable HTTP/2 globally for stability (WinError 10035)
    _patch_httpx_http2()
    
    _SB_CLIENT = create_client(url, key)
    return _SB_CLIENT

def _patch_httpx_http2():
    try:
        import httpx
        original_init = httpx.Client.__init__

        def new_init(self, *args, **kwargs):
            # Force disable http2 to avoid blocking socket errors on Windows
            if "http2" in kwargs:
                kwargs["http2"] = False
            else:
                kwargs["http2"] = False
            original_init(self, *args, **kwargs)

        httpx.Client.__init__ = new_init
    except Exception as e:
        logging.warning(f"Failed to apply httpx HTTP/2 monkey-patch: {e}")


def supabase_client():
    return _client()


def supabase_client_service_role():
    """
    Service role client for webhook/system operations (bypasses RLS).
    Only use for trusted system calls like webhooks or background jobs.

    Uses SUPABASE_API_KEY from .env which should be the service role key.
    """
    global _SB_SERVICE_ROLE_CLIENT  # noqa: PLW0603
    if _SB_SERVICE_ROLE_CLIENT is not None:
        return _SB_SERVICE_ROLE_CLIENT

    url = current_app.config.get("SUPABASE_URL", "").strip()
    # SUPABASE_KEY is already mapped from SUPABASE_API_KEY in __init__.py:169
    service_key = current_app.config.get("SUPABASE_KEY", "").strip()

    if not url or not service_key:
        raise RuntimeError("Configure SUPABASE_URL and SUPABASE_API_KEY inside .env")

    # Monkey-patch httpx to disable HTTP/2 globally for stability
    _patch_httpx_http2()

    _SB_SERVICE_ROLE_CLIENT = create_client(url, service_key)
    return _SB_SERVICE_ROLE_CLIENT


def _table_columns(table: str, fallback: List[str]) -> List[str]:
    cached = _COLUMN_CACHE.get(table)
    if cached is not None:
        return list(cached)
    sb = _client()
    try:
        r = sb.table(table).select("*").limit(1).execute()
        sample = (r.data or [{}])[0]
        cols = list(sample.keys())
        if cols:
            _COLUMN_CACHE[table] = cols
            return cols
    except Exception:
        pass
    cols = list(fallback)
    _COLUMN_CACHE[table] = cols
    return cols


def _table_has_column(table: str, column: str) -> bool:
    key = (table, column)
    cached = _COLUMN_EXISTS.get(key)
    if cached is not None:
        return cached
    sb = _client()
    try:
        sb.table(table).select(column).limit(0).execute()
        _COLUMN_EXISTS[key] = True
        return True
    except Exception:
        _COLUMN_EXISTS[key] = False
        return False


def _context_filters(table: Optional[str], owner_id: Optional[str], processor_id: Optional[str]) -> List[Tuple[str, str]]:
    filters: List[Tuple[str, str]] = []
    columns: Set[str] | None = None
    if table:
        columns = set(_table_columns(table, []))
    if owner_id and (columns is None or "owner_id" in columns):
        filters.append(("owner_id", owner_id))
    if processor_id and (columns is None or "processor_id" in columns):
        filters.append(("processor_id", processor_id))
    return filters


def _apply_context(query, *, owner_id: Optional[str], processor_id: Optional[str], table: Optional[str] = None):
    for column, value in _context_filters(table, owner_id, processor_id):
        query = query.eq(column, value)
    return query


def _touch_updated_at(payload: Dict[str, Any], columns: Set[str]) -> None:
    """Mutate payload to refresh updated_at when the column exists."""
    if payload and "updated_at" in columns:
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()


def _normalize_invoice_dates(row: Dict[str, Any]) -> None:
    if not isinstance(row, dict):
        return
    for key in ("issue_date", "due_date"):
        if key in row:
            row[key] = normalize_date_ddmmyyyy(row.get(key))
