from __future__ import annotations

import math
import os
import re
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv
from flask import g, has_request_context
from openai import OpenAI

from . import db as db_service
from .normalization import (
    normalize_boolean as _truthy_flag,
    coerce_embedding as _coerce_embedding,
    normalize_string as _norm,
    extract_int_digits as _parse_int,
    normalize_boolean as _bool_flag,
)


COMPANY_SIMILARITY_THRESHOLD = 1.75
CONTACT_SIMILARITY_THRESHOLD = 1.75
CONTACT_NAME_SIMILARITY_THRESHOLD = 1.8
CONTACT_LITERAL_MATCH_SIMILARITY = 1.99

# Optimized contact fields - excludes large embedding vectors
CONTACT_FIELDS = db_service.CONTACT_FIELDS


# --- Context Helpers (Copied/Adapted) ---

def _resolve_context(
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    owner = (owner_id or "").strip() or None
    processor = (processor_id or "").strip() or None
    if has_request_context():
        if owner is None:
            owner = getattr(g, "supabase_owner_id", None)
        if processor is None:
            processor = getattr(g, "supabase_processor_id", None)
    return owner, processor


def _current_owner(owner_id: Optional[str] = None, *, required: bool = True) -> Optional[str]:
    oid = (owner_id or "").strip() if owner_id else None
    if not oid:
        # Re-implementing logic to access global context directly
        if has_request_context():
            ctx_owner = getattr(g, "supabase_owner_id", None)
            oid = (ctx_owner or "").strip() if ctx_owner else None
    if required and not oid:
        raise RuntimeError("owner_id is required in the current context")
    return oid or None


def _current_processor(processor_id: Optional[str] = None, *, required: bool = True) -> Optional[str]:
    pid = (processor_id or "").strip() if processor_id else None
    if not pid:
        if has_request_context():
            ctx_proc = getattr(g, "supabase_processor_id", None)
            pid = (ctx_proc or "").strip() if ctx_proc else None
    if required and not pid:
        raise RuntimeError("processor_id is required in the current context")
    return pid or None


def _context_filters(table: Optional[str], owner_id: Optional[str], processor_id: Optional[str]) -> List[Tuple[str, str]]:
    # Simply applying standard filters, assuming columns exist for contacts/invoices contexts
    # If more complex column checking is needed, we might rely on db_service or try/except block in queries
    filters: List[Tuple[str, str]] = []
    # Note: We skip the _table_columns check here to avoid circular dep complexity or code duplication. 
    # Most tables we touch here (contacts) have these columns.
    if owner_id:
        filters.append(("owner_id", owner_id))
    if processor_id:
        filters.append(("processor_id", processor_id))
    return filters


def _apply_context_filters(query, *, owner_id: Optional[str] = None, processor_id: Optional[str] = None):
    # Helper to apply filters
    for col, val in _context_filters(None, owner_id, processor_id):
        query = query.eq(col, val)
    return query


# --- Contact DB Logic ---

def _contact_columns() -> List[str]:
    # Hardcoded fallback list, good enough for "contacts"
    return [
        "id","name","tax_id","address","created_at","verified","updated_at",
        "contact_number","email","city","postal_code","province","country",
        "search_text","embedding","owner_id","processor_id",
        "archivado"
    ]


def vector_match(
    table: str,
    query_embedding: List[float],
    threshold: float = 1.75,
    top_k: int = 1,
    rpc_name: str = "match_contacts",
    enforce_threshold: bool = True,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Use RPC match_contacts to find the nearest verified contact by embedding."""
    if not query_embedding:
        return None
    _ = table
    sb = db_service.supabase_client()
    try:
        owner = _current_owner(owner_id, required=False)
        processor = _current_processor(processor_id, required=False)
        params = {
            "query_embedding": query_embedding,
            "match_count": int(top_k or 1),
            "match_threshold": float(threshold if enforce_threshold else 0.0),
        }
        if owner:
            params["p_owner_id"] = owner
        if processor:
            params["p_processor_id"] = processor
        r = sb.rpc(rpc_name, params).execute()
        rows = r.data or []
        filtered_rows: List[Dict[str, Any]] = []
        for candidate in rows:
            if candidate.get("archivado") is not None:
                continue
            if _bool_flag(candidate.get("verified")) is not True:
                continue
            filtered_rows.append(candidate)
        if not filtered_rows:
            return None
        top = filtered_rows[0]
        sim = float(top.get("similarity") or 0.0)
        if enforce_threshold and sim < float(threshold):
            return None
        return top
    except Exception:
        return None


def find_invoice_contact_by_name(
    name: str,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return the latest verified, non-archived contact matching the literal name."""
    normalized = _norm(name)
    if not normalized:
        return None

    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    sb = db_service.supabase_client()
    
    seen: Set[str] = set()
    candidates: List[str] = []

    def _add_candidate(value: str) -> None:
        candidate = (value or "").strip()
        if not candidate or candidate in seen:
            return
        seen.add(candidate)
        candidates.append(candidate)

    collapsed = re.sub(r"\s+", " ", normalized)
    _add_candidate(normalized)
    _add_candidate(collapsed)
    _add_candidate(normalized.upper())
    _add_candidate(collapsed.upper())

    if not candidates:
        return None

    for candidate in candidates:
        try:
            query = sb.table("contacts").select(CONTACT_FIELDS)
            query = _apply_context_filters(query, owner_id=owner, processor_id=processor)
            query = query.eq("verified", True)
            query = query.is_("archivado", None)
            query = query.eq("name", candidate)
            # Order by updated_at if possible, defaulting to simple select
            # We assume updated_at exists in CONTACT_FIELDS
            query = query.order("updated_at", desc=True)
            result = query.limit(5).execute()
        except Exception:
            continue
        rows = result.data or []
        for row in rows:
            if _bool_flag(row.get("verified")) is not True:
                continue
            if row.get("archivado") is not None:
                continue
            return dict(row)
    return None


def find_invoice_contact_by_tax_id(
    tax_id: str,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return the latest verified contact linked to an invoice with the given tax_id."""
    normalized = _norm(tax_id)
    if not normalized:
        return None
    sb = db_service.supabase_client()
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    
    # We search invoices to find a contact linked to this tax_id
    search_cols = ["contact_tax_id", "seller_tax_id", "buyer_tax_id"]
    
    select_fields = ["contact_id", "id", "created_at", "updated_at"]
    # Add search cols to selection to be safe? Not strictly needed if we query by them.
    
    select_expr = ",".join(select_fields + search_cols)
    
    candidates: List[str] = []
    upper = normalized.upper()
    compact = re.sub(r"[^0-9A-Z]", "", upper)
    for value in (normalized, upper, compact):
        if value and value not in candidates:
            candidates.append(value)
            
    seen_invoice_ids: Set[Any] = set()
    rows: List[Dict[str, Any]] = []

    def _fetch(column: str, value: str) -> List[Dict[str, Any]]:
        query = sb.table("invoices").select(select_expr)
        query = _apply_context_filters(query, owner_id=owner, processor_id=processor)
        query = query.eq(column, value)
        query = query.order("updated_at", desc=True) # Assuming updated_at exists
        return (query.limit(5).execute().data or [])

    for col in search_cols:
        for candidate in candidates:
            try:
                fetched = _fetch(col, candidate)
            except Exception:
                continue
            for row in fetched:
                if row.get("contact_id") in (None, ""):
                    continue
                inv_id = row.get("id")
                if inv_id in seen_invoice_ids:
                    continue
                seen_invoice_ids.add(inv_id)
                rows.append(row)
            if rows:
                break
        if rows:
            break
            
    if not rows:
        return None
        
    # Use db_service generic enrichment
    try:
        enriched = db_service._enrich_with_contacts(rows, owner_id=owner, processor_id=processor)
        for row in enriched:
            contact = row.get("contact") or {}
            if contact.get("archivado") is not None:
                continue
            verified_flag = _bool_flag(contact.get("verified"))
            if verified_flag is not True:
                continue
            return dict(contact)
    except Exception:
        pass
        
    return None


def update_contact_embedding(
    table: str,
    contact_id: Any,
    search_text: str,
    embedding: List[float],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> None:
    """Update search_text and embedding for a single contact by id."""
    if contact_id is None:
        return
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    if owner is None or processor is None:
        return
    sb = db_service.supabase_client()
    table_name = "contacts" if table in {"suppliers", "customers", "contacts"} else table
    if table_name != "contacts":
        raise ValueError("contact embeddings are only supported for the contacts table")
    try:
        query = sb.table("contacts").update({"search_text": search_text, "embedding": embedding}).eq("id", contact_id)
        query = _apply_context_filters(query, owner_id=owner, processor_id=processor)
        query.execute()
    except Exception:
        pass


# --- Math / Similarity Logic ---

def _cosine_similarity(vec_a: List[float] | None, vec_b: List[float] | None) -> float | None:
    if not vec_a or not vec_b:
        return None
    try:
        dot = 0.0
        norm_a = 0.0
        norm_b = 0.0
        for a_val, b_val in zip(vec_a, vec_b):
            fa = float(a_val)
            fb = float(b_val)
            dot += fa * fb
            norm_a += fa * fa
            norm_b += fb * fb
        if norm_a <= 0 or norm_b <= 0:
            return None
        denom = math.sqrt(norm_a) * math.sqrt(norm_b)
        if denom == 0:
            return None
        return dot / denom
    except Exception:
        return None


def _embedding_similarity(vec_a: List[float] | None, vec_b: List[float] | None) -> Optional[float]:
    cos = _cosine_similarity(vec_a, vec_b)
    if cos is None:
        return None
    return 1.0 + cos


def _is_verified_contact(contact: Any) -> bool:
    """Ensure the candidate contact is verified and not archived."""
    if not isinstance(contact, dict):
        return False
    if contact.get("archivado") is not None:
        return False
    return _truthy_flag(contact.get("verified")) is True


def find_existing_contact_match(
    counterparty_payload: Dict[str, Any],
    *,
    counterparty_embedding: Optional[List[float]],
    ensure_name_embedding: Optional[Callable[[], Optional[List[float]]]],
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> tuple[Optional[Dict[str, Any]], Optional[float]]:
    """Return (contact, similarity) for the best existing contact match."""

    counterparty_tax_id = (counterparty_payload.get("tax_id") or "").strip()
    if counterparty_tax_id:
        direct_match = find_invoice_contact_by_tax_id(
            counterparty_tax_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        if _is_verified_contact(direct_match) and direct_match.get("id") is not None:
            return direct_match, 2.0

    counterparty_name = (counterparty_payload.get("name") or "").strip()
    if counterparty_name:
        literal_match = find_invoice_contact_by_name(
            counterparty_name,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        if _is_verified_contact(literal_match) and literal_match.get("id") is not None:
            return literal_match, CONTACT_LITERAL_MATCH_SIMILARITY

    if counterparty_embedding:
        match = vector_match(
            "contacts",
            counterparty_embedding,
            threshold=CONTACT_SIMILARITY_THRESHOLD,
            top_k=1,
            enforce_threshold=True,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        if _is_verified_contact(match) and match.get("id") is not None:
            similarity = float(match.get("similarity") or 0.0)
            if similarity >= CONTACT_SIMILARITY_THRESHOLD:
                return match, similarity

    if ensure_name_embedding:
        ensured_embedding = ensure_name_embedding()
        if ensured_embedding:
            name_match = vector_match(
                "contacts",
                ensured_embedding,
                threshold=CONTACT_NAME_SIMILARITY_THRESHOLD,
                top_k=1,
                rpc_name="match_contact_names",
                enforce_threshold=True,
                owner_id=owner_id,
                processor_id=processor_id,
            )
            if _is_verified_contact(name_match) and name_match.get("id") is not None:
                similarity = float(name_match.get("similarity") or 0.0)
                if similarity >= CONTACT_NAME_SIMILARITY_THRESHOLD:
                    return name_match, similarity

    return None, None


def retry_contact_match_for_invoice(
    invoice_id: Any,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Attempt to reassign a provisional invoice contact to a verified match."""

    owner_ctx, processor_ctx = _resolve_context(owner_id, processor_id)
    if invoice_id in (None, ""):
        return None

    invoice = db_service.fetch_invoice_by_id(
        invoice_id,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
    )
    if not invoice:
        return None

    provisional_contact_id = invoice.get("contact_id")
    if provisional_contact_id in (None, ""):
        return None

    provisional_contact = db_service.fetch_contact_by_id(
        provisional_contact_id,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
    )
    if not provisional_contact:
        return None

    if _truthy_flag(provisional_contact.get("verified")) is True:
        return None

    counterparty_payload = {
        "name": provisional_contact.get("name"),
        "tax_id": provisional_contact.get("tax_id"),
        "address": provisional_contact.get("address"),
        "city": provisional_contact.get("city"),
        "postal_code": provisional_contact.get("postal_code"),
        "province": provisional_contact.get("province"),
        "country": provisional_contact.get("country"),
        "email": provisional_contact.get("email"),
        "contact_number": provisional_contact.get("contact_number"),
    }
    counterparty_embedding = _coerce_embedding(provisional_contact.get("embedding"))
    stored_name_embedding = _coerce_embedding(provisional_contact.get("name_embedding"))

    def _ensure_name_embedding() -> Optional[List[float]]:
        return stored_name_embedding

    match_row, match_sim = find_existing_contact_match(
        counterparty_payload,
        counterparty_embedding=counterparty_embedding,
        ensure_name_embedding=_ensure_name_embedding,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
    )
    if not match_row or match_row.get("id") in (None, ""):
        return None

    try:
        updated_invoice, matched_contact = db_service.reuse_contact_for_invoice(
            invoice_id,
            match_row.get("id"),
            owner_id=owner_ctx,
            processor_id=processor_ctx,
        )
    except Exception:
        return None

    contact_updates: Dict[str, Any] = {}
    if match_sim is not None:
        contact_updates["contact_similarity"] = match_sim


    role_prefix = "seller"

    def _pick_value(key: str) -> Optional[Any]:
        for source in (matched_contact or {}, match_row or {}, provisional_contact or {}):
            if not isinstance(source, dict):
                continue
            val = source.get(key)
            if val not in (None, ""):
                return val
        return None

    field_map = {
        "name": f"{role_prefix}_name",
        "tax_id": f"{role_prefix}_tax_id",
        "address": f"{role_prefix}_address",
        "city": f"{role_prefix}_city",
        "postal_code": f"{role_prefix}_postal_code",
        "province": f"{role_prefix}_province",
        "country": f"{role_prefix}_country",
        "email": f"{role_prefix}_email",
        "contact_number": f"{role_prefix}_contact_number",
    }
    for source_key, target_key in field_map.items():
        value = _pick_value(source_key)
        if value not in (None, ""):
            contact_updates[target_key] = value

    if not contact_updates:
        return updated_invoice

    refreshed_invoice = db_service.update_invoice(
        invoice_id,
        contact_updates,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
        touch_updated_at=True,
    )
    if refreshed_invoice and refreshed_invoice.get("contact_id") not in (None, ""):
        return refreshed_invoice

    merged = dict(updated_invoice or {})
    merged.update(contact_updates)
    return merged


def refresh_contact_embeddings_for_invoice(
    inv: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> None:
    """Refresh contact embeddings using NAME + TAX_ID derived from the invoice record."""
    try:
        load_dotenv()
        if not os.getenv("OPENAI_API_KEY"):
            return
        client = OpenAI()
        def _mk(n: Any, t: Any) -> str:
            # Required order: NAME + TAX_ID
            nn = ("" if n is None else str(n)).strip().upper()
            tt = ("" if t is None else str(t)).strip().upper()
            return (nn + " " + tt).strip()
        header = dict(inv or {})
        owner_ctx, processor_ctx = _resolve_context(
            owner_id or header.get("owner_id"),
            processor_id or header.get("processor_id"),
        )
        # Fallback: reload to guarantee seller_/buyer_ derived fields
        if not header.get("seller_name"):
            try:
                invoice_ref = header.get("id") or header.get("invoice_id")
                if invoice_ref is not None:
                    again = db_service.fetch_invoice_by_id(
                        invoice_ref,
                        owner_id=owner_ctx,
                        processor_id=processor_ctx,
                    )
                else:
                    again = None
                if again:
                    header.update(again)
            except Exception:
                pass
        contact_id = header.get("contact_id")
        
        # Always treat as purchase -> seller
        if contact_id is not None:
            text = _mk(header.get("seller_name"), header.get("seller_tax_id"))
            if text:
                emb = client.embeddings.create(model="text-embedding-3-small", input=text).data[0].embedding
                update_contact_embedding(
                    "contacts",
                    contact_id,
                    text,
                    emb,
                    owner_id=owner_ctx,
                    processor_id=processor_ctx,
                )
    except Exception:
        # Silent failure
        return
