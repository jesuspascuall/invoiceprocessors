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
    normalize_string as _norm,
    coerce_embedding as _coerce_embedding,
)

IDENTITY_SIMILARITY_THRESHOLD = 1.75
IDENTITY_NAME_SIMILARITY_THRESHOLD = 1.8
IDENTITY_LITERAL_MATCH_SIMILARITY = 1.99

# --- Context Helpers (Reused pattern) ---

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


def _context_filters(query, owner_id: Optional[str], processor_id: Optional[str]):
    if owner_id:
        query = query.eq("owner_id", owner_id)
    if processor_id:
        query = query.eq("processor_id", processor_id)
    return query


# --- Matching Logic ---

def vector_match_identity(
    query_embedding: List[float],
    threshold: float = IDENTITY_SIMILARITY_THRESHOLD,
    top_k: int = 1,
    rpc_name: str = "match_processor_identities",
    enforce_threshold: bool = True,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Use RPC to find the nearest processor identity by embedding."""
    if not query_embedding:
        return None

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
        
        if not rows:
            return None
            
        top = rows[0]
        sim = float(top.get("similarity") or 0.0)
        
        if enforce_threshold and sim < float(threshold):
            return None
            
        return top
    except Exception:
        return None


def find_identity_by_tax_id(
    tax_id: str,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return identity matching the normalized tax_id."""
    normalized = _norm(tax_id)
    if not normalized:
        return None

    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    sb = db_service.supabase_client()

    query = sb.table("processor_identities").select("*")
    query = _context_filters(query, owner_id=owner, processor_id=processor)
    # Try normalized, upper, compact
    upper = normalized.upper()
    compact = re.sub(r"[^0-9A-Z]", "", upper)
    
    # Simple OR not ideal in Supabase for exact match list usually, but try simple filter
    # Actually tax_id in DB is usually normalized/upper, but we can't be sure of stored format 100%
    # We'll try fetching exact match on what we have.
    candidates = [c for c in {normalized, upper, compact} if c]
    if not candidates:
        return None
        
    try:
        query = query.in_("company_tax_id", candidates).limit(1)
        resp = query.execute()
        rows = resp.data or []
        if rows:
            return dict(rows[0])
    except Exception:
        pass
    return None


def find_identity_by_name(
    name: str,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return identity matching the literal name."""
    normalized = _norm(name)
    if not normalized:
        return None

    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    sb = db_service.supabase_client()
    
    candidates = [normalized, normalized.upper()]
    candidates = list(set(candidates))
    
    try:
        query = sb.table("processor_identities").select("*")
        query = _context_filters(query, owner_id=owner, processor_id=processor)
        query = query.in_("company_name", candidates).limit(1)
        resp = query.execute()
        rows = resp.data or []
        if rows:
            return dict(rows[0])
    except Exception:
        pass
    return None


def find_processor_identity_match(
    counterparty_payload: Dict[str, Any],
    *,
    buyer_embedding: Optional[List[float]],
    ensure_name_embedding: Optional[Callable[[], Optional[List[float]]]],
    owner_id: Optional[str],
    processor_id: Optional[str],
) -> tuple[Optional[Dict[str, Any]], Optional[float]]:
    """
    Find best match for buyer data against processor identities.
    Returns (identity_row, similarity_score).
    """
    
    # 1. Exact Tax ID
    tax_id = (counterparty_payload.get("tax_id") or "").strip()
    if tax_id:
        match = find_identity_by_tax_id(tax_id, owner_id=owner_id, processor_id=processor_id)
        if match and match.get("id"):
            return match, 2.0
            
    # 2. Exact Name
    name = (counterparty_payload.get("name") or "").strip()
    if name:
        match = find_identity_by_name(name, owner_id=owner_id, processor_id=processor_id)
        if match and match.get("id"):
            return match, IDENTITY_LITERAL_MATCH_SIMILARITY
            
    # 3. Vector (Name + Tax ID)
    if buyer_embedding:
        match = vector_match_identity(
            buyer_embedding,
            threshold=IDENTITY_SIMILARITY_THRESHOLD,
            rpc_name="match_processor_identities",
            owner_id=owner_id,
            processor_id=processor_id
        )
        if match and match.get("id"):
            sim = float(match.get("similarity") or 0.0)
            if sim >= IDENTITY_SIMILARITY_THRESHOLD:
                return match, sim
                
    # 4. Vector (Name only)
    if ensure_name_embedding:
        name_emb = ensure_name_embedding()
        if name_emb:
            match = vector_match_identity(
                name_emb,
                threshold=IDENTITY_NAME_SIMILARITY_THRESHOLD,
                rpc_name="match_processor_identity_names",
                owner_id=owner_id,
                processor_id=processor_id
            )
            if match and match.get("id"):
                sim = float(match.get("similarity") or 0.0)
                if sim >= IDENTITY_NAME_SIMILARITY_THRESHOLD:
                    return match, sim
                    
    return None, None
