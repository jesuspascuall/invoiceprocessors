from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .db_shared import (
    _apply_context,
    _bool_flag,
    _client,
    _context_filters,
    _current_owner,
    _current_processor,
    _norm,
    _parse_int,
    _table_columns,
    _touch_updated_at,
)

CONTACT_FIELDS = "id,name,tax_id,address,created_at,updated_at,contact_number,email,city,postal_code,province,country,search_text,verified,processor_id,owner_id,archivado,custom_fields"

# Contact address fields controlled by the "Address" toggle
CONTACT_ADDRESS_SUFFIXES: tuple[str, ...] = (
    "address",
    "city",
    "postal_code",
    "province",
    "country",
)
CONTACT_ADDRESS_FULL_KEY = "contact_full_address"
CONTACT_ADDRESS_COMPONENT_FIELDS: tuple[str, ...] = tuple(
    f"contact_{suffix}" for suffix in CONTACT_ADDRESS_SUFFIXES
)
CONTACT_ADDRESS_ALL_FIELDS: tuple[str, ...] = (
    CONTACT_ADDRESS_FULL_KEY,
    *CONTACT_ADDRESS_COMPONENT_FIELDS,
)


class ContactDeleteError(RuntimeError):
    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(message or code)
        self.code = code


class ContactInUseError(ContactDeleteError):
    """Raised when attempting to remove a contact that still has linked invoices."""


class ContactArchiveError(ContactDeleteError):
    """Raised when archiving or restoring a contact fails."""


def _contact_columns() -> List[str]:
    return _table_columns(
        "contacts",
        [
            "id","name","tax_id","address","created_at","verified","updated_at",
            "contact_number","email","city","postal_code","province","country",
            "search_text","embedding","name_embedding","owner_id","processor_id",
            "archivado","custom_fields"
        ],
    )


def _prepare_contact_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    payload: Dict[str, Any] = {}
    payload["name"] = _norm(raw.get("name")) or None
    payload["tax_id"] = (_norm(raw.get("tax_id")) or None)
    payload["address"] = _norm(raw.get("address")) or None
    payload["city"] = _norm(raw.get("city")) or None
    postal = raw.get("postal_code")
    payload["postal_code"] = _parse_int(postal)
    payload["province"] = _norm(raw.get("province")) or None
    payload["country"] = _norm(raw.get("country")) or None
    payload["email"] = (_norm(raw.get("email")) or None)
    payload["contact_number"] = _parse_int(raw.get("contact_number"))
    if "verified" in raw:
        flag = _bool_flag(raw.get("verified"))
        if flag is not None:
            payload["verified"] = flag
    if "search_text" in raw and raw.get("search_text"):
        payload["search_text"] = str(raw.get("search_text"))
    if "embedding" in raw and raw.get("embedding"):
        payload["embedding"] = raw.get("embedding")
    if "name_embedding" in raw and raw.get("name_embedding"):
        payload["name_embedding"] = raw.get("name_embedding")
    # Handle custom_fields JSONB
    if "custom_fields" in raw and raw.get("custom_fields"):
        cf = raw.get("custom_fields")
        if isinstance(cf, dict):
            payload["custom_fields"] = cf
    return {k: v for k, v in payload.items() if v not in (None, "")}


