"""
Proveedor synchronization from Factusol Cloud.

Handles:
- Full sync of all proveedores (manual or cron)
- Creating/updating contacts from proveedor data
- Tracking proveedor mappings
- Reconciliation (detecting new, modified, deleted)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..db_contact import ensure_contact
from ..db_shared import _client, _current_owner, _current_processor, supabase_client_service_role
from .api_client import FactusolAPIClient, FactusolAPIError
from .config import (
    get_factusol_config,
    get_factusol_config_by_processor,
    increment_sync_stats,
    update_last_sync_time,
)

logger = logging.getLogger(__name__)

# Table names
PROVEEDOR_MAPPING_TABLE = "factusol_proveedor_mapping"
SYNC_HISTORY_TABLE = "factusol_sync_history"

# Mapping of Factusol proveedor fields to contact fields
PROVEEDOR_TO_CONTACT_MAPPING = {
    "NOFPRO": "name",           # Nombre fiscal
    "CIFPRO": "tax_id",         # CIF/NIF
    "DOMPRO": "address",        # Domicilio
    "POBPRO": "city",           # Poblacion
    "PROPRO": "province",       # Provincia
    "CPOPRO": "postal_code",    # Codigo postal
    "PAIPRO": "country",        # Pais
    "EMAPRO": "email",          # Email
    "TELPRO": "contact_number", # Telefono
}


@dataclass
class SyncResult:
    """Result of a sync operation."""
    total: int = 0
    synced: int = 0
    created: int = 0
    updated: int = 0
    failed: int = 0
    errors: List[str] = None

    def __post_init__(self):
        if self.errors is None:
            self.errors = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "synced": self.synced,
            "created": self.created,
            "updated": self.updated,
            "failed": self.failed,
            "errors": self.errors[:10],  # Limit errors in response
        }


def _parse_postal_code(value: Optional[str]) -> Optional[int]:
    """Parse postal code string to integer."""
    if not value:
        return None
    try:
        # Remove non-numeric characters
        digits = "".join(c for c in str(value) if c.isdigit())
        return int(digits) if digits else None
    except (ValueError, TypeError):
        return None


def _proveedor_to_contact_data(proveedor: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convert Factusol proveedor data to contact data.

    Args:
        proveedor: Proveedor object from Factusol API.

    Returns:
        Contact data dict.
    """
    contact_data = {}

    for factusol_field, contact_field in PROVEEDOR_TO_CONTACT_MAPPING.items():
        value = proveedor.get(factusol_field)
        if value:
            if contact_field == "postal_code":
                contact_data[contact_field] = _parse_postal_code(str(value))
            elif contact_field == "contact_number":
                # Parse phone number to int if possible
                phone_digits = "".join(c for c in str(value) if c.isdigit())
                try:
                    contact_data[contact_field] = int(phone_digits) if phone_digits else None
                except (ValueError, TypeError):
                    pass
            else:
                contact_data[contact_field] = str(value).strip()

    # Use nombre comercial as fallback for name
    if not contact_data.get("name"):
        nocpro = proveedor.get("NOCPRO")
        if nocpro:
            contact_data["name"] = str(nocpro).strip()

    # Mark as verified (from ERP system)
    contact_data["verified"] = True

    return contact_data


