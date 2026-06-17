from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import uuid4
import os

from dotenv import load_dotenv
from openai import OpenAI
from .db import supabase_client
from .db_custom_fields import seed_default_fields_for_processor


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_owner(owner_id: Optional[str]) -> str:
    owner = (owner_id or "").strip()
    if not owner:
        raise ValueError("owner_id is required")
    return owner


def _require_processor(processor_id: Optional[str]) -> str:
    pid = (processor_id or "").strip()
    if not pid:
        raise ValueError("processor_id is required")
    return pid


def list_for_owner(owner_id: Optional[str], *, archivo: Optional[bool] = None) -> List[Dict[str, str]]:
    owner = (owner_id or "").strip()
    if not owner:
        return []
    sb = supabase_client()
    try:
        query = (
            sb.table("processor_info")
            .select("id,title,description,company_name,company_tax_id,created_at,updated_at,processor_id,owner_id,archivo")
            .eq("owner_id", owner)
            .order("updated_at", desc=True)
        )
        if archivo is True:
            query = query.eq("archivo", True)
        elif archivo is False:
            # Consider null as False for backwards compatibility with legacy rows
            query = query.or_("archivo.eq.false,archivo.is.null")
        resp = query.execute()
    except Exception:
        return []
    return list(resp.data or [])


def fetch_many(processor_ids: List[str], *, owner_id: Optional[str]) -> Dict[str, Dict[str, str]]:
    owner = _require_owner(owner_id)
    ids = [pid for pid in (processor_ids or []) if pid]
    if not ids:
        return {}
    sb = supabase_client()
    try:
        resp = (
            sb.table("processor_info")
            .select("id,title,description,company_name,company_tax_id,created_at,updated_at,processor_id,owner_id,archivo")
            .eq("owner_id", owner)
            .in_("processor_id", ids)
            .execute()
        )
    except Exception:
        return {}
    rows = resp.data or []
    return {str(row.get("processor_id")): dict(row) for row in rows if row.get("processor_id")}


def get_one(processor_id: str, *, owner_id: Optional[str]) -> Optional[Dict[str, str]]:
    owner = _require_owner(owner_id)
    pid = _require_processor(processor_id)
    sb = supabase_client()
    try:
        resp = (
            sb.table("processor_info")
            .select("id,title,description,company_name,company_tax_id,created_at,updated_at,processor_id,owner_id,archivo")
            .eq("owner_id", owner)
            .eq("processor_id", pid)
            .limit(1)
            .execute()
        )
    except Exception:
        return None
    data = resp.data or []
    return dict(data[0]) if data else None


def create_processor(
    *,
    owner_id: str,
    title: str,
    description: str,
    company_name: str,
    company_tax_id: str,
    company_identities: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, str]:
    owner = _require_owner(owner_id)
    pid = str(uuid4())
    now = _now_iso()
    payload = {
        "processor_id": pid,
        "owner_id": owner,
        "title": (title or "New processor").strip() or "New processor",
        "description": (description or "").strip(),
        "company_name": (company_name or "").strip(),
        "company_tax_id": (company_tax_id or "").strip(),
        "created_at": now,
        "updated_at": now,
        "archivo": False,
    }
    sb = supabase_client()
    try:
        resp = sb.table("processor_info").insert(payload).execute()
        
        # Identity creation
        identities_to_create = (company_identities or [])
        if not identities_to_create and (company_name or company_tax_id):
             identities_to_create = [{"company_name": company_name, "company_tax_id": company_tax_id}]
             
        if identities_to_create:
            _create_processor_identities(
                pid,
                owner,
                identities_to_create
            )

        # Seed default custom fields for the new processor
        seed_default_fields_for_processor(pid, owner)

    except Exception as exc:
        err_msg = getattr(exc, "message", None) or getattr(exc, "args", [None])[0] or str(exc)
        raise RuntimeError(f"Unable to create processor: {err_msg}") from exc
    rows = resp.data or []
    return dict(rows[0]) if rows else payload


def upsert(
    processor_id: str,
    *,
    owner_id: Optional[str],
    title: str,
    description: str,
    company_name: str,
    company_tax_id: str,
    company_identities: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, str]:
    owner = _require_owner(owner_id)
    pid = _require_processor(processor_id)
    payload = {
        "title": (title or "").strip(),
        "description": (description or "").strip(),
        "company_name": (company_name or "").strip(),
        "company_tax_id": (company_tax_id or "").strip(),
        "updated_at": _now_iso(),
    }
    sb = supabase_client()
    try:
        update_resp = (
            sb.table("processor_info")
            .update(payload)
            .eq("owner_id", owner)
            .eq("processor_id", pid)
            .execute()
        )
        
        # Sync identities
        if company_identities is not None:
             _sync_processor_identities(pid, owner, company_identities)

        rows = update_resp.data or []
        if rows:
            out = dict(rows[0])
            out.update({"owner_id": owner, "processor_id": pid})
            return out
        # Insert when no existing row matched
        insert_payload = dict(payload)
        insert_payload.update({
            "owner_id": owner,
            "processor_id": pid,
            "created_at": _now_iso(),
        })
        insert_resp = sb.table("processor_info").insert(insert_payload).execute()
        
        # Sync identities (create initial)
        if company_identities is not None:
             _sync_processor_identities(pid, owner, company_identities)
        elif (company_name or company_tax_id):
             _create_processor_identities(pid, owner, [{"company_name": company_name, "company_tax_id": company_tax_id}])

        rows = insert_resp.data or []
        return dict(rows[0]) if rows else insert_payload
    except Exception as exc:
        err_msg = getattr(exc, "message", None) or getattr(exc, "args", [None])[0] or str(exc)
        raise RuntimeError(f"Unable to save processor_info: {err_msg}") from exc


