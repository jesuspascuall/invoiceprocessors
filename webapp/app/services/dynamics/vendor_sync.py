"""
Vendor synchronization from Dynamics 365 Business Central.

Handles:
- Syncing individual vendors (from webhooks)
- Full sync of all vendors (manual or reconciliation)
- Creating/updating contacts from vendor data
- Tracking vendor mappings
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from ..db_shared import _client, supabase_client_service_role
from .api_client import DynamicsAPIClient, DynamicsNotFoundError
from .config import (
    get_dynamics_config,
    get_dynamics_config_by_processor,
    increment_sync_stats,
    update_last_sync_time,
)

logger = logging.getLogger(__name__)

# Table names
VENDOR_MAPPING_TABLE = "dynamics_vendor_mapping"
SYNC_HISTORY_TABLE = "dynamics_sync_history"

# Mapping of BC vendor fields to contact fields
VENDOR_TO_CONTACT_MAPPING = {
    "displayName": "name",
    "taxRegistrationNumber": "tax_id",
    "addressLine1": "address",
    "city": "city",
    "postalCode": "postal_code",
    "state": "province",
    "country": "country",
    "email": "email",
    "phoneNumber": "contact_number",
}


def _parse_postal_code(value: Optional[str]) -> Optional[int]:
    """
    Parse postal code string to integer.

    Note: The contacts table schema uses integer for postal_code, which means:
    - Leading zeros are lost (e.g., "08001" becomes 8001)
    - Non-numeric postal codes (e.g., UK "SW1A 1AA") lose letter parts

    This is a known limitation. For full postal code support, the schema
    would need to be migrated to use TEXT type instead of INTEGER.

    Args:
        value: Postal code string from BC.

    Returns:
        Integer postal code or None if not parseable.
    """
    if not value:
        return None
    try:
        value_str = str(value).strip()

        # Try direct integer conversion first (handles "12345")
        if value_str.isdigit():
            return int(value_str)

        # Extract numeric part for mixed codes (handles "08001-ABC" or "SW1A 1AA")
        digits = "".join(c for c in value_str if c.isdigit())
        if digits:
            parsed = int(digits)
            # Log if we're losing information
            if value_str != str(parsed):
                logger.debug(
                    f"Postal code '{value_str}' converted to {parsed} (data loss expected)"
                )
            return parsed

        return None
    except (ValueError, TypeError):
        return None


def _vendor_to_contact_data(vendor: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convert BC vendor data to contact data.

    Args:
        vendor: Vendor object from BC API.

    Returns:
        Contact data dict with fields mapped from BC vendor format.
    """
    contact_data = {}

    for bc_field, contact_field in VENDOR_TO_CONTACT_MAPPING.items():
        value = vendor.get(bc_field)
        if value:
            if contact_field == "postal_code":
                parsed_code = _parse_postal_code(str(value))
                if parsed_code is not None:
                    contact_data[contact_field] = parsed_code
            elif contact_field == "contact_number":
                # Phone numbers: extract digits only for numeric storage
                # The table expects numeric, so we need to convert
                phone_str = str(value).strip()
                phone_digits = "".join(c for c in phone_str if c.isdigit())
                if phone_digits:
                    try:
                        contact_data[contact_field] = int(phone_digits)
                    except ValueError:
                        pass
            else:
                contact_data[contact_field] = str(value).strip()

    # Combine address lines if present
    addr1 = vendor.get("addressLine1", "")
    addr2 = vendor.get("addressLine2", "")
    if addr2:
        contact_data["address"] = f"{addr1}, {addr2}".strip(", ")
    elif addr1:
        contact_data["address"] = addr1.strip()

    return contact_data


