from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from flask import current_app, has_request_context

from .db_contact import (
    CONTACT_ADDRESS_FULL_KEY,
    CONTACT_ADDRESS_SUFFIXES,
    _contact_columns,
    _delete_contact_if_unverified,
    _ensure_contact_verified,
    _update_contact,
)
from .db_shared import (
    _COLUMN_CACHE,
    _apply_context,
    _bool_flag,
    _client,
    _context_filters,
    _current_owner,
    _current_processor,
    _normalize_invoice_dates,
    _norm,
    _table_columns,
    _table_has_column,
    _touch_updated_at,
)
from .db_storage import storage_delete_invoice_pdf


def _invoice_columns() -> List[str]:
    fallback = [
        "invoice_number","doc_name","issue_date","language",
        "contact_id","contact_similarity","own_similarity",
        "net_worth","total_vat","gross_worth","currency",
        "id","verified","pdf_path","input_tokens","output_tokens",
        "created_at","updated_at",
        "due_date","payment_method",
        "owner_id","processor_id","processor_identity_id",
        "custom_fields",  # JSONB column for custom extracted fields
    ]
    cols = _table_columns("invoices", fallback)
    required = {"input_tokens", "output_tokens"}
    if not required.issubset(set(cols)):
        # Cache may be stale after migrations; retry once without cache.
        _COLUMN_CACHE.pop("invoices", None)
        cols = _table_columns("invoices", fallback)
        # If columns are still missing avoid false positives; fall back to defaults.
        if not required.issubset(set(cols)):
            cols = list(dict.fromkeys(cols + [c for c in fallback if c not in cols]))
    return cols


def _order_invoice_field() -> str:
    cols = set(_invoice_columns())
    # Prefer new identity column 'id'; fallback to legacy 'invoice_id'
    return "id" if "id" in cols else ("invoice_id" if "invoice_id" in cols else "invoice_number")


def locate_invoice_id(
    invoice_number: str,
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    verified_only: Optional[bool] = None,
) -> Any:
    inv_number = _norm(invoice_number)
    if not inv_number:
        return None
    if contact_id in (None, ""):
        return None
    sb = _client()
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    query = sb.table("invoices").select("id").eq("invoice_number", inv_number)
    try:
        contact_id_int = int(contact_id)
    except Exception:
        contact_id_int = contact_id
    query = query.eq("contact_id", contact_id_int)
    if verified_only is True:
        query = query.eq("verified", True)
    elif verified_only is False:
        query = query.eq("verified", False)
    for col, val in _context_filters("invoices", owner, processor):
        query = query.eq(col, val)
    r = query.limit(1).execute()
    rows = r.data or []
    if not rows:
        return None
    return (rows[0] or {}).get("id")


def invoice_exists(
    invoice_number: str,
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    verified_only: Optional[bool] = None,
) -> bool:
    return locate_invoice_id(
        invoice_number,
        contact_id,
        owner_id=owner_id,
        processor_id=processor_id,
        verified_only=verified_only,
    ) is not None