def _ensure_party(
    table: str,
    raw_data: Dict[str, Any],
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> tuple[Any | None, bool]:
    """Ensure a supplier/customer exists and update it with provided data."""
    if not raw_data:
        return None, False
    prepared = _prepare_contact_payload(raw_data)
    name = prepared.get("name")
    tax_id = prepared.get("tax_id")
    if not (name or tax_id):
        return None, False
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    cols = set(_contact_columns())
    table_name = "contacts"
    filters = _context_filters(table_name, owner, processor)

    def _with_filters(query):
        for col, val in filters:
            query = query.eq(col, val)
        return query

    target_id: Any | None = None
    if tax_id:
        query = _with_filters(sb.table(table_name).select("id"))
        query = query.eq("tax_id", tax_id)
        if "archivado" in cols:
            query = query.is_("archivado", None)
        res = query.limit(1).execute()
        if res.data:
            target_id = res.data[0].get("id")
    if target_id is None and name and "name" in cols:
        try:
            query = _with_filters(sb.table(table_name).select("id"))
            query = query.ilike("name", name)
            if "archivado" in cols:
                query = query.is_("archivado", None)
            res = query.limit(1).execute()
            if res.data:
                target_id = res.data[0].get("id")
        except Exception:
            target_id = None
    if target_id is None:
        insert_payload: Dict[str, Any] = {}
        for key in (
            "name","tax_id","address","city","postal_code","province","country",
            "email","contact_number","verified","search_text","embedding","name_embedding",
            "custom_fields"
        ):
            if key in cols and prepared.get(key) is not None:
                insert_payload[key] = prepared[key]
        if "verified" in cols and "verified" not in insert_payload:
            insert_payload["verified"] = False
        if "owner_id" in cols:
            insert_payload["owner_id"] = owner
        if "processor_id" in cols:
            insert_payload["processor_id"] = processor
        if not insert_payload:
            return None, False
        res = sb.table(table_name).insert(insert_payload).execute()
        inserted = (res.data or [{}])[0]
        return inserted.get("id"), True

    update_payload: Dict[str, Any] = {}
    for key in (
        "name","tax_id","address","city","postal_code","province","country",
        "email","contact_number","verified","search_text","embedding","name_embedding",
        "custom_fields"
    ):
        if key not in cols:
            continue
        val = prepared.get(key)
        if val is not None:
            update_payload[key] = val
    if update_payload:
        try:
            query = sb.table(table_name).update(update_payload).eq("id", target_id)
            for col, val in filters:
                query = query.eq(col, val)
            query.execute()
        except Exception:
            pass
    return target_id, False


def ensure_contact(
    raw_data: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[Any | None, bool]:
    """Public wrapper to create/update a contact in the unified table."""
    return _ensure_party(
        "contacts",
        raw_data,
        owner_id=owner_id,
        processor_id=processor_id,
    )


def _insert_contact_record(
    raw_data: Dict[str, Any],
    *,
    verified_status: bool = True,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert a brand-new contact row and return the created record."""
    prepared = _prepare_contact_payload(raw_data)
    name = prepared.get("name")
    tax_id = prepared.get("tax_id")
    if not tax_id:
        raise ValueError("Contact requires a tax_id")
    if not name:
        raise ValueError("Contact requires a name")
    cols = set(_contact_columns())
    if not cols:
        raise RuntimeError("The contacts table is not available")
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    payload: Dict[str, Any] = {}
    for key in (
        "name","tax_id","address","city","postal_code","province","country",
        "email","contact_number","search_text","embedding","name_embedding",
        "custom_fields"
    ):
        if key in cols and prepared.get(key) is not None:
            payload[key] = prepared[key]
    if "verified" in cols:
        status_flag = _bool_flag(prepared.get("verified"))
        if status_flag is None:
            status_flag = bool(verified_status)
        payload["verified"] = status_flag
    if "owner_id" in cols:
        payload["owner_id"] = owner
    if "processor_id" in cols:
        payload["processor_id"] = processor
    sb = _client()

    # If a contact with the same tax_id already exists reuse it instead of raising an error.
    if tax_id:
        try:
            existing_query = _apply_context(
                sb.table("contacts").select(CONTACT_FIELDS),
                owner_id=owner,
                processor_id=processor,
                table="contacts",
            ).eq("tax_id", tax_id)
            if "archivado" in cols:
                existing_query = existing_query.is_("archivado", None)
            existing_res = existing_query.limit(1).execute()
        except Exception:  # pylint: disable=broad-except
            existing_res = None
        existing_rows = (existing_res.data if existing_res else None) or []
        if existing_rows:
            existing = dict(existing_rows[0] or {})
            contact_id = existing.get("id")
            update_payload: Dict[str, Any] = {}
            for key, val in payload.items():
                if key == "tax_id":
                    continue
                if val is None:
                    continue
                if existing.get(key) != val:
                    update_payload[key] = val
            if "verified" in cols:
                desired_flag = _bool_flag(prepared.get("verified"))
                existing_flag = _bool_flag(existing.get("verified"))
                if desired_flag is not None and existing_flag != desired_flag:
                    update_payload["verified"] = desired_flag
            if update_payload and contact_id is not None:
                try:
                    query = sb.table("contacts").update(update_payload).eq("id", contact_id)
                    for col, val in _context_filters("contacts", owner, processor):
                        query = query.eq(col, val)
                    query.execute()
                    existing.update(update_payload)
                except Exception:  # pylint: disable=broad-except
                    pass
            return existing

    try:
        res = sb.table("contacts").insert(payload).execute()
    except Exception as exc:  # pylint: disable=broad-except
        from .db_exceptions import is_duplicate_error
        # Si el fallo proviene de un duplicado de tax_id, recuperamos el registro existente.
        if tax_id and is_duplicate_error(exc):
            lookup = (
                _apply_context(
                    sb.table("contacts").select(CONTACT_FIELDS),
                    owner_id=owner,
                    processor_id=processor,
                    table="contacts",
                )
                .eq("tax_id", tax_id)
            )
            if "archivado" in cols:
                lookup = lookup.is_("archivado", None)
            lookup = lookup.limit(1).execute()
            row = (lookup.data or [{}])[0]
            if row:
                return dict(row or {})
        raise ValueError("We couldn't create the contact") from exc
    rows = res.data or [{}]
    return dict(rows[0] or {})


def create_contact(
    contact_data: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    verified_status: bool = True,
) -> Dict[str, Any]:
    """Create a contact independently of any invoice."""
    return _insert_contact_record(
        contact_data,
        verified_status=verified_status,
        owner_id=owner_id,
        processor_id=processor_id,
    )


def create_contact_for_invoice(
    invoice_id: Any,
    contact_data: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Create a verified contact and assign it to the invoice, returning (invoice, contact)."""
    # Local import to avoid circular dependency
    from .db_invoice import update_invoice

    if invoice_id in (None, ""):
        raise ValueError("invoice_id is required")
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    inserted = _insert_contact_record(
        contact_data,
        verified_status=True,
        owner_id=owner,
        processor_id=processor,
    )
    contact_id = inserted.get("id")
    if contact_id in (None, ""):
        raise RuntimeError("We couldn't create the contact")
    try:
        contact_id_int = int(contact_id)
    except Exception:
        contact_id_int = contact_id
    update_payload = {
        "contact_id": contact_id_int,
        "contact_similarity": None,
        "own_similarity": None,
    }
    updated_invoice = update_invoice(
        invoice_id,
        update_payload,
        owner_id=owner,
        processor_id=processor,
    )
    return updated_invoice, inserted


def reuse_contact_for_invoice(
    invoice_id: Any,
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Assign an existing verified contact to the invoice, removing the previous unverified link."""
    # Local imports
    from .db_invoice import update_invoice, fetch_invoice_by_id

    if invoice_id in (None, ""):
        raise ValueError("invoice_id is required")
    if contact_id in (None, ""):
        raise ValueError("contact_id is required")

    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    try:
        contact_query = sb.table("contacts").select(
            "id,name,tax_id,address,email,contact_number,city,postal_code,province,country,verified"
        ).eq("id", contact_id)
        for col, val in _context_filters("contacts", owner, processor):
            contact_query = contact_query.eq(col, val)
        contact_res = contact_query.limit(1).execute()
    except Exception as exc:
        raise RuntimeError("We couldn't load the contact") from exc
    contact_rows = contact_res.data or []
    if not contact_rows:
        raise ValueError("Contact not found")
    contact = dict(contact_rows[0])
    verified_flag = _bool_flag(contact.get("verified"))
    if verified_flag is not True:
        raise ValueError("The selected contact is not verified")

    try:
        invoice_query = sb.table("invoices").select("id,contact_id")
        for col, val in _context_filters("invoices", owner, processor):
            invoice_query = invoice_query.eq(col, val)
        invoice_res = invoice_query.eq("id", invoice_id).limit(1).execute()
    except Exception as exc:
        raise RuntimeError("We couldn't load the invoice") from exc
    invoice_rows = invoice_res.data or []
    if not invoice_rows:
        raise ValueError("Invoice not found")
    invoice_entry = dict(invoice_rows[0] or {})
    prev_contact_id = invoice_entry.get("contact_id")

    try:
        target_contact_id = int(contact.get("id"))
    except Exception:
        target_contact_id = contact.get("id")

    update_payload = {
        "contact_id": target_contact_id,
        "contact_similarity": None,
        "own_similarity": None,
    }
    update_invoice(
        invoice_id,
        update_payload,
        owner_id=owner,
        processor_id=processor,
    )

    # Remove the previous unverified contact if it becomes orphaned.
    if prev_contact_id not in (None, ""):
        try:
            prev_comp = int(prev_contact_id)
        except Exception:
            prev_comp = prev_contact_id
        if prev_comp != target_contact_id:
            _delete_contact_if_unverified(
                prev_contact_id,
                exclude_invoice_id=invoice_id,
                owner_id=owner,
                processor_id=processor,
            )

    updated_invoice = fetch_invoice_by_id(
        invoice_id,
        owner_id=owner,
        processor_id=processor,
    ) or {}
    return updated_invoice, contact


def fetch_contact_by_id(
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a single contact by id or an empty dict if not found."""
    if contact_id in (None, ""):
        return {}
    cid = contact_id
    if isinstance(cid, str):
        cid = cid.strip()
        if not cid:
            return {}
    try:
        cid_int = int(cid)
    except (TypeError, ValueError):
        cid_int = cid
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    try:
        query = sb.table("contacts").select(
            "id,name,tax_id,address,email,contact_number,city,postal_code,province,country,verified,archivado,created_at,updated_at,custom_fields"
        ).eq("id", cid_int)
        for col, val in _context_filters("contacts", owner, processor):
            query = query.eq(col, val)
        resp = query.limit(1).execute()
    except Exception:
        return {}
    rows = resp.data or []
    return dict(rows[0]) if rows else {}


def _set_contact_archive_state(
    contact_id: Any,
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
    archived: bool,
) -> bool:
    if contact_id in (None, ""):
        raise ValueError("contact_id is required")
    cols = set(_contact_columns())
    if "archivado" not in cols:
        raise ContactArchiveError("contact_archive_not_supported", "Contacts table does not support archiving.")
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    cid = contact_id
    if isinstance(cid, str):
        cid = cid.strip()
        if not cid:
            raise ValueError("contact_id is required")
    try:
        cid_int = int(cid)
    except (TypeError, ValueError):
        cid_int = cid
    sb = _client()
    try:
        query = sb.table("contacts").select("id,archivado").eq("id", cid_int)
        for col, val in _context_filters("contacts", owner, processor):
            query = query.eq(col, val)
        res = query.limit(1).execute()
    except Exception as exc:  # pragma: no cover - network call
        raise ContactArchiveError("contact_lookup_failed", str(exc)) from exc
    rows = res.data or []
    if not rows:
        return False
    row = rows[0] or {}
    contact_db_id = row.get("id")
    if contact_db_id in (None, ""):
        return False
    current_flag = row.get("archivado")
    desired_value = True if archived else None
    if archived:
        if current_flag is True:
            return True
        error_code = "contact_archive_failed"
    else:
        if current_flag in (None, False):
            return True
        error_code = "contact_unarchive_failed"
    update_payload: Dict[str, Any] = {"archivado": desired_value}
    if "updated_at" in cols:
        _touch_updated_at(update_payload, cols)
    try:
        update_query = sb.table("contacts").update(update_payload).eq("id", contact_db_id)
        for col, val in _context_filters("contacts", owner, processor):
            update_query = update_query.eq(col, val)
        update_query.execute()
    except Exception as exc:  # pragma: no cover - network call
        raise ContactArchiveError(error_code, str(exc)) from exc
    return True


def archive_contact(
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """Archive a contact so it no longer participates in searches or listings."""
    return _set_contact_archive_state(
        contact_id,
        owner_id=owner_id,
        processor_id=processor_id,
        archived=True,
    )


def unarchive_contact(
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """Restore an archived contact (archivado -> null)."""
    return _set_contact_archive_state(
        contact_id,
        owner_id=owner_id,
        processor_id=processor_id,
        archived=False,
    )


def update_contact_fields(
    contact_id: Any,
    updates: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Persist contact field updates and return the refreshed contact."""
    if updates is None:
        updates = {}
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    _update_contact(
        contact_id,
        updates,
        owner_id=owner,
        processor_id=processor,
        touch_updated_at=True,
    )
    return fetch_contact_by_id(contact_id, owner_id=owner, processor_id=processor)


def fetch_verified_contacts(
    limit: int = 300,
    offset: int = 0,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return verified contacts for the contacts tab in the UI."""
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    cols = "id,name,tax_id,created_at"
    try:
        query = sb.table("contacts").select(cols).eq("verified", True).is_("archivado", None)
        for col, val in _context_filters("contacts", owner, processor):
            query = query.eq(col, val)
        rs = query.order("name").range(offset, max(offset, offset + limit - 1)).execute()
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    for row in (rs.data or []):
        entry = dict(row)
        entry["type"] = "contact"
        out.append(entry)
    out.sort(key=lambda r: (r.get("name") or "").upper())
    return out


def fetch_archived_contacts(
    limit: int = 300,
    offset: int = 0,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return logically archived contacts for the secondary UI list."""
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    cols = "id,name,tax_id,created_at,updated_at"
    try:
        query = (
            sb.table("contacts")
            .select(cols)
            .eq("archivado", True)
            .eq("verified", True)
        )
        for col, val in _context_filters("contacts", owner, processor):
            query = query.eq(col, val)
        rs = query.order("updated_at", desc=True).range(offset, max(offset, offset + limit - 1)).execute()
    except Exception:
        return []
    out: List[Dict[str, Any]] = []
    for row in (rs.data or []):
        entry = dict(row)
        entry["type"] = "contact_archived"
        out.append(entry)
    return out


def search_verified_contacts(
    name_fragment: Optional[str] = None,
    tax_fragment: Optional[str] = None,
    limit: int = 6,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return up to three verified contacts (2 name matches, 1 tax match) for suggestions."""

    name_fragment = (name_fragment or "").strip()
    tax_fragment = (tax_fragment or "").strip()
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    if not name_fragment and not tax_fragment:
        return []

    try:
        total_limit = max(1, min(int(limit), 3))
    except Exception:
        total_limit = 3

    sb = _client()
    cols = "id,name,tax_id,address,email,contact_number,city,postal_code,province,country,verified"

    def _to_entry(row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": row.get("id"),
            "name": row.get("name"),
            "tax_id": row.get("tax_id"),
            "address": row.get("address"),
            "email": row.get("email"),
            "contact_number": row.get("contact_number"),
            "city": row.get("city"),
            "postal_code": row.get("postal_code"),
            "province": row.get("province"),
            "country": row.get("country"),
        }

    def _fetch_candidates(filter_exprs: List[str], fetch_cap: int) -> List[Dict[str, Any]]:
        if not filter_exprs or fetch_cap <= 0:
            return []
        try:
            query = sb.table("contacts").select(cols).eq("verified", True).is_("archivado", None)
            for col, val in _context_filters("contacts", owner, processor):
                query = query.eq(col, val)
            resp = (
                query
                .or_(",".join(dict.fromkeys(filter_exprs)))
                .limit(min(max(fetch_cap * 4, fetch_cap), 40))
                .execute()
            )
        except Exception:
            return []
        return resp.data or []

    def _score_name(row: Dict[str, Any], tokens: List[str]) -> int:
        if not tokens:
            return -1
        name_value = (row.get("name") or "").lower()
        if not name_value:
            return -1
        norm_value = re.sub(r"\s+", " ", name_value).strip()
        score = 0
        joined = " ".join(tokens)
        if joined and norm_value == joined:
            score += 180
        for idx, token in enumerate(tokens):
            if not token:
                continue
            if norm_value.startswith(token):
                score += 70 if idx == 0 else 55
            elif token in norm_value:
                score += 30
        return score if score > 0 else -1

    def _score_tax(row: Dict[str, Any], queries: List[str]) -> int:
        if not queries:
            return -1
        raw = (row.get("tax_id") or "").lower()
        if not raw:
            return -1
        compact = re.sub(r"[^0-9a-z]", "", raw)
        score = 0
        for query in queries:
            if not query:
                continue
            if raw == query or compact == query:
                score = max(score, 240)
                continue
            if raw.startswith(query) or compact.startswith(query):
                score = max(score, 170)
            elif query in raw or query in compact:
                score = max(score, 120)
        return score if score > 0 else -1

    suggestions: List[Dict[str, Any]] = []
    seen: Set[Any] = set()

    # Name-based matches (up to two)
    if name_fragment and total_limit > 0:
        raw_parts = re.split(r"[\s,;]+", name_fragment)
        tokens = [part.strip().lower() for part in raw_parts if part.strip()]
        if not tokens:
            tokens = [name_fragment.lower()]
        name_filters: List[str] = []
        for part in raw_parts:
            safe = part.strip().replace("%", "")
            if safe:
                name_filters.append(f"name.ilike.%{safe}%")
        if not name_filters:
            safe = name_fragment.replace("%", "")
            if safe:
                name_filters.append(f"name.ilike.%{safe}%")
        max_name = min(2, total_limit)
        name_rows = _fetch_candidates(name_filters, max_name)
        scored_name = []
        for row in name_rows:
            score = _score_name(row, tokens)
            if score < 0:
                continue
            scored_name.append((score, row))
        scored_name.sort(key=lambda item: item[0], reverse=True)
        added = 0
        for _, row in scored_name:
            entry = _to_entry(row)
            entry_id = entry.get("id")
            if entry_id in seen:
                continue
            suggestions.append(entry)
            seen.add(entry_id)
            added += 1
            if added >= max_name or len(suggestions) >= total_limit:
                break

    # Tax-based matches (up to one)
    remaining = total_limit - len(suggestions)
    if tax_fragment and remaining > 0:
        safe_tax = tax_fragment.replace("%", "").strip()
        if safe_tax:
            tax_filters = [f"tax_id.ilike.%{safe_tax}%"]
        else:
            tax_filters = []
        compact_tax = re.sub(r"[^0-9A-Za-z]", "", safe_tax)
        tax_queries: List[str] = []
        if compact_tax:
            tax_filters.append(f"tax_id.ilike.%{compact_tax}%")
            tax_queries.append(compact_tax.lower())
        if safe_tax:
            lower = safe_tax.lower()
            if lower and lower not in tax_queries:
                tax_queries.append(lower)
        max_tax = min(1, remaining)
        tax_rows = _fetch_candidates(tax_filters, max_tax)
        scored_tax = []
        for row in tax_rows:
            score = _score_tax(row, tax_queries)
            if score < 0:
                continue
            scored_tax.append((score, row))
        scored_tax.sort(key=lambda item: item[0], reverse=True)
        added = 0
        for _, row in scored_tax:
            entry = _to_entry(row)
            entry_id = entry.get("id")
            if entry_id in seen:
                continue
            suggestions.append(entry)
            seen.add(entry_id)
            added += 1
            if added >= max_tax or len(suggestions) >= total_limit:
                break

    return suggestions


def _update_contact(
    contact_id: Any,
    updates: Dict[str, Any],
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
    touch_updated_at: bool = False,
) -> None:
    if contact_id in (None, ""):
        return
    cols = set(_contact_columns())
    if not cols:
        return
    mapping = {
        "name": "name",
        "tax_id": "tax_id",
        "email": "email",
        "number": "contact_number",
        "contact_number": "contact_number",
        "address": "address",
        "city": "city",
        "province": "province",
        "country": "country",
        "postal_code": "postal_code",
    }
    payload: Dict[str, Any] = {}
    for key, value in (updates or {}).items():
        dest = mapping.get(key)
        if not dest or dest not in cols:
            continue
        if dest in {"postal_code", "contact_number"}:
            parsed = _parse_int(value)
            if parsed is not None:
                payload[dest] = parsed
        else:
            normed = _norm(value)
            if normed:
                payload[dest] = normed
    if not payload:
        return
    if touch_updated_at:
        _touch_updated_at(payload, cols)
    try:
        sb = _client()
        query = sb.table("contacts").update(payload).eq("id", contact_id)
        for col, val in _context_filters("contacts", owner_id, processor_id):
            query = query.eq(col, val)
        query.execute()
    except Exception:
        pass


def _ensure_contact_verified(
    contact_id: Any,
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> None:
    if contact_id in (None, ""):
        return
    if "verified" not in set(_contact_columns()):
        return
    try:
        sb = _client()
        query = sb.table("contacts").update({"verified": True}).eq("id", contact_id)
        for col, val in _context_filters("contacts", owner_id, processor_id):
            query = query.eq(col, val)
        query.execute()
    except Exception:
        pass


def _delete_contact_if_unverified(
    contact_id: Any,
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
    exclude_invoice_id: Any = None,
) -> None:
    if contact_id in (None, ""):
        return
    if "verified" not in set(_contact_columns()):
        return
    try:
        sb = _client()
        query = sb.table("contacts").select("id,verified").eq("id", contact_id)
        for col, val in _context_filters("contacts", owner_id, processor_id):
            query = query.eq(col, val)
        res = query.limit(1).execute()
        data = res.data or []
        if not data:
            return
        row = data[0] or {}
        if _bool_flag(row.get("verified")) is True:
            return
        query = sb.table("invoices").select("id").eq("contact_id", contact_id).limit(1)
        for col, val in _context_filters("invoices", owner_id, processor_id):
            query = query.eq(col, val)
        if exclude_invoice_id is not None:
            query = query.neq("id", exclude_invoice_id)
        linked = query.execute()
        if linked.data:
            return
        delete_query = sb.table("contacts").delete().eq("id", contact_id)
        for col, val in _context_filters("contacts", owner_id, processor_id):
            delete_query = delete_query.eq(col, val)
        delete_query.execute()
    except Exception:
        pass


def delete_contact(
    contact_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """Permanently remove a contact. Fails if linked to invoices (caller should handle that)."""
    if contact_id in (None, ""):
        return False
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    try:
        # We assume if it's linked, the DB or RLS might block it, or we check manually.
        # Ideally, we check invoices first as per _delete_contact_if_unverified logic but strict.
        # For this generic delete, let's try to delete. If valid invoices exist, it might fail if foreign keys exist,
        # but Supabase usually protects. If explicit check needed:
        invoice_query = sb.table("invoices").select("id").eq("contact_id", contact_id).limit(1)
        for col, val in _context_filters("invoices", owner, processor):
            invoice_query = invoice_query.eq(col, val)
        linked = invoice_query.execute()
        if linked.data:
            # Cannot delete if linked
            return False

        query = sb.table("contacts").delete().eq("id", contact_id)
        for col, val in _context_filters("contacts", owner, processor):
            query = query.eq(col, val)
        res = query.execute()
        return bool(res.data)
    except Exception as e:
        from .db_exceptions import is_foreign_key_violation
        # If FK violation, it means contact is still referenced by invoices
        # despite our check - could be race condition or RLS issue
        if is_foreign_key_violation(e):
            return False
        # Log other errors but don't fail silently
        print(f"Warning: Unexpected error deleting contact {contact_id}: {e}")
        return False


def fetch_contacts_paginated(
    limit: int,
    offset: int = 0,
    search: Optional[str] = None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Return (contacts, total_count) tuple."""
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()
    
    # Base query for verified, non-archived contacts
    query = sb.table("contacts").select("*", count="exact")
    
    # Logic for archived: show if NULL or FALSE.
    # explicit OR filter for (archivado is null OR archivado = false)
    query = query.eq("verified", True).or_("archivado.is.null,archivado.eq.false")
    
    for col, val in _context_filters("contacts", owner, processor):
        query = query.eq(col, val)
        
    if search:
        s = search.strip()
        if s:
            op = f"name.ilike.%{s}%,tax_id.ilike.%{s}%,email.ilike.%{s}%"
            query = query.or_(op)

    try:
        # Order by updated_at desc usually, or name asc
        res = query.order("name").range(offset, offset + limit - 1).execute()
        rows = res.data or []
        count = res.count if res.count is not None else len(rows)
        return rows, count
    except Exception:
        return [], 0


def search_contacts(
    q: str,
    limit: int = 20,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Wrapper for search_verified_contacts matching the contacts.py expected signature."""
    return search_verified_contacts(
        name_fragment=q,
        tax_fragment=q,
        limit=limit,
        owner_id=owner_id,
        processor_id=processor_id,
    )


def update_contact_custom_fields(
    contact_id: Any,
    custom_fields: Dict[str, Any],
    *,
    merge: bool = True,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """
    Update the custom_fields JSONB column of a contact.

    Args:
        contact_id: The contact ID
        custom_fields: Dictionary of custom field values to set/merge
        merge: If True, merge with existing custom_fields. If False, replace entirely.
        owner_id: Optional owner ID override
        processor_id: Optional processor ID override

    Returns:
        True if update was successful, False otherwise
    """
    if contact_id in (None, ""):
        return False
    cols = set(_contact_columns())
    if "custom_fields" not in cols:
        return False
    if not custom_fields or not isinstance(custom_fields, dict):
        return False

    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)
    sb = _client()

    try:
        cid_int = int(contact_id)
    except (TypeError, ValueError):
        cid_int = contact_id

    try:
        if merge:
            # Fetch existing custom_fields and merge
            existing_query = sb.table("contacts").select("custom_fields").eq("id", cid_int)
            for col, val in _context_filters("contacts", owner, processor):
                existing_query = existing_query.eq(col, val)
            existing_res = existing_query.limit(1).execute()

            existing_cf = {}
            if existing_res.data:
                existing_cf = existing_res.data[0].get("custom_fields") or {}

            # Merge new fields into existing
            merged = {**existing_cf, **custom_fields}
            payload = {"custom_fields": merged}
        else:
            payload = {"custom_fields": custom_fields}

        _touch_updated_at(payload, cols)

        update_query = sb.table("contacts").update(payload).eq("id", cid_int)
        for col, val in _context_filters("contacts", owner, processor):
            update_query = update_query.eq(col, val)
        update_query.execute()
        return True
    except Exception:
        return False


# Aliases
insert_contact = create_contact
update_contact = update_contact_fields
