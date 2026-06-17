"""
CRUD operations for Dynamics 365 Business Central configuration.

Manages processor_dynamics_config table which stores OAuth tokens,
connection settings, and feature toggles per processor.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..db_shared import (
    _client,
    _current_owner,
    _current_processor,
    supabase_client_service_role,
)
from .crypto import decrypt_token, encrypt_token

logger = logging.getLogger(__name__)

TABLE_NAME = "processor_dynamics_config"


def _decrypt_config_tokens(config: Dict[str, Any]) -> Dict[str, Any]:
    """Decrypt sensitive fields in config dict (tokens and secrets)."""
    if not config:
        return config

    # Decrypt OAuth tokens
    if config.get("access_token"):
        try:
            config["access_token"] = decrypt_token(config["access_token"])
        except Exception as e:
            logger.warning(f"Failed to decrypt access_token: {e}")

    if config.get("refresh_token"):
        try:
            config["refresh_token"] = decrypt_token(config["refresh_token"])
        except Exception as e:
            logger.warning(f"Failed to decrypt refresh_token: {e}")

    # Decrypt webhook client_state (shared secret for validating webhooks)
    if config.get("webhook_client_state"):
        try:
            config["webhook_client_state"] = decrypt_token(config["webhook_client_state"])
        except Exception as e:
            logger.warning(f"Failed to decrypt webhook_client_state: {e}")

    return config


def _encrypt_config_tokens(data: Dict[str, Any]) -> Dict[str, Any]:
    """Encrypt sensitive fields before storage (tokens and secrets)."""
    result = dict(data)

    # Encrypt OAuth tokens
    if "access_token" in result and result["access_token"]:
        result["access_token"] = encrypt_token(result["access_token"])

    if "refresh_token" in result and result["refresh_token"]:
        result["refresh_token"] = encrypt_token(result["refresh_token"])

    # Encrypt webhook client_state (shared secret for validating webhooks)
    if "webhook_client_state" in result and result["webhook_client_state"]:
        result["webhook_client_state"] = encrypt_token(result["webhook_client_state"])

    return result


def get_dynamics_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    *,
    decrypt_tokens: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Get Dynamics configuration for a processor.

    Args:
        processor_id: Processor UUID (uses context if not provided).
        owner_id: Owner UUID (uses context if not provided).
        decrypt_tokens: Whether to decrypt OAuth tokens (default True).

    Returns:
        Configuration dict or None if not found.
    """
    pid = _current_processor(processor_id)
    oid = _current_owner(owner_id)

    sb = _client()
    try:
        result = (
            sb.table(TABLE_NAME)
            .select("*")
            .eq("processor_id", pid)
            .eq("owner_id", oid)
            .limit(1)
            .execute()
        )

        if not result.data:
            return None

        config = result.data[0]
        if decrypt_tokens:
            config = _decrypt_config_tokens(config)

        return config

    except Exception as e:
        logger.error(f"Failed to get dynamics config: {e}")
        return None


def get_dynamics_config_by_processor(
    processor_id: str,
    *,
    decrypt_tokens: bool = True,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get Dynamics configuration by processor_id only (for webhooks/cron).

    Args:
        processor_id: Processor UUID.
        decrypt_tokens: Whether to decrypt OAuth tokens.
        use_service_role: Use service role client (bypasses RLS).

    Returns:
        Configuration dict or None if not found.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(TABLE_NAME)
            .select("*")
            .eq("processor_id", processor_id)
            .limit(1)
            .execute()
        )

        if not result.data:
            return None

        config = result.data[0]
        if decrypt_tokens:
            config = _decrypt_config_tokens(config)

        return config

    except Exception as e:
        logger.error(f"Failed to get dynamics config by processor: {e}")
        return None