def get_proveedor_mapping(
    processor_id: str,
    proveedor_codigo: str,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get proveedor mapping by Factusol proveedor code.

    Args:
        processor_id: Processor UUID.
        proveedor_codigo: Factusol CODPRO.
        use_service_role: Use service role client.

    Returns:
        Mapping dict or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(PROVEEDOR_MAPPING_TABLE)
            .select("*")
            .eq("processor_id", processor_id)
            .eq("factusol_proveedor_codigo", proveedor_codigo)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to get proveedor mapping: {e}")
        return None


def get_proveedor_mapping_by_contact(
    processor_id: str,
    contact_id: int,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get proveedor mapping by local contact ID.

    Args:
        processor_id: Processor UUID.
        contact_id: Local contact ID.
        use_service_role: Use service role client.

    Returns:
        Mapping dict or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(PROVEEDOR_MAPPING_TABLE)
            .select("*")
            .eq("processor_id", processor_id)
            .eq("contact_id", contact_id)
            .eq("factusol_deleted", False)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to get proveedor mapping by contact: {e}")
        return None


def create_proveedor_mapping(
    processor_id: str,
    owner_id: str,
    proveedor_codigo: str,
    proveedor_nombre: str,
    contact_id: int,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Create a new proveedor mapping.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        proveedor_codigo: Factusol CODPRO.
        proveedor_nombre: Factusol NOFPRO.
        contact_id: Local contact ID.
        use_service_role: Use service role client.

    Returns:
        Created mapping dict or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(PROVEEDOR_MAPPING_TABLE)
            .insert({
                "processor_id": processor_id,
                "owner_id": owner_id,
                "factusol_proveedor_codigo": proveedor_codigo,
                "factusol_proveedor_nombre": proveedor_nombre,
                "contact_id": contact_id,
                "last_synced_at": datetime.now(timezone.utc).isoformat(),
                "factusol_deleted": False,
            })
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to create proveedor mapping: {e}")
        return None


def update_proveedor_mapping(
    mapping_id: str,
    *,
    use_service_role: bool = False,
    **updates,
) -> Optional[Dict[str, Any]]:
    """
    Update a proveedor mapping.

    Args:
        mapping_id: Mapping UUID.
        use_service_role: Use service role client.
        **updates: Fields to update.

    Returns:
        Updated mapping dict or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        updates["last_synced_at"] = datetime.now(timezone.utc).isoformat()
        result = (
            sb.table(PROVEEDOR_MAPPING_TABLE)
            .update(updates)
            .eq("id", mapping_id)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to update proveedor mapping: {e}")
        return None


def sync_single_proveedor(
    processor_id: str,
    owner_id: str,
    proveedor: Dict[str, Any],
    *,
    use_service_role: bool = False,
) -> tuple[bool, bool]:
    """
    Sync a single proveedor to local contact.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        proveedor: Proveedor data from Factusol.
        use_service_role: Use service role client.

    Returns:
        Tuple of (success, is_new).
    """
    proveedor_codigo = proveedor.get("CODPRO")
    if not proveedor_codigo:
        logger.warning("Proveedor without CODPRO, skipping")
        return False, False

    proveedor_nombre = proveedor.get("NOFPRO") or proveedor.get("NOCPRO") or "Sin nombre"

    # Check if mapping exists
    mapping = get_proveedor_mapping(
        processor_id, proveedor_codigo, use_service_role=use_service_role
    )

    # Convert to contact data
    contact_data = _proveedor_to_contact_data(proveedor)

    # Ensure we have required fields
    if not contact_data.get("tax_id"):
        logger.warning(f"Proveedor {proveedor_codigo} without CIF, skipping")
        return False, False

    if not contact_data.get("name"):
        contact_data["name"] = proveedor_nombre

    try:
        # Create or update contact
        contact, is_new = ensure_contact(
            contact_data,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        if not contact:
            logger.error(f"Failed to ensure contact for proveedor {proveedor_codigo}")
            return False, False

        contact_id = contact.get("id")

        if mapping:
            # Update existing mapping
            update_proveedor_mapping(
                mapping["id"],
                use_service_role=use_service_role,
                factusol_proveedor_nombre=proveedor_nombre,
                contact_id=contact_id,
                factusol_deleted=False,
            )
        else:
            # Create new mapping
            create_proveedor_mapping(
                processor_id,
                owner_id,
                proveedor_codigo,
                proveedor_nombre,
                contact_id,
                use_service_role=use_service_role,
            )

        return True, is_new

    except Exception as e:
        logger.error(f"Failed to sync proveedor {proveedor_codigo}: {e}")
        return False, False


def sync_all_proveedores(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
) -> Dict[str, Any]:
    """
    Sync all proveedores from Factusol to local contacts.

    Args:
        processor_id: Processor UUID (uses context if not provided).
        owner_id: Owner UUID (uses context if not provided).
        use_service_role: Use service role for DB operations.

    Returns:
        Sync result dict.
    """
    pid = processor_id or _current_processor()
    oid = owner_id or _current_owner()

    result = SyncResult()

    # Get config
    if use_service_role:
        config = get_factusol_config_by_processor(pid, use_service_role=True)
    else:
        config = get_factusol_config(processor_id=pid, owner_id=oid)

    if not config or not config.get("enabled"):
        logger.warning(f"Factusol not enabled for processor {pid}")
        return result.to_dict()

    try:
        # Create API client
        with FactusolAPIClient(pid, oid, use_service_role=use_service_role) as client:
            # Get all proveedores
            proveedores = client.list_proveedores()
            result.total = len(proveedores)

            logger.info(f"Syncing {result.total} proveedores for processor {pid}")

            for proveedor in proveedores:
                success, is_new = sync_single_proveedor(
                    pid, oid, proveedor, use_service_role=use_service_role
                )

                if success:
                    result.synced += 1
                    if is_new:
                        result.created += 1
                    else:
                        result.updated += 1
                else:
                    result.failed += 1
                    codigo = proveedor.get("CODPRO", "unknown")
                    result.errors.append(f"Failed to sync {codigo}")

        # Update sync stats
        if result.synced > 0:
            increment_sync_stats(pid, proveedores_synced=result.synced)
        update_last_sync_time(pid, sync_type="proveedor")

        logger.info(
            f"Proveedor sync complete: {result.synced}/{result.total} synced, "
            f"{result.created} created, {result.updated} updated, {result.failed} failed"
        )

    except FactusolAPIError as e:
        logger.error(f"Factusol API error during sync: {e}")
        result.errors.append(f"API error: {e}")

    except Exception as e:
        logger.error(f"Unexpected error during sync: {e}")
        result.errors.append(f"Error: {e}")

    return result.to_dict()


def reconcile_proveedores(
    processor_id: str,
    owner_id: str,
    *,
    use_service_role: bool = False,
) -> Dict[str, Any]:
    """
    Reconcile proveedores: detect new, modified, and deleted.

    This is run by the daily cron job to ensure consistency.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role for DB operations.

    Returns:
        Reconciliation result dict.
    """
    result = {
        "total_in_factusol": 0,
        "total_mappings": 0,
        "new": 0,
        "deleted": 0,
        "synced": 0,
    }

    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        # Get all proveedores from Factusol
        with FactusolAPIClient(processor_id, owner_id, use_service_role=use_service_role) as client:
            proveedores = client.list_proveedores()
            result["total_in_factusol"] = len(proveedores)

        # Get all existing mappings
        mappings_result = (
            sb.table(PROVEEDOR_MAPPING_TABLE)
            .select("*")
            .eq("processor_id", processor_id)
            .eq("factusol_deleted", False)
            .execute()
        )
        mappings = {m["factusol_proveedor_codigo"]: m for m in (mappings_result.data or [])}
        result["total_mappings"] = len(mappings)

        # Build set of current Factusol codes
        factusol_codes = {p.get("CODPRO") for p in proveedores if p.get("CODPRO")}

        # Detect deleted: in mappings but not in Factusol
        for codigo, mapping in mappings.items():
            if codigo not in factusol_codes:
                # Mark as deleted
                update_proveedor_mapping(
                    mapping["id"],
                    use_service_role=use_service_role,
                    factusol_deleted=True,
                )
                result["deleted"] += 1

        # Sync all current proveedores (creates new, updates existing)
        for proveedor in proveedores:
            codigo = proveedor.get("CODPRO")
            if not codigo:
                continue

            if codigo not in mappings:
                result["new"] += 1

            success, _ = sync_single_proveedor(
                processor_id, owner_id, proveedor, use_service_role=use_service_role
            )
            if success:
                result["synced"] += 1

        # Update sync time
        update_last_sync_time(processor_id, sync_type="proveedor")

        logger.info(
            f"Reconciliation complete: {result['synced']} synced, "
            f"{result['new']} new, {result['deleted']} deleted"
        )

    except Exception as e:
        logger.error(f"Reconciliation failed: {e}")
        result["error"] = str(e)

    return result


def create_sync_history(
    processor_id: str,
    owner_id: str,
    sync_type: str,
    *,
    use_service_role: bool = False,
) -> Optional[str]:
    """
    Create a sync history record (started state).

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        sync_type: Type of sync ('manual', 'cron', 'reconciliation').
        use_service_role: Use service role client.

    Returns:
        Sync history ID or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(SYNC_HISTORY_TABLE)
            .insert({
                "processor_id": processor_id,
                "owner_id": owner_id,
                "sync_type": sync_type,
                "status": "started",
                "started_at": datetime.now(timezone.utc).isoformat(),
            })
            .execute()
        )
        return result.data[0]["id"] if result.data else None
    except Exception as e:
        logger.error(f"Failed to create sync history: {e}")
        return None


def update_sync_history(
    sync_id: str,
    status: str,
    *,
    items_processed: int = 0,
    items_succeeded: int = 0,
    items_failed: int = 0,
    error_message: Optional[str] = None,
    error_details: Optional[Dict] = None,
    use_service_role: bool = False,
) -> bool:
    """
    Update a sync history record.

    Args:
        sync_id: Sync history UUID.
        status: New status ('completed', 'partial', 'failed').
        items_processed: Total items processed.
        items_succeeded: Items that succeeded.
        items_failed: Items that failed.
        error_message: Error message if failed.
        error_details: Additional error details.
        use_service_role: Use service role client.

    Returns:
        True if updated successfully.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    now = datetime.now(timezone.utc)

    try:
        updates = {
            "status": status,
            "items_processed": items_processed,
            "items_succeeded": items_succeeded,
            "items_failed": items_failed,
            "completed_at": now.isoformat(),
        }

        if error_message:
            updates["error_message"] = error_message

        if error_details:
            updates["error_details"] = error_details

        result = (
            sb.table(SYNC_HISTORY_TABLE)
            .update(updates)
            .eq("id", sync_id)
            .execute()
        )
        return bool(result.data)
    except Exception as e:
        logger.error(f"Failed to update sync history: {e}")
        return False