def get_vendor_mapping(
    processor_id: str,
    bc_vendor_id: str,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get vendor mapping by BC vendor ID.

    Args:
        processor_id: Processor UUID.
        bc_vendor_id: BC vendor UUID.
        use_service_role: Use service role client.

    Returns:
        Mapping dict or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(VENDOR_MAPPING_TABLE)
            .select("*")
            .eq("processor_id", processor_id)
            .eq("bc_vendor_id", bc_vendor_id)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to get vendor mapping: {e}")
        return None


def get_vendor_mapping_by_contact(
    processor_id: str,
    contact_id: int,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get vendor mapping by local contact ID.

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
            sb.table(VENDOR_MAPPING_TABLE)
            .select("*")
            .eq("processor_id", processor_id)
            .eq("contact_id", contact_id)
            .eq("bc_deleted", False)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to get vendor mapping by contact: {e}")
        return None


def get_all_vendor_mappings(
    processor_id: str,
    *,
    include_deleted: bool = False,
    use_service_role: bool = False,
) -> List[Dict[str, Any]]:
    """
    Get all vendor mappings for a processor.

    Args:
        processor_id: Processor UUID.
        include_deleted: Include deleted vendors.
        use_service_role: Use service role client.

    Returns:
        List of mapping dicts.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        query = sb.table(VENDOR_MAPPING_TABLE).select("*").eq("processor_id", processor_id)

        if not include_deleted:
            query = query.eq("bc_deleted", False)

        result = query.execute()
        return result.data or []
    except Exception as e:
        logger.error(f"Failed to get vendor mappings: {e}")
        return []


def create_vendor_mapping(
    processor_id: str,
    owner_id: str,
    vendor: Dict[str, Any],
    contact_id: int,
    *,
    sync_source: str = "webhook",
    use_service_role: bool = False,
) -> Dict[str, Any]:
    """
    Create a new vendor mapping.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        vendor: BC vendor data.
        contact_id: Local contact ID.
        sync_source: Source of sync (webhook, manual, reconciliation).
        use_service_role: Use service role client.

    Returns:
        Created mapping dict.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    data = {
        "processor_id": processor_id,
        "owner_id": owner_id,
        "bc_vendor_id": vendor.get("id"),
        "bc_vendor_number": vendor.get("number"),
        "bc_vendor_name": vendor.get("displayName"),
        "bc_last_modified": vendor.get("lastModifiedDateTime"),
        "bc_deleted": False,
        "contact_id": contact_id,
        "sync_source": sync_source,
        "last_synced_at": datetime.now(timezone.utc).isoformat(),
    }

    result = sb.table(VENDOR_MAPPING_TABLE).insert(data).execute()
    return result.data[0] if result.data else data


def update_vendor_mapping(
    mapping_id: str,
    updates: Dict[str, Any],
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Update a vendor mapping.

    Args:
        mapping_id: Mapping UUID.
        updates: Fields to update.
        use_service_role: Use service role client.

    Returns:
        Updated mapping or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    updates["updated_at"] = datetime.now(timezone.utc).isoformat()

    try:
        result = sb.table(VENDOR_MAPPING_TABLE).update(updates).eq("id", mapping_id).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to update vendor mapping: {e}")
        return None


def create_contact_from_vendor(
    processor_id: str,
    owner_id: str,
    vendor: Dict[str, Any],
    *,
    use_service_role: bool = False,
) -> Tuple[int, bool]:
    """
    Create a new contact from BC vendor data.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        vendor: BC vendor data.
        use_service_role: Use service role client.

    Returns:
        Tuple of (contact_id, is_new).
    """
    from ..db_contact import create_contact, ensure_contact

    contact_data = _vendor_to_contact_data(vendor)

    # Try to find existing contact by tax_id or name
    try:
        contact_id, is_new = ensure_contact(
            raw_data=contact_data,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return contact_id, is_new
    except Exception as e:
        logger.error(f"Failed with ensure_contact, trying create_contact: {e}")

    # Fallback to direct create
    try:
        contact = create_contact(
            contact_data=contact_data,
            verified_status=True,  # BC vendors are verified by default
            processor_id=processor_id,
            owner_id=owner_id,
        )
        return contact["id"], True
    except Exception as e:
        logger.error(f"Failed to create contact from vendor: {e}")
        raise


def update_contact_from_vendor(
    contact_id: int,
    vendor: Dict[str, Any],
    *,
    use_service_role: bool = False,
) -> bool:
    """
    Update an existing contact with vendor data.

    Args:
        contact_id: Local contact ID.
        vendor: BC vendor data.
        use_service_role: Use service role client.

    Returns:
        True if updated successfully.
    """
    from ..db_contact import update_contact_fields

    contact_data = _vendor_to_contact_data(vendor)

    try:
        update_contact_fields(contact_id, contact_data)
        return True
    except Exception as e:
        logger.error(f"Failed to update contact from vendor: {e}")
        return False


def mark_vendor_deleted(
    processor_id: str,
    bc_vendor_id: str,
    *,
    use_service_role: bool = True,
) -> bool:
    """
    Mark a vendor mapping as deleted (soft delete).

    Args:
        processor_id: Processor UUID.
        bc_vendor_id: BC vendor UUID.
        use_service_role: Use service role client.

    Returns:
        True if marked successfully.
    """
    mapping = get_vendor_mapping(
        processor_id, bc_vendor_id, use_service_role=use_service_role
    )

    if not mapping:
        return False

    return update_vendor_mapping(
        mapping["id"],
        {"bc_deleted": True},
        use_service_role=use_service_role,
    ) is not None


def sync_single_vendor(
    processor_id: str,
    owner_id: str,
    bc_vendor_id: str,
    change_type: str,
    *,
    use_service_role: bool = True,
) -> Dict[str, Any]:
    """
    Sync a single vendor from BC (called by webhook handler).

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        bc_vendor_id: BC vendor UUID.
        change_type: Type of change (created, updated, deleted).
        use_service_role: Use service role client.

    Returns:
        Result dict with status and details.
    """
    result = {
        "vendor_id": bc_vendor_id,
        "change_type": change_type,
        "status": "pending",
        "contact_id": None,
        "error": None,
    }

    try:
        # Get config to get company_id
        config = get_dynamics_config_by_processor(
            processor_id, use_service_role=use_service_role
        )

        if not config:
            result["status"] = "error"
            result["error"] = "Configuration not found"
            return result

        company_id = config.get("company_id")
        if not company_id:
            result["status"] = "error"
            result["error"] = "Company not selected"
            return result

        # Handle deletion
        if change_type == "deleted":
            success = mark_vendor_deleted(
                processor_id, bc_vendor_id, use_service_role=use_service_role
            )
            result["status"] = "deleted" if success else "not_found"
            return result

        # Get vendor details from BC
        with DynamicsAPIClient(processor_id, use_service_role=True) as client:
            try:
                vendor = client.get_vendor(company_id, bc_vendor_id)
            except DynamicsNotFoundError:
                # Vendor was deleted in BC
                mark_vendor_deleted(
                    processor_id, bc_vendor_id, use_service_role=use_service_role
                )
                result["status"] = "deleted"
                return result

        # Check if mapping exists
        mapping = get_vendor_mapping(
            processor_id, bc_vendor_id, use_service_role=use_service_role
        )

        if mapping:
            # Update existing contact
            contact_id = mapping.get("contact_id")
            if contact_id:
                update_contact_from_vendor(
                    contact_id, vendor, use_service_role=use_service_role
                )

            # Update mapping
            update_vendor_mapping(
                mapping["id"],
                {
                    "bc_vendor_name": vendor.get("displayName"),
                    "bc_last_modified": vendor.get("lastModifiedDateTime"),
                    "last_synced_at": datetime.now(timezone.utc).isoformat(),
                    "sync_source": "webhook",
                },
                use_service_role=use_service_role,
            )

            result["status"] = "updated"
            result["contact_id"] = contact_id

        else:
            # Create new contact and mapping
            contact_id, is_new = create_contact_from_vendor(
                processor_id, owner_id, vendor, use_service_role=use_service_role
            )

            create_vendor_mapping(
                processor_id,
                owner_id,
                vendor,
                contact_id,
                sync_source="webhook",
                use_service_role=use_service_role,
            )

            result["status"] = "created" if is_new else "linked"
            result["contact_id"] = contact_id

        # Update stats
        increment_sync_stats(processor_id, vendors_synced=1)

        return result

    except Exception as e:
        logger.error(f"Failed to sync vendor {bc_vendor_id}: {e}")
        result["status"] = "error"
        result["error"] = str(e)
        return result


def sync_all_vendors(
    processor_id: str,
    owner_id: str,
    *,
    use_service_role: bool = True,
) -> Dict[str, Any]:
    """
    Sync all vendors from BC (manual sync or initial import).

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role client.

    Returns:
        Result dict with counts and details.
    """
    result = {
        "status": "started",
        "total": 0,
        "created": 0,
        "updated": 0,
        "errors": 0,
        "error_details": [],
    }

    try:
        # Get config
        config = get_dynamics_config_by_processor(
            processor_id, use_service_role=use_service_role
        )

        if not config:
            result["status"] = "error"
            result["error_details"].append("Configuration not found")
            return result

        company_id = config.get("company_id")
        if not company_id:
            result["status"] = "error"
            result["error_details"].append("Company not selected")
            return result

        # Get all vendors from BC
        with DynamicsAPIClient(processor_id, use_service_role=True) as client:
            vendors = list(client.get_all_vendors(company_id))

        result["total"] = len(vendors)

        # Process each vendor
        for vendor in vendors:
            try:
                bc_vendor_id = vendor.get("id")
                mapping = get_vendor_mapping(
                    processor_id, bc_vendor_id, use_service_role=use_service_role
                )

                if mapping:
                    # Update existing
                    contact_id = mapping.get("contact_id")
                    if contact_id:
                        update_contact_from_vendor(
                            contact_id, vendor, use_service_role=use_service_role
                        )

                    update_vendor_mapping(
                        mapping["id"],
                        {
                            "bc_vendor_name": vendor.get("displayName"),
                            "bc_last_modified": vendor.get("lastModifiedDateTime"),
                            "last_synced_at": datetime.now(timezone.utc).isoformat(),
                            "sync_source": "manual",
                        },
                        use_service_role=use_service_role,
                    )
                    result["updated"] += 1

                else:
                    # Create new
                    contact_id, _ = create_contact_from_vendor(
                        processor_id, owner_id, vendor, use_service_role=use_service_role
                    )

                    create_vendor_mapping(
                        processor_id,
                        owner_id,
                        vendor,
                        contact_id,
                        sync_source="manual",
                        use_service_role=use_service_role,
                    )
                    result["created"] += 1

            except Exception as e:
                result["errors"] += 1
                result["error_details"].append(
                    f"Vendor {vendor.get('displayName', 'unknown')}: {str(e)}"
                )

        # Update stats and last sync time
        increment_sync_stats(processor_id, vendors_synced=result["created"] + result["updated"])
        update_last_sync_time(processor_id, sync_type="full")

        result["status"] = "completed" if result["errors"] == 0 else "partial"
        return result

    except Exception as e:
        logger.error(f"Failed to sync all vendors: {e}")
        result["status"] = "error"
        result["error_details"].append(str(e))
        return result


def reconcile_vendors(
    processor_id: str,
    owner_id: str,
    *,
    use_service_role: bool = True,
) -> Dict[str, Any]:
    """
    Reconcile vendors between BC and local mappings.

    Detects:
    - New vendors in BC that we don't have
    - Vendors deleted from BC
    - Vendors modified since last sync

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role client.

    Returns:
        Reconciliation result dict.
    """
    result = {
        "status": "started",
        "new_vendors": 0,
        "updated_vendors": 0,
        "deleted_vendors": 0,
        "errors": 0,
    }

    try:
        config = get_dynamics_config_by_processor(
            processor_id, use_service_role=use_service_role
        )

        if not config:
            result["status"] = "error"
            return result

        company_id = config.get("company_id")
        if not company_id:
            result["status"] = "error"
            return result

        # Get all vendors from BC
        with DynamicsAPIClient(processor_id, use_service_role=True) as client:
            bc_vendors = {v["id"]: v for v in client.get_all_vendors(company_id)}

        # Get local mappings
        local_mappings = get_all_vendor_mappings(
            processor_id, include_deleted=False, use_service_role=use_service_role
        )
        local_vendor_ids = {m["bc_vendor_id"] for m in local_mappings}

        # Find new vendors (in BC but not locally)
        for bc_vendor_id, vendor in bc_vendors.items():
            if bc_vendor_id not in local_vendor_ids:
                try:
                    contact_id, _ = create_contact_from_vendor(
                        processor_id, owner_id, vendor, use_service_role=use_service_role
                    )
                    create_vendor_mapping(
                        processor_id,
                        owner_id,
                        vendor,
                        contact_id,
                        sync_source="reconciliation",
                        use_service_role=use_service_role,
                    )
                    result["new_vendors"] += 1
                except Exception as e:
                    logger.error(f"Reconciliation: failed to create vendor: {e}")
                    result["errors"] += 1

        # Find deleted vendors (locally but not in BC)
        for mapping in local_mappings:
            bc_vendor_id = mapping["bc_vendor_id"]
            if bc_vendor_id not in bc_vendors:
                mark_vendor_deleted(
                    processor_id, bc_vendor_id, use_service_role=use_service_role
                )
                result["deleted_vendors"] += 1

        # Check for updates (compare lastModifiedDateTime)
        for mapping in local_mappings:
            bc_vendor_id = mapping["bc_vendor_id"]
            if bc_vendor_id in bc_vendors:
                vendor = bc_vendors[bc_vendor_id]
                bc_modified = vendor.get("lastModifiedDateTime")
                local_modified = mapping.get("bc_last_modified")

                if bc_modified and local_modified and bc_modified > local_modified:
                    try:
                        contact_id = mapping.get("contact_id")
                        if contact_id:
                            update_contact_from_vendor(
                                contact_id, vendor, use_service_role=use_service_role
                            )

                        update_vendor_mapping(
                            mapping["id"],
                            {
                                "bc_vendor_name": vendor.get("displayName"),
                                "bc_last_modified": bc_modified,
                                "last_synced_at": datetime.now(timezone.utc).isoformat(),
                                "sync_source": "reconciliation",
                            },
                            use_service_role=use_service_role,
                        )
                        result["updated_vendors"] += 1
                    except Exception as e:
                        logger.error(f"Reconciliation: failed to update vendor: {e}")
                        result["errors"] += 1

        # Update stats
        total_synced = result["new_vendors"] + result["updated_vendors"]
        if total_synced > 0:
            increment_sync_stats(processor_id, vendors_synced=total_synced)

        update_last_sync_time(processor_id, sync_type="vendor")

        result["status"] = "completed" if result["errors"] == 0 else "partial"
        return result

    except Exception as e:
        logger.error(f"Reconciliation failed: {e}")
        result["status"] = "error"
        return result