def get_config_by_subscription_id(
    subscription_id: str,
    *,
    decrypt_tokens: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get Dynamics configuration by webhook subscription ID.

    Used by webhook handler to validate incoming notifications.

    Args:
        subscription_id: BC webhook subscription UUID.
        decrypt_tokens: Whether to decrypt OAuth tokens.

    Returns:
        Configuration dict or None if not found.
    """
    sb = supabase_client_service_role()

    try:
        result = (
            sb.table(TABLE_NAME)
            .select("*")
            .eq("webhook_subscription_id", subscription_id)
            .limit(1)
            .execute()
        )

        if not result.data:
            return None

        config = result.data[0]
        if decrypt_tokens:
            config = _decrypt_config_tokens(config)

        return config

    except Exception as e:
        logger.error(f"Failed to get config by subscription: {e}")
        return None


def create_dynamics_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Create a new Dynamics configuration for a processor.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        **kwargs: Additional config fields.

    Returns:
        Created configuration dict.

    Raises:
        Exception: If creation fails.
    """
    pid = _current_processor(processor_id)
    oid = _current_owner(owner_id)

    data = {
        "processor_id": pid,
        "owner_id": oid,
        "enabled": False,
        "vendor_sync_enabled": False,
        "invoice_export_enabled": False,
        **kwargs,
    }

    # Encrypt tokens if present
    data = _encrypt_config_tokens(data)

    sb = _client()
    result = sb.table(TABLE_NAME).insert(data).execute()

    if not result.data:
        raise Exception("Failed to create dynamics config")

    config = result.data[0]
    return _decrypt_config_tokens(config)


def update_dynamics_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
    **updates,
) -> Optional[Dict[str, Any]]:
    """
    Update Dynamics configuration for a processor.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role client (for cron jobs).
        **updates: Fields to update.

    Returns:
        Updated configuration dict or None if not found.
    """
    pid = _current_processor(processor_id, required=not use_service_role)
    oid = _current_owner(owner_id, required=not use_service_role)

    if not updates:
        return get_dynamics_config(processor_id=pid, owner_id=oid)

    # Encrypt tokens if being updated
    data = _encrypt_config_tokens(dict(updates))
    data["updated_at"] = datetime.now(timezone.utc).isoformat()

    sb = supabase_client_service_role() if use_service_role else _client()

    query = sb.table(TABLE_NAME).update(data).eq("processor_id", pid)
    if oid and not use_service_role:
        query = query.eq("owner_id", oid)

    result = query.execute()

    if not result.data:
        return None

    config = result.data[0]
    return _decrypt_config_tokens(config)


def delete_dynamics_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> bool:
    """
    Delete Dynamics configuration for a processor.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        True if deleted, False otherwise.
    """
    pid = _current_processor(processor_id)
    oid = _current_owner(owner_id)

    sb = _client()
    try:
        result = (
            sb.table(TABLE_NAME)
            .delete()
            .eq("processor_id", pid)
            .eq("owner_id", oid)
            .execute()
        )
        return bool(result.data)

    except Exception as e:
        logger.error(f"Failed to delete dynamics config: {e}")
        return False


def get_all_enabled_configs(
    *,
    vendor_sync: bool = False,
    invoice_export: bool = False,
) -> List[Dict[str, Any]]:
    """
    Get all enabled Dynamics configurations (for cron jobs).

    Args:
        vendor_sync: Filter by vendor_sync_enabled.
        invoice_export: Filter by invoice_export_enabled.

    Returns:
        List of configuration dicts (tokens decrypted).
    """
    sb = supabase_client_service_role()

    try:
        query = sb.table(TABLE_NAME).select("*").eq("enabled", True)

        if vendor_sync:
            query = query.eq("vendor_sync_enabled", True)

        if invoice_export:
            query = query.eq("invoice_export_enabled", True)

        result = query.execute()

        configs = result.data or []
        return [_decrypt_config_tokens(c) for c in configs]

    except Exception as e:
        logger.error(f"Failed to get enabled configs: {e}")
        return []


