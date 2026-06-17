"""
CRUD operations for Factusol Cloud configuration.

Manages processor_factusol_config table which stores API credentials,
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

TABLE_NAME = "processor_factusol_config"


def _decrypt_config_credentials(config: Dict[str, Any]) -> Dict[str, Any]:
    """Decrypt api_password and access_token in config dict."""
    if not config:
        return config

    if config.get("api_password"):
        try:
            config["api_password"] = decrypt_token(config["api_password"])
        except Exception as e:
            logger.warning(f"Failed to decrypt api_password: {e}")

    if config.get("access_token"):
        try:
            config["access_token"] = decrypt_token(config["access_token"])
        except Exception as e:
            logger.warning(f"Failed to decrypt access_token: {e}")

    return config


def _encrypt_config_credentials(data: Dict[str, Any]) -> Dict[str, Any]:
    """Encrypt api_password and access_token before storage."""
    result = dict(data)

    if "api_password" in result and result["api_password"]:
        result["api_password"] = encrypt_token(result["api_password"])

    if "access_token" in result and result["access_token"]:
        result["access_token"] = encrypt_token(result["access_token"])

    return result


def get_factusol_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    *,
    decrypt_credentials: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Get Factusol configuration for a processor.

    Args:
        processor_id: Processor UUID (uses context if not provided).
        owner_id: Owner UUID (uses context if not provided).
        decrypt_credentials: Whether to decrypt credentials (default True).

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
        if decrypt_credentials:
            config = _decrypt_config_credentials(config)

        return config

    except Exception as e:
        logger.error(f"Failed to get factusol config: {e}")
        return None


def get_factusol_config_by_processor(
    processor_id: str,
    *,
    owner_id: Optional[str] = None,
    decrypt_credentials: bool = True,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get Factusol configuration by processor_id (for cron jobs).

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID (optional, adds additional validation).
        decrypt_credentials: Whether to decrypt credentials.
        use_service_role: Use service role client (bypasses RLS).

    Returns:
        Configuration dict or None if not found.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        query = (
            sb.table(TABLE_NAME)
            .select("*")
            .eq("processor_id", processor_id)
        )

        # Add owner_id filter if provided for additional security
        if owner_id:
            query = query.eq("owner_id", owner_id)

        result = query.limit(1).execute()

        if not result.data:
            return None

        config = result.data[0]
        if decrypt_credentials:
            config = _decrypt_config_credentials(config)

        return config

    except Exception as e:
        logger.error(f"Failed to get factusol config by processor: {e}")
        return None


def create_factusol_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Create a new Factusol configuration for a processor.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        **kwargs: Additional config fields (codigo_fabricante, api_email, api_password, etc.).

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
        "proveedor_sync_enabled": False,
        "factura_export_enabled": False,
        **kwargs,
    }

    # Encrypt credentials if present
    data = _encrypt_config_credentials(data)

    sb = _client()
    result = sb.table(TABLE_NAME).insert(data).execute()

    if not result.data:
        raise Exception("Failed to create factusol config")

    config = result.data[0]
    return _decrypt_config_credentials(config)


def update_factusol_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
    **updates,
) -> Optional[Dict[str, Any]]:
    """
    Update Factusol configuration for a processor.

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
        return get_factusol_config(processor_id=pid, owner_id=oid)

    # Encrypt credentials if being updated
    data = _encrypt_config_credentials(dict(updates))
    data["updated_at"] = datetime.now(timezone.utc).isoformat()

    sb = supabase_client_service_role() if use_service_role else _client()

    query = sb.table(TABLE_NAME).update(data).eq("processor_id", pid)
    if oid and not use_service_role:
        query = query.eq("owner_id", oid)

    result = query.execute()

    if not result.data:
        return None

    config = result.data[0]
    return _decrypt_config_credentials(config)


def delete_factusol_config(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> bool:
    """
    Delete Factusol configuration for a processor.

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
        logger.error(f"Failed to delete factusol config: {e}")
        return False


def get_all_enabled_configs(
    *,
    proveedor_sync: bool = False,
    factura_export: bool = False,
) -> List[Dict[str, Any]]:
    """
    Get all enabled Factusol configurations (for cron jobs).

    Args:
        proveedor_sync: Filter by proveedor_sync_enabled.
        factura_export: Filter by factura_export_enabled.

    Returns:
        List of configuration dicts (credentials decrypted).
    """
    sb = supabase_client_service_role()

    try:
        query = sb.table(TABLE_NAME).select("*").eq("enabled", True)

        if proveedor_sync:
            query = query.eq("proveedor_sync_enabled", True)

        if factura_export:
            query = query.eq("factura_export_enabled", True)

        result = query.execute()

        configs = result.data or []
        return [_decrypt_config_credentials(c) for c in configs]

    except Exception as e:
        logger.error(f"Failed to get enabled configs: {e}")
        return []


def increment_sync_stats(
    processor_id: str,
    proveedores_synced: int = 0,
    facturas_exported: int = 0,
) -> bool:
    """
    Atomically increment sync statistics for a processor.

    Uses a PostgreSQL RPC function to ensure atomic increment,
    preventing race conditions when multiple sync operations run concurrently.

    Args:
        processor_id: Processor UUID.
        proveedores_synced: Number of proveedores synced.
        facturas_exported: Number of facturas exported.

    Returns:
        True if updated successfully.
    """
    sb = supabase_client_service_role()

    try:
        # Use RPC for atomic increment to avoid race conditions
        result = sb.rpc(
            "factusol_increment_sync_stats",
            {
                "p_processor_id": processor_id,
                "p_proveedores_synced": proveedores_synced,
                "p_facturas_exported": facturas_exported,
            }
        ).execute()

        return result.data is True

    except Exception as e:
        logger.error(f"Failed to increment sync stats: {e}")
        return False


def update_last_sync_time(
    processor_id: str,
    sync_type: str = "proveedor",
) -> bool:
    """
    Update last sync timestamp for a processor.

    Args:
        processor_id: Processor UUID.
        sync_type: Type of sync ("proveedor" or "factura").

    Returns:
        True if updated successfully.
    """
    now = datetime.now(timezone.utc).isoformat()
    updates = {"updated_at": now}

    if sync_type == "proveedor":
        updates["last_proveedor_sync_at"] = now
    elif sync_type == "factura":
        updates["last_factura_export_at"] = now

    return update_factusol_config(
        processor_id=processor_id,
        use_service_role=True,
        **updates,
    ) is not None