def set_archivo(
    processor_id: str,
    *,
    owner_id: Optional[str],
    archivo: bool,
) -> Dict[str, str]:
    owner = _require_owner(owner_id)
    pid = _require_processor(processor_id)
    sb = supabase_client()
    try:
        resp = (
            sb.table("processor_info")
            .update({"archivo": bool(archivo), "updated_at": _now_iso()})
            .eq("owner_id", owner)
            .eq("processor_id", pid)
            .execute()
        )
    except Exception as exc:
        err_msg = getattr(exc, "message", None) or getattr(exc, "args", [None])[0] or str(exc)
        raise RuntimeError(f"Unable to update processor archive flag: {err_msg}") from exc
    rows = resp.data or []
    if rows:
        out = dict(rows[0])
        out.update({"owner_id": owner, "processor_id": pid})
        return out
    existing = get_one(pid, owner_id=owner)
    if existing:
        return existing
    raise RuntimeError("Processor not found")


def get_processor_identities(processor_id: str, *, owner_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetch all identities for a processor."""
    pid = _require_processor(processor_id)
    sb = supabase_client()
    try:
        query = sb.table("processor_identities").select("*").eq("processor_id", pid)
        if owner_id:
            query = query.eq("owner_id", owner_id)
        resp = query.order("created_at").execute()
        return list(resp.data or [])
    except Exception:
        return []


def _create_processor_identities(
    processor_id: str,
    owner_id: str,
    identities: List[Dict[str, str]]
) -> None:
    """Generate embeddings and insert identities."""
    if not identities:
        return

    load_dotenv()
    client = None
    if os.getenv("OPENAI_API_KEY"):
        try:
             client = OpenAI()
        except: pass

    data_rows = []
    now = _now_iso()
    
    seen = set()

    for item in identities:
        c_name = (item.get("company_name") or "").strip()
        c_tax = (item.get("company_tax_id") or "").strip()
        
        if not c_name or not c_tax:
            continue
            
        key = (c_name.upper(), c_tax.upper())
        if key in seen:
            continue
        seen.add(key)

        row = {
            "processor_id": processor_id,
            "owner_id": owner_id,
            "company_name": c_name,
            "company_tax_id": c_tax,
            "created_at": now,
            "updated_at": now,
            "search_text": None,
            "embedding": None,
            "name_embedding": None,
        }

        # Generate embeddings
        if client:
            try:
                # 1. Full embedding
                stxt = f"{c_name.upper()} {c_tax.upper()}".strip()
                row["search_text"] = stxt
                emb = client.embeddings.create(
                    model="text-embedding-3-small",
                    input=stxt
                ).data[0].embedding
                row["embedding"] = emb
                
                # 2. Name embedding
                n_stxt = c_name.upper().strip()
                n_emb = client.embeddings.create(
                    model="text-embedding-3-small",
                    input=n_stxt
                ).data[0].embedding
                row["name_embedding"] = n_emb
            except Exception:
                # Proceed without embeddings, can be generated later by script
                pass
                
        data_rows.append(row)

    if not data_rows:
        return

    sb = supabase_client()
    try:
        # Use simple insert, assuming caller handles uniqueness or we ignore conflicts?
        # Supabase-py doesn't support 'on_conflict' arg in simple insert easily without `upsert`.
        # We'll use upsert.
        sb.table("processor_identities").upsert(data_rows, on_conflict="processor_id,company_name,company_tax_id").execute()
    except Exception as e:
        print(f"Error creating identities: {e}")


def _sync_processor_identities(
    processor_id: str,
    owner_id: str,
    identities: List[Dict[str, str]]
) -> None:
    """
    Full sync: update existing by ID, create new, delete missing.

    Uses ID-based matching to preserve stable identity IDs and avoid breaking
    foreign keys in invoices.processor_identity_id when users correct typos.
    """
    if not identities:
        return

    # 1. Get existing identities indexed by ID
    existing = get_processor_identities(processor_id, owner_id=owner_id)
    existing_by_id = {row["id"]: row for row in existing}
    existing_ids = set(existing_by_id.keys())

    to_update = []
    to_create = []
    incoming_ids = set()

    for item in identities:
        c_name = (item.get("company_name") or "").strip()
        c_tax = (item.get("company_tax_id") or "").strip()
        if not c_name or not c_tax:
            continue

        item_id = item.get("id")

        if item_id and item_id in existing_by_id:
            # Existing identity with known ID - UPDATE it (preserves foreign keys)
            incoming_ids.add(item_id)
            ex = existing_by_id[item_id]
            # Only update if values changed
            if ex["company_name"] != c_name or ex["company_tax_id"] != c_tax:
                to_update.append({
                    "id": item_id,
                    "company_name": c_name,
                    "company_tax_id": c_tax
                })
        else:
            # New identity (no ID or ID not found) - CREATE it
            to_create.append({"company_name": c_name, "company_tax_id": c_tax})

    # 2. Delete identities that are no longer in the list
    to_delete_ids = list(existing_ids - incoming_ids)

    sb = supabase_client()

    if to_delete_ids:
        try:
            sb.table("processor_identities").delete().in_("id", to_delete_ids).execute()
        except Exception as e:
            print(f"Error deleting identities: {e}")

    # 3. Update existing identities (preserving their IDs)
    for upd in to_update:
        try:
            sb.table("processor_identities").update({
                "company_name": upd["company_name"],
                "company_tax_id": upd["company_tax_id"]
            }).eq("id", upd["id"]).execute()
        except Exception as e:
            print(f"Error updating identity {upd['id']}: {e}")

    # 4. Create new identities
    if to_create:
        _create_processor_identities(processor_id, owner_id, to_create)

