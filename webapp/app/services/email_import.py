from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from uuid import uuid4

from flask import current_app

from .db import supabase_client
from . import processor_info

# Default domain, should ideally be configured via env var
DEFAULT_EMAIL_DOMAIN = "import.invoiceprocessors.com"

def _get_email_domain() -> str:
    return os.getenv("EMAIL_IMPORT_DOMAIN", DEFAULT_EMAIL_DOMAIN)

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def get_email_config(
    processor_id: str,
    *,
    owner_id: Optional[str] = None,
    ensure_exists: bool = True
) -> Dict[str, Any] | None:
    """
    Get email configuration for a processor.
    If ensure_exists is True, creates a default config if none exists.
    """
    if not processor_id:
        raise ValueError("processor_id is required")

    sb = supabase_client()
    
    # 1. Try to fetch existing
    try:
        query = sb.table("processor_email_config").select("*").eq("processor_id", processor_id)
        if owner_id:
            query = query.eq("owner_id", owner_id)
        
        resp = query.limit(1).execute()
        rows = resp.data or []
        
        if rows:
            return dict(rows[0])
    except Exception as e:
        print(f"Error fetching email config: {e}")
        return None

    if not ensure_exists:
        return None

    # 2. Create if missing (and ensure_exists=True)
    # We need owner_id to create
    if not owner_id:
        # If owner_id is not provided, we might need to fetch it from processor_info
        # to ensure we assign the correct owner.
        try:
            # We assume get_one checks permissions if owner_id was passed, 
            # but if owner_id is None here, we need to find the processor's owner.
            # However, typical usage should pass owner_id from context.
            # If internal call, we might trust caller or need to look it up.
            # Let's force requirement of owner_id for creation safety, 
            # unless we lookup.
            proc = processor_info.get_one(processor_id, owner_id=None) # Look up without owner filter? 
            # processor_info.get_one DOES require owner_id if we want to be safe, 
            # but standard use case: user is logged in, owner_id is known.
            if proc and proc.get("owner_id"):
                owner_id = proc["owner_id"]
        except:
            pass
            
    if not owner_id:
        raise ValueError("owner_id is required to create email configuration")

    email_local_part = f"invoices-{processor_id}"
    email_address = f"{email_local_part}@{_get_email_domain()}"
    
    new_config = {
        "processor_id": processor_id,
        "owner_id": owner_id,
        "email_address": email_address,
        "enabled": False,
        "webhook_secret": str(uuid4()),
        "created_at": _now_iso(),
        "updated_at": _now_iso()
    }
    
    try:
        # Use upsert to handle race conditions
        resp = sb.table("processor_email_config").upsert(
            new_config, 
            on_conflict="processor_id"
        ).execute()
        rows = resp.data or []
        return dict(rows[0]) if rows else None
    except Exception as e:
        raise RuntimeError(f"Failed to create email config: {e}")


def toggle_email_config(
    processor_id: str,
    enabled: bool,
    *,
    owner_id: str
) -> Dict[str, Any]:
    """Enable or disable email import for a processor."""
    config = get_email_config(processor_id, owner_id=owner_id, ensure_exists=True)
    if not config:
        raise RuntimeError("Configuration not found")
        
    sb = supabase_client()
    try:
        resp = sb.table("processor_email_config").update({
            "enabled": enabled,
            "updated_at": _now_iso()
        }).eq("id", config["id"]).eq("owner_id", config["owner_id"]).execute()
        return dict((resp.data or [])[0])
    except Exception as e:
        raise RuntimeError(f"Failed to update email config: {e}")