def insert_invoice(
    row: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Any:
    row = dict(row or {})
    if "payment_method" not in row and "type_of_payment" in row:
        row["payment_method"] = row.get("type_of_payment")
    inv_cols = set(_invoice_columns())
    data: Dict[str, Any] = {}
    base_fields = [
        "invoice_number","doc_name","issue_date","language",
        "net_worth","total_vat","gross_worth",
        "currency","id","verified","pdf_path","input_tokens","output_tokens",
        "due_date","payment_method",
        "contact_id","contact_similarity","own_similarity","processor_identity_id",
        "custom_fields",  # JSONB column for custom extracted fields
    ]
    for key in base_fields:
        if key in inv_cols and key in row:
            data[key] = row.get(key)
    seller_keys = [
        "seller_name","seller_tax_id","seller_address","seller_city","seller_postal_code",
        "seller_province","seller_country","seller_email","seller_contact_number",
        "seller_similarity",
    ]
    buyer_keys = [
        "buyer_name","buyer_tax_id","buyer_address","buyer_city","buyer_postal_code",
        "buyer_province","buyer_country","buyer_email","buyer_contact_number",
        "buyer_similarity",
    ]
    for key in seller_keys:
        if key in inv_cols and key in row:
            data[key] = row.get(key)
    for key in buyer_keys:
        if key in inv_cols and key in row:
            data[key] = row.get(key)
    _normalize_invoice_dates(data)
    inv_number = _norm(row.get("invoice_number"))
    if not inv_number:
        raise ValueError("invoice_number is required")
    data["invoice_number"] = inv_number
    if "verified" in data:
        flag = _bool_flag(data.get("verified"))
        data["verified"] = True if flag is True else False
    for tok_field in ("input_tokens", "output_tokens"):
        if tok_field in data:
            value = data.get(tok_field)
            if value in (None, ""):
                data.pop(tok_field, None)
            else:
                try:
                    data[tok_field] = int(value)
                except Exception:
                    data.pop(tok_field, None)
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    data["owner_id"] = oid
    data["processor_id"] = pid
    if "contact_id" in data and data["contact_id"] not in (None, ""):
        try:
            data["contact_id"] = int(data["contact_id"])
        except Exception:
            pass
    resp = sb.table("invoices").insert(data).execute()
    inserted_rows = resp.data or []
    inserted_id = (inserted_rows[0] or {}).get("id") if inserted_rows else None
    if data.get("verified") and data.get("contact_id") is not None:
        _ensure_contact_verified(data.get("contact_id"), owner_id=oid, processor_id=pid)
    if inserted_id is not None:
        return inserted_id
    try:
        q = sb.table("invoices").select("id")
        q = _apply_context(q, owner_id=oid, processor_id=pid, table="invoices")
        q = q.eq("invoice_number", data["invoice_number"])

        contact_value = data.get("contact_id")
        if contact_value not in (None, ""):
            q = q.eq("contact_id", contact_value)
        q = q.order(_order_invoice_field(), desc=True).limit(1)
        r = q.execute()
        return (r.data or [{}])[0].get("id")
    except Exception:
        return None


def _enrich_with_contacts(
    rows: List[Dict[str, Any]],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    seller_fields: bool = True,
    buyer_fields: bool = True,
) -> List[Dict[str, Any]]:
    if not rows:
        return []
    sb = _client()
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    if owner is None:
        for row in rows:
            if row.get("owner_id"):
                owner = str(row["owner_id"]).strip()
                if owner:
                    break
    if processor is None:
        for row in rows:
            if row.get("processor_id"):
                processor = str(row["processor_id"]).strip()
                if processor:
                    break
    sel_cols = "id,name,tax_id,address,city,postal_code,province,country,email,contact_number,verified,archivado,custom_fields"
    contact_ids: Set[Any] = {
        r.get("contact_id")
        for r in rows
        if r.get("contact_id") is not None
    }
    contact_ids = {cid for cid in contact_ids if cid not in (None, "")}

    identity_ids: Set[Any] = {
        r.get("processor_identity_id")
        for r in rows
        if r.get("processor_identity_id") is not None
    }
    identity_ids = {iid for iid in identity_ids if iid not in (None, "")}

    contact_map: Dict[Any, Dict[str, Any]] = {}
    identity_map: Dict[Any, Dict[str, Any]] = {}

    if contact_ids:
        try:
            query = sb.table("contacts").select(sel_cols)
            for col, val in _context_filters("contacts", owner, processor):
                query = query.eq(col, val)
            cr = query.in_("id", list(contact_ids)).execute()
            for c in (cr.data or []):
                contact_map[c.get("id")] = c
        except Exception:
            contact_map = {}

    if identity_ids:
        try:
            # We don't apply context filters excessively here because identities might be shared or just looked up by ID
            # But usually they belong to the same owner/processor context.
            query = sb.table("processor_identities").select("id,company_name,company_tax_id")
            # If we wanted to be strict: 
            # query = _apply_context(query, owner_id=owner, processor_id=processor, table="processor_identities")
            # But let's just fetch by ID for simplicity and robustness
            ir = query.in_("id", list(identity_ids)).execute()
            for i_row in (ir.data or []):
                identity_map[i_row.get("id")] = i_row
        except Exception:
            identity_map = {}

    for r in rows:
        _normalize_invoice_dates(r)
        
        # Identity enrichment
        iid = r.get("processor_identity_id")
        identity = identity_map.get(iid)
        if identity:
            r.setdefault("identity_name", identity.get("company_name"))
            r.setdefault("identity_tax_id", identity.get("company_tax_id"))
        else:
            r.setdefault("identity_name", "")
            r.setdefault("identity_tax_id", "")

        cid = r.get("contact_id")
        contact = contact_map.get(cid)
        if contact:
            # Attach raw contact payload for UI consumption
            r.setdefault("contact", dict(contact))
            r.setdefault("contact_name", contact.get("name"))
            r.setdefault("contact_tax_id", contact.get("tax_id"))
            r.setdefault("contact_number", contact.get("contact_number"))
            r.setdefault("contact_email", contact.get("email"))
            # Map address-related fields
            full_address_parts: list[str] = []
            for suffix in CONTACT_ADDRESS_SUFFIXES:
                column_value = contact.get(suffix)
                if column_value in (None, ""):
                    continue
                str_value = str(column_value).strip()
                if not str_value:
                    continue
                full_address_parts.append(str_value)
                row_key = f"contact_{suffix}"
                r.setdefault(row_key, str_value)
            if full_address_parts:
                r.setdefault(CONTACT_ADDRESS_FULL_KEY, ", ".join(full_address_parts))
            verified_flag = _bool_flag(contact.get("verified"))
            r.setdefault("contact_verified", verified_flag if verified_flag is not None else contact.get("verified"))
            badge_name = contact.get("name") or ""
            badge_tax = contact.get("tax_id") or ""
            badge = "".join([
                badge_name,
                " • " if badge_name and badge_tax else "",
                badge_tax,
            ])
            if badge:
                r.setdefault("contact_badge", badge)
        # Backfill seller/buyer fields when missing based on invoice type
        if contact and seller_fields:
            if not r.get("seller_name"):
                r["seller_name"] = contact.get("name")
            if not r.get("seller_tax_id"):
                r["seller_tax_id"] = contact.get("tax_id")
            if not r.get("seller_address"):
                r["seller_address"] = contact.get("address")

        # Fallback: if contact doesn't have address fields but invoice has seller_* fields,
        # use those as contact_* fields for the drawer (extracted data takes precedence)
        seller_to_contact_map = {
            "seller_address": ("contact_address", "address"),
            "seller_city": ("contact_city", "city"),
            "seller_postal_code": ("contact_postal_code", "postal_code"),
            "seller_province": ("contact_province", "province"),
            "seller_country": ("contact_country", "country"),
            "seller_email": ("contact_email", "email"),
            "seller_contact_number": ("contact_number", "contact_number"),
        }
        for seller_key, (contact_key, raw_key) in seller_to_contact_map.items():
            # If contact_* is missing/empty but seller_* has a value, use it
            current_val = r.get(contact_key)
            if current_val in (None, ""):
                seller_val = r.get(seller_key)
                if seller_val not in (None, ""):
                    r[contact_key] = seller_val
                    # Also update the contact object for consistency
                    if r.get("contact") and isinstance(r["contact"], dict):
                        r["contact"].setdefault(raw_key, seller_val)

    return rows


def fetch_last_invoices(
    limit: int,
    fields: List[str] | None = None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    verified_only: bool = False,
) -> List[Dict[str, Any]]:
    try:
        n = max(1, int(limit))
    except Exception:
        n = 50
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    order_col = _order_invoice_field()
    # Select the minimal columns required for the table plus FKs to enrich names
    inv_cols = set(_invoice_columns())
    base_cols = [
        "invoice_number",
        "doc_name",
        "issue_date",
        "language",
        "net_worth",
        "total_vat",
        "gross_worth",
        "currency",
        "id",
        "id_user",
        "verified",
        "created_at",
        "contact_id",
        "contact_similarity",
        "own_similarity",
        "pdf_path",
    ]
    requested_cols: List[str] = []
    if fields:
        for col in fields:
            if col in inv_cols and col not in base_cols:
                requested_cols.append(col)
    sel_cols = ",".join([c for c in (base_cols + requested_cols) if c in inv_cols])
    if not sel_cols:
        sel_cols = "*"
    # Try the optimized RPC when available; otherwise fall back to the regular query.
    needs_enrich = True
    try:
        rpc_params = {"p_limit": n}
        if oid:
            rpc_params["p_owner_id"] = oid
        if pid:
            rpc_params["p_processor_id"] = pid
        rpc_rows = sb.rpc("list_invoices_compact", rpc_params).execute()
        rows = list(rpc_rows.data or [])
        # The RPC already returns basic contact data, but we still enrich to attach the full payload.
    except Exception:
        q = sb.table("invoices").select(sel_cols)
        q = _apply_context(q, owner_id=oid, processor_id=pid, table="invoices")
        if verified_only:
            q = q.eq("verified", True)
        r = q.order(order_col, desc=True).limit(n).execute()
        rows = _enrich_with_contacts(list(r.data or []), owner_id=oid, processor_id=pid)
        needs_enrich = False
    if needs_enrich:
        rows = _enrich_with_contacts(rows, owner_id=oid, processor_id=pid)
    if verified_only:
        rows = [r for r in rows if r and bool(r.get("verified"))]
    # If the RPC response is missing specific fields (doc_name, created_at, etc.), fetch them in batch.
    missing_cols: Set[str] = set()
    inv_field_targets = [c for c in (fields or []) if c in inv_cols]
    if inv_field_targets:
        for row in rows:
            for col in inv_field_targets:
                if col not in row:
                    missing_cols.add(col)
                elif col == "doc_name" and row.get("doc_name") in (None, ""):
                    missing_cols.add(col)
                elif col == "created_at" and row.get("created_at") is None:
                    missing_cols.add(col)
    if missing_cols:
        ids = [row.get("id") for row in rows if row.get("id") is not None]
        if ids:
            extra_cols = ["id"] + sorted(missing_cols)
            try:
                extra_query = sb.table("invoices").select(",".join(extra_cols))
                extra_query = _apply_context(extra_query, owner_id=oid, processor_id=pid, table="invoices")
                extra_res = extra_query.in_("id", ids).execute()
                extra_map = {entry.get("id"): entry for entry in (extra_res.data or [])}
                for row in rows:
                    extra = extra_map.get(row.get("id"))
                    if not extra:
                        continue
                    for col in missing_cols:
                        if col in extra and (col not in row or row.get(col) is None):
                            row[col] = extra.get(col)
            except Exception:
                pass
    # Si no hay fields, devolver conjunto razonable por defecto
    if not fields:
        fields = [
            "invoice_number","issue_date","language","contact_name","contact_tax_id",
            "net_worth","total_vat","gross_worth","currency","id","id_user","verified",
        ]
    out: List[Dict[str, Any]] = []
    for row in rows:
        o = {k: row.get(k) for k in fields}
        out.append(o)
    return out


def _parse_ddmmyyyy_to_date(value: Any) -> Optional["date"]:
    """Parse a dd/mm/yyyy string to a date object."""
    from datetime import datetime, date
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, datetime):
        return value.date()
    if not isinstance(value, str):
        return None
    raw = value.strip()
    # Try dd/mm/yyyy format first (stored format in DB)
    if re.match(r"^\d{2}/\d{2}/\d{4}$", raw):
        try:
            return datetime.strptime(raw, "%d/%m/%Y").date()
        except ValueError:
            pass
    # Try ISO format yyyy-mm-dd
    if re.match(r"^\d{4}-\d{2}-\d{2}", raw):
        try:
            return datetime.strptime(raw[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    return None


def fetch_invoices_by_date_range(
    date_field: str,
    date_from: Any = None,
    date_to: Any = None,
    fields: List[str] | None = None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    verified_only: bool = False,
    limit: int = 1000,
) -> List[Dict[str, Any]]:
    """Fetch invoices filtered by a date range on the specified date field.

    Args:
        date_field: The date column to filter by ('created_at' or 'issue_date').
        date_from: Start date (inclusive). Can be date object or ISO string.
        date_to: End date (inclusive). Can be date object or ISO string.
        fields: List of fields to return.
        owner_id: Optional owner filter.
        processor_id: Optional processor filter.
        verified_only: If True, only return verified invoices.
        limit: Maximum number of invoices to return.

    Returns:
        List of invoice dictionaries matching the date range.
    """
    from datetime import date, datetime, timedelta

    # Validate date_field
    valid_date_fields = {"created_at", "issue_date"}
    if date_field not in valid_date_fields:
        raise ValueError(f"Invalid date_field: {date_field}. Must be one of {valid_date_fields}")

    # Convert date objects to date type for comparison
    def _to_date(value: Any) -> Optional[date]:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return datetime.strptime(value.strip()[:10], "%Y-%m-%d").date()
            except ValueError:
                return None
        return None

    start_date = _to_date(date_from)
    end_date = _to_date(date_to)

    if has_request_context():
        current_app.logger.info(
            f"[fetch_invoices_by_date_range] date_field={date_field}, "
            f"date_from={date_from} -> start_date={start_date}, "
            f"date_to={date_to} -> end_date={end_date}"
        )

    if not start_date and not end_date:
        # No date filter, fall back to fetch_last_invoices
        if has_request_context():
            current_app.logger.info("[fetch_invoices_by_date_range] No dates provided, falling back to fetch_last_invoices")
        return fetch_last_invoices(
            limit=limit,
            fields=fields,
            owner_id=owner_id,
            processor_id=processor_id,
            verified_only=verified_only,
        )

    try:
        n = max(1, min(int(limit), 1000))
    except Exception:
        n = 1000

    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    order_col = _order_invoice_field()
    inv_cols = set(_invoice_columns())

    base_cols = [
        "invoice_number",
        "doc_name",
        "issue_date",
        "language",
        "net_worth",
        "total_vat",
        "gross_worth",
        "currency",
        "id",
        "id_user",
        "verified",
        "created_at",
        "due_date",
        "contact_id",
        "contact_similarity",
        "own_similarity",
        "pdf_path",
    ]
    requested_cols: List[str] = []
    if fields:
        for col in fields:
            if col in inv_cols and col not in base_cols:
                requested_cols.append(col)
    sel_cols = ",".join([c for c in (base_cols + requested_cols) if c in inv_cols])
    if not sel_cols:
        sel_cols = "*"

    q = sb.table("invoices").select(sel_cols)
    q = _apply_context(q, owner_id=oid, processor_id=pid, table="invoices")

    if verified_only:
        q = q.eq("verified", True)

    # For created_at (timestamp field), we can use SQL filters
    # For issue_date (stored as dd/mm/yyyy string), we must filter in memory
    if date_field == "created_at":
        # Format timestamps properly for PostgreSQL timestamptz comparison
        if start_date:
            start_ts = f"{start_date.isoformat()}T00:00:00"
            q = q.gte(date_field, start_ts)
        if end_date:
            # Include the entire end day by going to next day at midnight
            end_ts = f"{(end_date + timedelta(days=1)).isoformat()}T00:00:00"
            q = q.lt(date_field, end_ts)
        if has_request_context():
            current_app.logger.info(f"[fetch_invoices_by_date_range] created_at query with gte={start_date}T00:00:00, lt={(end_date + timedelta(days=1)).isoformat() if end_date else None}T00:00:00")
        r = q.order(order_col, desc=True).limit(n).execute()
        rows = list(r.data or [])
        if has_request_context():
            current_app.logger.info(f"[fetch_invoices_by_date_range] created_at query returned {len(rows)} rows")
    else:
        # For issue_date, fetch more rows and filter in memory
        # since it's stored as dd/mm/yyyy string
        fetch_limit = min(n * 5, 5000)  # Fetch more to compensate for filtering
        if has_request_context():
            current_app.logger.info(f"[fetch_invoices_by_date_range] issue_date query fetching up to {fetch_limit} rows for memory filtering")
        r = q.order(order_col, desc=True).limit(fetch_limit).execute()
        all_rows = list(r.data or [])
        if has_request_context():
            current_app.logger.info(f"[fetch_invoices_by_date_range] issue_date query returned {len(all_rows)} rows before filtering")

        # Filter in memory based on issue_date
        rows = []
        for row in all_rows:
            issue_date_value = row.get("issue_date")
            row_date = _parse_ddmmyyyy_to_date(issue_date_value)

            if row_date is None:
                # Skip rows without a valid issue_date
                continue

            # Check if within range
            if start_date and row_date < start_date:
                continue
            if end_date and row_date > end_date:
                continue

            rows.append(row)
            if len(rows) >= n:
                break

        if has_request_context():
            current_app.logger.info(f"[fetch_invoices_by_date_range] issue_date filtered to {len(rows)} rows")

    rows = _enrich_with_contacts(rows, owner_id=oid, processor_id=pid)

    # Return requested fields
    if not fields:
        fields = [
            "invoice_number", "issue_date", "language", "contact_name", "contact_tax_id",
            "net_worth", "total_vat", "gross_worth", "currency", "id", "id_user", "verified",
        ]
    out: List[Dict[str, Any]] = []
    for row in rows:
        o = {k: row.get(k) for k in fields}
        out.append(o)
    return out


def fetch_verified_invoices_paginated(
    limit: int,
    offset: int = 0,
    fields: List[str] | None = None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Return verified invoices with pagination support."""
    try:
        n = max(1, int(limit))
    except Exception:
        n = 50
    try:
        start = max(0, int(offset))
    except Exception:
        start = 0

    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    order_col = _order_invoice_field()
    inv_cols = set(_invoice_columns())
    base_cols = [
        "invoice_number",
        "doc_name",
        "issue_date",
        "due_date",
        "gross_worth",
        "id",
        "id_user",
        "verified",
        "created_at",
        "contact_id",
        "contact_similarity",
        "own_similarity",
    ]
    requested_cols: List[str] = []
    if fields:
        for col in fields:
            if col in inv_cols and col not in base_cols:
                requested_cols.append(col)
    sel_cols = ",".join([c for c in (base_cols + requested_cols) if c in inv_cols])
    if not sel_cols:
        sel_cols = "*"

    total_count: int = 0
    rows: List[Dict[str, Any]] = []
    base_query = sb.table("invoices").select(sel_cols, count="exact")
    base_query = _apply_context(base_query, owner_id=oid, processor_id=pid, table="invoices")
    base_query = base_query.order(order_col, desc=True).eq("verified", True)
    fetched_rows: List[Dict[str, Any]] = []
    try:
        resp = base_query.range(start, start + n - 1).execute()
        fetched_rows = list(resp.data or [])
        total_attr = getattr(resp, "count", None)
        if isinstance(total_attr, int):
            total_count = total_attr
    except Exception:
        # Fallback for environments where range() is not available.
        try:
            resp = base_query.limit(start + n).execute()
            data = list(resp.data or [])
            fetched_rows = data[start: start + n] if start < len(data) else []
            total_attr = getattr(resp, "count", None)
            if isinstance(total_attr, int):
                total_count = total_attr
        except Exception:
            fetched_rows = []
    rows = _enrich_with_contacts(fetched_rows, owner_id=oid, processor_id=pid)
    if total_count == 0:
        try:
            count_query = sb.table("invoices").select("id", count="exact").eq("verified", True)
            count_query = _apply_context(count_query, owner_id=oid, processor_id=pid, table="invoices")
            count_resp = count_query.limit(1).execute()
            count_attr = getattr(count_resp, "count", None)
            if isinstance(count_attr, int):
                total_count = count_attr
        except Exception:
            total_count = max(total_count, start + len(rows))

    output_fields = fields or [
        "id",
        "id_user",
        "doc_name",
        "invoice_number",
        "issue_date",
        "due_date",
        "gross_worth",
        "contact",
        "contact_name",
        "contact_tax_id",
        "verified",
    ]
    filtered: List[Dict[str, Any]] = []
    for row in rows:
        filtered.append({k: row.get(k) for k in output_fields})
    return filtered, total_count


def insert_invoice_items(
    rows: List[Dict[str, Any]],
    *,
    invoice_id: Any,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> None:
    if not rows:
        return
    if invoice_id in (None, ""):
        raise ValueError("invoice_id is required")
    normed: List[Dict[str, Any]] = []
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    # Fallback must match actual schema; do NOT include non-existent columns like invoice_number or currency
    fallback_item_cols = [
        "invoice_id","line_number","description","quantity","net_price","discount","discount_rate","net_total","vat_rate","gross_total",
        "owner_id","processor_id","custom_fields",
    ]
    item_cols = set(_table_columns("invoice_items", fallback_item_cols))
    # Ensure cache is refreshed if custom_fields column is missing (added by migration)
    if "custom_fields" not in item_cols:
        _COLUMN_CACHE.pop("invoice_items", None)
        item_cols = set(_table_columns("invoice_items", fallback_item_cols))
    if "discount_rate" in item_cols and not _table_has_column("invoice_items", "discount_rate"):
        item_cols.discard("discount_rate")
    for r in rows:
        src = dict(r or {})
        out: Dict[str, Any] = {}
        # Map/rename fields to match actual DB
        if "discount_rate" in src:
            if "discount_rate" in item_cols:
                pass
            elif "discount" in item_cols:
                val = src.pop("discount_rate")
                if "discount" not in src:
                    src["discount"] = val

        # Only keep keys that exist as columns
        for k, v in src.items():
            if k in item_cols and k not in {"invoice_id"}:
                out[k] = v
        if "invoice_id" in item_cols:
            out["invoice_id"] = invoice_id
        if "owner_id" in item_cols:
            out["owner_id"] = oid
        if "processor_id" in item_cols:
            out["processor_id"] = pid
        normed.append(out)
    sb.table("invoice_items").insert(normed).execute()


def fetch_invoice_by_id(
    invoice_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any] | None:
    if invoice_id is None:
        return None
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    q = sb.table("invoices").select("*")
    q = _apply_context(q, owner_id=oid, processor_id=pid, table="invoices")
    q = q.eq("id", invoice_id).limit(1)
    r = q.execute()
    rows = r.data or []
    if not rows:
        return None
    return _enrich_with_contacts([rows[0]], owner_id=oid, processor_id=pid)[0]


def fetch_invoice_items(
    invoice_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    if invoice_id in (None, ""):
        return []
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    # Build projection based on existing columns; alias discount -> discount_rate for UI
    item_cols = set(_table_columns("invoice_items", [
        "line_number","description","quantity","net_price","discount","discount_rate","net_total","vat_rate","gross_total","invoice_id","custom_fields",
    ]))
    if "discount_rate" in item_cols and not _table_has_column("invoice_items", "discount_rate"):
        item_cols.discard("discount_rate")
    proj: list[str] = []
    for c in ["line_number","description","quantity","net_price","discount_rate","net_total","vat_rate","gross_total","custom_fields"]:
        if c == "discount_rate":
            if "discount_rate" in item_cols:
                proj.append("discount_rate")
            elif "discount" in item_cols:
                proj.append("discount_rate:discount")
            continue
        if c in item_cols:
            proj.append(c)
    sel = ",".join(proj) if proj else "*"
    order_col = "line_number" if "line_number" in item_cols else ("id" if "id" in item_cols else None)
    q = sb.table("invoice_items").select(sel)
    q = _apply_context(q, owner_id=oid, processor_id=pid, table="invoice_items")
    q = q.eq("invoice_id", invoice_id)
    if order_col:
        q = q.order(order_col)
    r = q.execute()
    return list(r.data or [])


def fetch_invoice_items_for_invoices(
    invoice_ids: List[Any],
    *,
    fields: List[str] | None = None,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[Any, List[Dict[str, Any]]]:
    """Batch-fetch invoice items for a list of invoices, grouped by invoice_id."""
    ids = [inv_id for inv_id in invoice_ids if inv_id not in (None, "")]
    if not ids:
        return {}
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    item_cols = set(_table_columns("invoice_items", [
        "invoice_id", "line_number", "description", "quantity", "net_price",
        "discount", "discount_rate", "net_total", "vat_rate", "gross_total",
        "tax_amount", "id", "custom_fields",
    ]))
    if "discount_rate" in item_cols and not _table_has_column("invoice_items", "discount_rate"):
        item_cols.discard("discount_rate")

    requested: Set[str] = set(fields or [])
    requested.add("invoice_id")
    if "line_number" in item_cols:
        requested.add("line_number")
    if "id" in item_cols:
        requested.add("id")

    projection: list[str] = []
    for col in requested:
        if col == "discount_rate":
            if "discount_rate" in item_cols:
                projection.append("discount_rate")
            elif "discount" in item_cols:
                projection.append("discount_rate:discount")
            continue
        if col in item_cols:
            projection.append(col)
    sel = ",".join(projection) if projection else "*"

    grouped: Dict[Any, List[Dict[str, Any]]] = {}
    try:
        q = sb.table("invoice_items").select(sel)
        q = _apply_context(q, owner_id=oid, processor_id=pid, table="invoice_items")
        q = q.in_("invoice_id", ids)
        if "invoice_id" in item_cols:
            q = q.order("invoice_id")
        if "line_number" in item_cols:
            q = q.order("line_number")
        elif "id" in item_cols:
            q = q.order("id")
        res = q.execute()
        for row in (res.data or []):
            inv_id = row.get("invoice_id")
            if inv_id in (None, ""):
                continue
            grouped.setdefault(inv_id, []).append(dict(row or {}))
    except Exception:
        return {}
    return grouped


def update_invoice(
    invoice_id: Any,
    updates: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    touch_updated_at: bool = False,
) -> Dict[str, Any]:
    if invoice_id in (None, ""):
        raise ValueError("invoice_id is required")
    allowed = {
        "invoice_number","doc_name","issue_date","language",
        "net_worth","total_vat","gross_worth","currency","verified",
        "contact_id","contact_similarity","own_similarity",
        "input_tokens","output_tokens",
        "due_date","payment_method","pdf_path",
    }
    allowed.update(
        {
            "seller_name","seller_tax_id","seller_address","seller_city","seller_postal_code",
            "seller_province","seller_country","seller_email","seller_contact_number","seller_similarity",
            "buyer_name","buyer_tax_id","buyer_address","buyer_city","buyer_postal_code",
            "buyer_province","buyer_country","buyer_email","buyer_contact_number","buyer_similarity",
            "processor_identity_id",
        }
    )
    inv_cols: Set[str] = set(_invoice_columns())
    canonical_updates = dict(updates or {})
    if "payment_method" not in canonical_updates and "type_of_payment" in canonical_updates:
        canonical_updates["payment_method"] = canonical_updates.pop("type_of_payment")
    new_no = canonical_updates.get("invoice_number")
    payload = {k: v for k, v in canonical_updates.items() if k in allowed}
    _normalize_invoice_dates(payload)
    if "verified" in payload:
        flag = _bool_flag(payload["verified"])
        if flag is None:
            payload.pop("verified", None)
        else:
            payload["verified"] = flag
    if "contact_id" in payload and payload["contact_id"] not in (None, ""):
        try:
            payload["contact_id"] = int(payload["contact_id"])
        except Exception:
            pass
    if "own_similarity" in payload and payload["own_similarity"] not in (None, ""):
        try:
            payload["own_similarity"] = float(payload["own_similarity"])
        except Exception:
            pass
    for tok_field in ("input_tokens", "output_tokens"):
        if tok_field in payload:
            value = payload.get(tok_field)
            if value in (None, ""):
                payload.pop(tok_field, None)
            else:
                try:
                    payload[tok_field] = int(value)
                except Exception:
                    payload.pop(tok_field, None)
    contact_updates = {
        key[len("contact_"):]: val
        for key, val in canonical_updates.items()
        if key.startswith("contact_") and key not in {"contact_id", "contact_similarity"}
    }
    sb = _client()
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    if payload:
        if touch_updated_at:
            _touch_updated_at(payload, inv_cols)
        q = sb.table("invoices").update(payload).eq("id", invoice_id)
        for col, val in _context_filters("invoices", owner, processor):
            q = q.eq(col, val)
        q.execute()
    if new_no is not None:
        new_no = (str(new_no) or "").strip()
        if new_no and _table_has_column("invoice_items", "invoice_number"):
            try:
                items_update = sb.table("invoice_items").update({"invoice_number": new_no}).eq("invoice_id", invoice_id)
                for col, val in _context_filters("invoice_items", owner, processor):
                    items_update = items_update.eq(col, val)
                items_update.execute()
            except Exception: # pragma: no cover - logging only
                if has_request_context():
                    try:
                        current_app.logger.warning(
                            "Unable to propagate invoice_number for invoice_id %s -> %s",
                            invoice_id,
                            new_no,
                            exc_info=True,
                        )
                    except Exception:
                        pass
    updated_invoice = fetch_invoice_by_id(
        invoice_id,
        owner_id=owner,
        processor_id=processor,
    ) or {}
    contact_id = (
        payload.get("contact_id")
        if "contact_id" in payload and payload.get("contact_id") not in (None, "")
        else updated_invoice.get("contact_id")
    )
    if contact_updates and contact_id:
        _update_contact(
            contact_id,
            contact_updates,
            owner_id=owner,
            processor_id=processor,
            touch_updated_at=touch_updated_at,
        )
        updated_invoice = fetch_invoice_by_id(
            invoice_id,
            owner_id=owner,
            processor_id=processor,
        ) or updated_invoice
    return updated_invoice


def update_invoice_item(
    invoice_id: Any,
    line_number: int,
    updates: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    if invoice_id in (None, ""):
        raise ValueError("invoice_id is required")
    if line_number is None:
        raise ValueError("line_number is required")
    # Base item fields that are stored as direct columns
    base_item_fields = {"description","quantity","net_price","discount_rate","discount","net_total","vat_rate","gross_total","currency"}
    # Separate base fields from custom fields
    base_payload = {k: v for k, v in (updates or {}).items() if k in base_item_fields}
    custom_payload = {k: v for k, v in (updates or {}).items() if k not in base_item_fields}

    sb = _client()
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    # Discover item columns once for mapping and selection
    item_cols = set(_table_columns("invoice_items", [
        "line_number","description","quantity","net_price","discount","discount_rate","net_total","vat_rate","gross_total","invoice_id","custom_fields",
    ]))
    if "discount_rate" in item_cols and not _table_has_column("invoice_items", "discount_rate"):
        item_cols.discard("discount_rate")

    # Handle custom fields: merge with existing custom_fields JSONB
    if custom_payload and "custom_fields" in item_cols:
        # Fetch existing custom_fields
        existing_query = sb.table("invoice_items").select("custom_fields").eq("invoice_id", invoice_id).eq("line_number", int(line_number))
        for col, val in _context_filters("invoice_items", owner, processor):
            existing_query = existing_query.eq(col, val)
        existing_result = existing_query.limit(1).execute()
        existing_custom = {}
        if existing_result.data and existing_result.data[0]:
            existing_custom = existing_result.data[0].get("custom_fields") or {}
        # Merge new custom fields into existing
        merged_custom = {**existing_custom, **custom_payload}
        # Add to base payload for update
        base_payload["custom_fields"] = merged_custom

    if base_payload:
        db_update = dict(base_payload)
        if "discount_rate" in db_update and "discount_rate" not in {"custom_fields"}:
            if "discount_rate" in item_cols:
                pass
            elif "discount" in item_cols:
                value = db_update.pop("discount_rate")
                if "discount" not in db_update:
                    db_update["discount"] = value
            else:
                db_update.pop("discount_rate", None)
        update_query = sb.table("invoice_items").update(db_update).eq("invoice_id", invoice_id).eq("line_number", int(line_number))
        for col, val in _context_filters("invoice_items", owner, processor):
            update_query = update_query.eq(col, val)
        update_query.execute()
    # Build safe selection for returning the updated row
    proj: list[str] = []
    for c in ["line_number","description","quantity","net_price","discount_rate","net_total","vat_rate","gross_total","custom_fields"]:
        if c == "discount_rate":
            if "discount_rate" in item_cols:
                proj.append("discount_rate")
            elif "discount" in item_cols:
                proj.append("discount_rate:discount")
            continue
        if c in item_cols:
            proj.append(c)
    sel = ",".join(proj) if proj else "*"
    r_query = sb.table("invoice_items").select(sel).eq("invoice_id", invoice_id).eq("line_number", int(line_number))
    for col, val in _context_filters("invoice_items", owner, processor):
        r_query = r_query.eq(col, val)
    r = r_query.limit(1).execute()
    return (r.data or [{}])[0] or {}


def delete_invoice(
    invoice_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    delete_pdf: bool = True,
    prune_contact: bool = True,
) -> bool:
    if invoice_id in (None, ""):
        raise ValueError("invoice_id is required")
    sb = _client()
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    query = sb.table("invoices").select("id,invoice_number,contact_id,pdf_path").eq("id", invoice_id)
    for col, val in _context_filters("invoices", owner, processor):
        query = query.eq(col, val)
    res = query.limit(1).execute()
    rows = res.data or []
    if not rows:
        return False
    invoice = rows[0] or {}
    inv_id = invoice.get("id")
    contact_id = invoice.get("contact_id")
    pdf_path = invoice.get("pdf_path")
    # Delete line items linked by invoice_id
    try:
        if inv_id is not None:
            del_by_id = sb.table("invoice_items").delete().eq("invoice_id", inv_id)
            for col, val in _context_filters("invoice_items", owner, processor):
                del_by_id = del_by_id.eq(col, val)
            del_by_id.execute()
    except Exception:
        pass
    # Delete invoice row using id guard
    delete_query = sb.table("invoices").delete().eq("id", inv_id)
    for col, val in _context_filters("invoices", owner, processor):
        delete_query = delete_query.eq(col, val)
    delete_query.execute()
    if prune_contact:
        _delete_contact_if_unverified(
            contact_id,
            owner_id=owner,
            processor_id=processor,
            exclude_invoice_id=inv_id,
        )
    if delete_pdf:
        storage_delete_invoice_pdf(
            pdf_path,
            owner_id=owner,
            processor_id=processor,
        )
    return True


def fetch_all_verified(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    sb = _client()
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    order_col = _order_invoice_field()
    sel_cols = "invoice_number," + ("id" if order_col == "id" else "invoice_id") + ",verified"
    # Optimization: limit polling to the most recent invoices
    query = sb.table("invoices").select(sel_cols)
    for col, val in _context_filters("invoices", owner, processor):
        query = query.eq(col, val)
    r = query.order(order_col, desc=True).limit(1000).execute()
    return list(r.data or [])


def fetch_last_invoice_timestamp(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[str]:
    sb = _client()
    try:
        oid = _current_owner(owner_id)
        pid = _current_processor(processor_id)
    except RuntimeError:
        return None
    try:
        query = sb.table("invoices").select("created_at")
        query = _apply_context(query, owner_id=oid, processor_id=pid, table="invoices")
        resp = query.order("created_at", desc=True).limit(1).execute()
    except Exception:
        return None
    rows = resp.data or []
    if not rows:
        return None
    created_at = rows[0].get("created_at")
    return created_at if isinstance(created_at, str) else None


def fetch_last_invoice_bulk(
    processor_ids: List[str],
    owner_id: Optional[str] = None,
) -> Dict[str, str]:
    """Fetch the last invoice timestamp for multiple processors in one query."""
    owner = _current_owner(owner_id)
    if not processor_ids:
        return {}
        
    sb = _client()
    try:
        rpc_params = {"p_owner_id": owner}
        resp = sb.rpc("get_processors_last_invoice", rpc_params).execute()
        rows = list(resp.data or [])
    except Exception:
        # Fallback to individual fetches in case RPC fails/doesn't exist yet
        # though this shouldn't happen if migration runs correctly.
        return {}
        
    result = {}
    valid_ids = set(processor_ids)
    for row in rows:
        pid = str(row.get("processor_id"))
        ts = row.get("last_invoice_at")
        if pid in valid_ids and ts:
            result[pid] = ts
    return result


# Processor info helpers (moved from db.py)
def _processor_info_columns() -> List[str]:
    return _table_columns(
        "processor_info",
        [
            "id","processor_id","title","description","company_name","company_tax_id",
            "embedding","created_at","updated_at","owner_id"
        ],
    )


def _processor_info_pk() -> str:
    cols = set(_processor_info_columns())
    return "processor_id" if "processor_id" in cols else "id"


def fetch_primary_processor(*, owner_id: Optional[str] = None) -> Dict[str, Any]:
    """Return the most recently updated processor_info record (or {})."""
    sb = _client()
    owner = _current_owner(owner_id)
    cols = "*"
    order_col = "updated_at" if "updated_at" in _processor_info_columns() else _processor_info_pk()
    try:
        query = sb.table("processor_info").select(cols)
        for col, val in _context_filters("processor_info", owner, None):
            query = query.eq(col, val)
        resp = query.order(order_col, desc=True).limit(1).execute()
    except Exception:
        return {}
    rows = resp.data or []
    return dict(rows[0]) if rows else {}


def update_processor_embedding(
    record: Dict[str, Any],
    embedding: List[float],
    *,
    owner_id: Optional[str] = None,
) -> None:
    if not record or not embedding:
        return
    pk_col = _processor_info_pk()
    pk_val = record.get(pk_col)
    if pk_val in (None, ""):
        return
    try:
        sb = _client()
        owner = owner_id or record.get("owner_id")
        query = sb.table("processor_info").update({"embedding": embedding}).eq(pk_col, pk_val)
        for col, val in _context_filters("processor_info", owner, None):
            query = query.eq(col, val)
        query.execute()
    except Exception:
        pass


def check_duplicate_invoice(
    invoice_number: Optional[str],
    contact_id: Optional[str],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    exclude_invoice_id: Optional[int] = None,
    type_invoice: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Check if an invoice with the same number and contact already exists.

    Returns dict with:
        - is_duplicate: bool
        - duplicates: list of duplicate invoice records (if found)
    """
    result = {
        "is_duplicate": False,
        "duplicates": [],
    }

    if not invoice_number or not contact_id:
        return result

    try:
        sb = _client()
        owner = owner_id or _current_owner()
        processor = processor_id or _current_processor()

        query = (
            sb.table("invoices")
            .select("id,invoice_number,doc_name,issue_date,created_at,contact_id")
            .eq("invoice_number", invoice_number)
            .eq("contact_id", contact_id)
        )

        for col, val in _context_filters("invoices", owner, processor):
            query = query.eq(col, val)

        if type_invoice:
            query = query.eq("type_invoice", type_invoice)

        if exclude_invoice_id is not None:
            query = query.neq("id", exclude_invoice_id)

        response = query.execute()
        duplicates = response.data if response and hasattr(response, 'data') else []

        if duplicates:
            result["is_duplicate"] = True
            result["duplicates"] = duplicates

    except Exception as e:
        current_app.logger.error(f"Error checking duplicate invoice: {e}")

    return result