def get_expiring_webhook_subscriptions(
    hours_until_expiry: int = 24,
) -> List[Dict[str, Any]]:
    """
    Get configs with webhook subscriptions expiring soon.

    Args:
        hours_until_expiry: Hours until subscription expires.

    Returns:
        List of configuration dicts needing renewal.
    """
    sb = supabase_client_service_role()

    try:
        # Calculate threshold timestamp
        from datetime import timedelta

        threshold = datetime.now(timezone.utc) + timedelta(hours=hours_until_expiry)

        result = (
            sb.table(TABLE_NAME)
            .select("*")
            .eq("enabled", True)
            .eq("vendor_sync_enabled", True)
            .not_.is_("webhook_subscription_id", "null")
            .lt("webhook_expires_at", threshold.isoformat())
            .execute()
        )

        configs = result.data or []
        return [_decrypt_config_tokens(c) for c in configs]

    except Exception as e:
        logger.error(f"Failed to get expiring subscriptions: {e}")
        return []


def update_webhook_subscription(
    processor_id: str,
    subscription_id: str,
    client_state: str,
    expires_at: datetime,
) -> bool:
    """
    Update webhook subscription details for a processor.

    Args:
        processor_id: Processor UUID.
        subscription_id: BC webhook subscription UUID.
        client_state: Secret for validating webhooks.
        expires_at: Subscription expiration datetime.

    Returns:
        True if updated successfully.
    """
    return update_dynamics_config(
        processor_id=processor_id,
        use_service_role=True,
        webhook_subscription_id=subscription_id,
        webhook_client_state=client_state,
        webhook_expires_at=expires_at.isoformat(),
    ) is not None


def clear_webhook_subscription(processor_id: str) -> bool:
    """
    Clear webhook subscription details for a processor.

    Args:
        processor_id: Processor UUID.

    Returns:
        True if updated successfully.
    """
    return update_dynamics_config(
        processor_id=processor_id,
        use_service_role=True,
        webhook_subscription_id=None,
        webhook_client_state=None,
        webhook_expires_at=None,
    ) is not None


def increment_sync_stats(
    processor_id: str,
    vendors_synced: int = 0,
    invoices_exported: int = 0,
) -> bool:
    """
    Increment sync statistics for a processor atomically.

    Uses RPC function to perform atomic increment, preventing race conditions
    when multiple workers update stats simultaneously.

    Args:
        processor_id: Processor UUID.
        vendors_synced: Number of vendors synced.
        invoices_exported: Number of invoices exported.

    Returns:
        True if updated successfully.
    """
    sb = supabase_client_service_role()

    try:
        # Use RPC for atomic increment to prevent race conditions
        result = sb.rpc(
            "increment_dynamics_sync_stats",
            {
                "p_processor_id": processor_id,
                "p_vendors_synced": vendors_synced,
                "p_invoices_exported": invoices_exported,
            }
        ).execute()

        return bool(result.data)

    except Exception as e:
        # Fallback to non-atomic update if RPC not available
        logger.warning(f"RPC increment failed, using fallback: {e}")
        try:
            config = get_dynamics_config_by_processor(
                processor_id, decrypt_tokens=False, use_service_role=True
            )
            if not config:
                return False

            current_vendors = config.get("total_vendors_synced", 0) or 0
            current_invoices = config.get("total_invoices_exported", 0) or 0

            result = (
                sb.table(TABLE_NAME)
                .update({
                    "total_vendors_synced": current_vendors + vendors_synced,
                    "total_invoices_exported": current_invoices + invoices_exported,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })
                .eq("processor_id", processor_id)
                .execute()
            )

            return bool(result.data)
        except Exception as fallback_error:
            logger.error(f"Failed to increment sync stats: {fallback_error}")
            return False


def update_last_sync_time(
    processor_id: str,
    sync_type: str = "vendor",
) -> bool:
    """
    Update last sync timestamp for a processor.

    Args:
        processor_id: Processor UUID.
        sync_type: Type of sync ("vendor" or "full").

    Returns:
        True if updated successfully.
    """
    now = datetime.now(timezone.utc).isoformat()
    updates = {"updated_at": now}

    if sync_type == "vendor":
        updates["last_vendor_sync_at"] = now
    elif sync_type == "full":
        updates["last_full_sync_at"] = now
        updates["last_vendor_sync_at"] = now

    return update_dynamics_config(
        processor_id=processor_id,
        use_service_role=True,
        **updates,
    ) is not None