def update_email_address(
    processor_id: str,
    local_part: str,
    *,
    owner_id: str
) -> Dict[str, Any]:
    """
    Update the inbound email address prefix.
    Validates format and uniqueness.
    """
    import re
    
    # Validation
    local_part = local_part.strip().lower()
    if not local_part:
        raise ValueError("Email prefix cannot be empty")

    if len(local_part) < 3:
        raise ValueError("Email prefix must be at least 3 characters")

    if len(local_part) > 64:
        raise ValueError("Email prefix is too long")

    # Improved validation: prevent consecutive dots, leading/trailing dots or special chars
    # Format: alphanumeric, with optional dots/hyphens/underscores between alphanumeric segments
    # Examples:
    #   Valid: "test", "my-company", "invoices_2024", "test.user"
    #   Invalid: "test..user", ".test", "test-", "test@user"
    if not re.match(r"^[a-z0-9]+([._-][a-z0-9]+)*$", local_part):
        raise ValueError(
            "Email prefix contains invalid characters or format. "
            "Use alphanumeric characters with optional dots, hyphens, or underscores between them."
        )
        
    # Check reserved or restricted prefixes?
    # e.g. "admin", "support", etc. if global domain
    
    domain = _get_email_domain()
    new_email = f"{local_part}@{domain}"
    
    # Check config exists
    current_config = get_email_config(processor_id, owner_id=owner_id, ensure_exists=True)
    if not current_config:
        raise RuntimeError("Configuration not found")
        
    # If same email, do nothing
    if current_config.get("email_address") == new_email:
        return current_config

    sb = supabase_client()
    try:
        resp = sb.table("processor_email_config").update({
            "email_address": new_email,
            "updated_at": _now_iso()
        }).eq("id", current_config["id"]).eq("owner_id", current_config["owner_id"]).execute()
        
        updated_rows = resp.data or []
        if not updated_rows:
            # Maybe race condition or RLS issue?
            raise RuntimeError("Failed to update email address")
            
        return dict(updated_rows[0])
    except Exception as e:
        from .db_exceptions import is_duplicate_error
        if is_duplicate_error(e):
            raise ValueError(f"The email address '{new_email}' is already taken.")
        raise RuntimeError(f"Failed to update email: {str(e)}")

def get_processor_by_email_address(email_address: str) -> Dict[str, Any] | None:
    """
    Find configuration by email address (for inbound webhook).
    Returns config dict if found and enabled.
    """
    if not email_address:
        return None
        
    sb = supabase_client()
    try:
        # Simple lookup
        # We might want to handle case-insensitivity
        resp = sb.table("processor_email_config").select("*").eq("email_address", email_address).limit(1).execute()
        rows = resp.data or []
        if rows:
            return rows[0]
            
        # Fallback: regex search or partial match if needed?
        # For now exact match is expected. Cloudflare routing should be exact.
        return None
    except Exception:
        return None


def get_config_by_processor_id_internal(processor_id: str) -> Dict[str, Any] | None:
    """
    Internal lookup for webhook worker (uses service role to bypass RLS).
    Only use for trusted system calls like webhooks.
    """
    from .db import supabase_client_service_role  # Import locally to avoid circular dependency

    sb = supabase_client_service_role()
    try:
        resp = sb.table("processor_email_config").select("*").eq("processor_id", processor_id).limit(1).execute()
        return (resp.data or [])[0] if resp.data else None
    except:
        return None


# --- History Management ---

def create_email_history_entry(
    processor_id: str,
    owner_id: str,
    metadata: Dict[str, Any]
) -> str:
    """
    Log a new incoming email.
    metadata keys: from, subject, received_at
    Returns: history record ID

    Note: Uses service role client to ensure webhook can create entries
    without being blocked by RLS.
    """
    # Use service role to ensure webhook can create entries
    from .db import supabase_client_service_role
    sb = supabase_client_service_role()

    payload = {
        "processor_id": processor_id,
        "owner_id": owner_id,
        "email_from": metadata.get("from"),
        "email_subject": metadata.get("subject"),
        "email_received_at": metadata.get("received_at") or _now_iso(),
        "status": "pending",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "attachments_count": metadata.get("attachments_count", 0)
    }

    try:
        resp = sb.table("email_import_history").insert(payload).execute()
        row = (resp.data or [{}])[0]

        # Update received stats asynchronously (fire and forget or part of this)
        _increment_stat(processor_id, "total_emails_received")

        return row.get("id")
    except Exception as e:
        print(f"Failed to create history entry: {e}")
        return None


def update_email_history_status(
    history_id: str,
    status: str,
    *,
    error: Optional[str] = None,
    results: Optional[Dict[str, Any]] = None
) -> None:
    """
    Update status of an email import job.
    results: {valid_attachments: int, invoices_created: int, invoice_ids: list}

    Note: This function uses service role client to bypass RLS because it's
    called from background workers that don't have Flask context.
    """
    if not history_id:
        return

    payload = {
        "status": status,
        "updated_at": _now_iso()
    }
    if error:
        payload["error_message"] = str(error)

    if results:
        if "valid_attachments" in results:
            payload["valid_attachments"] = results["valid_attachments"]
        if "invoices_created" in results:
            payload["invoices_created"] = results["invoices_created"]
        if "invoice_ids" in results:
            payload["invoice_ids"] = results["invoice_ids"]

    # Use service role to bypass RLS (called from Celery workers without Flask context)
    from .db import supabase_client_service_role
    sb = supabase_client_service_role()

    try:
        # First, fetch the history entry to get processor_id and previous status
        history_entry = sb.table("email_import_history").select("processor_id, status").eq("id", history_id).single().execute()
        processor_id = history_entry.data.get("processor_id") if history_entry.data else None
        previous_status = history_entry.data.get("status") if history_entry.data else None

        # Update the history entry
        result = sb.table("email_import_history").update(payload).eq("id", history_id).execute()

        # Increment stats based on final status ONLY if status actually changed
        # to avoid double-counting in case of retries
        if processor_id and previous_status != status:
            if status in ("completed", "partial"):
                _increment_stat(processor_id, "total_emails_processed")
            elif status == "failed":
                _increment_stat(processor_id, "total_emails_failed")

        # Log successful update
        from flask import current_app
        try:
            current_app.logger.info(f"Email history updated: {history_id} -> {status}")
        except RuntimeError:
            # No Flask context, that's OK in worker
            pass
    except Exception as e:
        # Log error
        from flask import current_app
        try:
            current_app.logger.error(f"Failed to update email history {history_id}: {e}")
        except RuntimeError:
            pass
        raise


def get_email_history(
    processor_id: str,
    owner_id: str,
    limit: int = 20,
    offset: int = 0
) -> Dict[str, Any]:
    """List email history for UI."""
    sb = supabase_client()
    try:
        query = sb.table("email_import_history").select("*", count="exact")\
            .eq("processor_id", processor_id)\
            .eq("owner_id", owner_id)\
            .order("email_received_at", desc=True)\
            .range(offset, offset + limit - 1)

        resp = query.execute()
        history_data = resp.data or []

        # Batch fetch all invoice details (fixes N+1 query problem)
        # Step 1: Collect all unique invoice IDs from all history items
        all_invoice_ids = set()
        for item in history_data:
            invoice_ids = item.get("invoice_ids") or []
            for inv_id in invoice_ids:
                try:
                    all_invoice_ids.add(int(inv_id))
                except (ValueError, TypeError):
                    print(f"Warning: Could not convert invoice_id '{inv_id}' to int")

        # Step 2: Single batch query to fetch all invoices at once
        invoices_by_id = {}
        if all_invoice_ids:
            try:
                invoices_resp = sb.table("invoices").select("id, invoice_number, doc_name")\
                    .in_("id", list(all_invoice_ids))\
                    .eq("processor_id", processor_id)\
                    .eq("owner_id", owner_id)\
                    .execute()
                # Index by ID for O(1) lookup
                for inv in (invoices_resp.data or []):
                    invoices_by_id[inv["id"]] = inv
            except Exception as e:
                print(f"Error batch-fetching invoices: {e}")

        # Step 3: Map invoices back to each history item
        for item in history_data:
            invoice_ids = item.get("invoice_ids") or []
            item["invoices"] = []
            for inv_id in invoice_ids:
                try:
                    int_id = int(inv_id)
                    if int_id in invoices_by_id:
                        item["invoices"].append(invoices_by_id[int_id])
                except (ValueError, TypeError):
                    continue

        return {
            "data": history_data,
            "count": getattr(resp, "count", 0) or 0
        }
    except Exception as e:
        print(f"Error fetching history: {e}")
        return {"data": [], "count": 0}


def _increment_stat(processor_id: str, field: str) -> None:
    """
    Atomically increment email statistics using PostgreSQL function.
    Prevents race conditions when multiple workers process emails simultaneously.

    Note: Uses service role client to bypass RLS when called from webhooks/workers.
    """
    # Validate field name (whitelist approach for security)
    allowed_fields = {'total_emails_received', 'total_emails_processed', 'total_emails_failed'}
    if field not in allowed_fields:
        print(f"Invalid stat field: {field}")
        return

    # Use service role to ensure stats can be updated from webhooks
    from .db import supabase_client_service_role
    sb = supabase_client_service_role()

    try:
        # Call the atomic increment function
        sb.rpc('increment_email_stat', {
            'p_processor_id': processor_id,
            'p_field': field
        }).execute()
    except Exception as e:
        # Log but don't fail (stats are non-critical)
        print(f"Failed to increment stat {field}: {e}")
