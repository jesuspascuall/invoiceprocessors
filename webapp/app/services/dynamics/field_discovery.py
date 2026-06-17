"""
Field discovery for Microsoft Dynamics 365 Business Central.

This module discovers available fields in the BC API by parsing the $metadata endpoint.
It detects both standard fields and custom extension fields.
"""

import logging
import defusedxml.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.services.db import supabase_client

from .api_client import DynamicsAPIClient
from .config import get_dynamics_config

logger = logging.getLogger(__name__)

# OData/EDMX XML namespaces
EDMX_NS = {
    "edmx": "http://docs.oasis-open.org/odata/ns/edmx",
    "edm": "http://docs.oasis-open.org/odata/ns/edm",
}

# Entity types we care about for field mapping
SUPPORTED_ENTITIES = ["purchaseInvoice", "purchaseInvoiceLine"]

# Known standard fields (not extension fields)
STANDARD_PURCHASE_INVOICE_FIELDS = {
    "id", "number", "vendorId", "vendorNumber", "vendorName",
    "invoiceDate", "dueDate", "currencyCode", "currencyId",
    "vendorInvoiceNumber", "paymentTermsId", "shipmentMethodId",
    "pricesIncludeTax", "discountAmount", "discountAppliedBeforeTax",
    "totalAmountExcludingTax", "totalTaxAmount", "totalAmountIncludingTax",
    "status", "lastModifiedDateTime", "buyFromAddressLine1",
    "buyFromAddressLine2", "buyFromCity", "buyFromCountry",
    "buyFromState", "buyFromPostCode", "payToVendorId",
    "payToVendorNumber", "payToName", "payToAddressLine1",
    "payToAddressLine2", "payToCity", "payToCountry",
    "payToState", "payToPostCode", "shipToName",
    "shipToAddressLine1", "shipToAddressLine2", "shipToCity",
    "shipToCountry", "shipToState", "shipToPostCode",
}

STANDARD_PURCHASE_INVOICE_LINE_FIELDS = {
    "id", "documentId", "sequence", "itemId", "accountId",
    "lineType", "lineObjectNumber", "description", "description2",
    "unitOfMeasureId", "unitOfMeasureCode", "quantity",
    "directUnitCost", "discountAmount", "discountPercent",
    "discountAppliedBeforeTax", "amountExcludingTax", "taxCode",
    "taxPercent", "totalTaxAmount", "amountIncludingTax",
    "invoiceDiscountAllocation", "netAmount", "netTaxAmount",
    "netAmountIncludingTax", "expectedReceiptDate", "itemVariantId",
    "locationId",
}


def fetch_available_fields(
    processor_id: str,
    owner_id: str,
    force_refresh: bool = False,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Fetch available fields from the BC API via $metadata.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        force_refresh: If True, always fetch fresh data from BC.

    Returns:
        Dict mapping entity type to list of field definitions.
        Example: {"purchaseInvoice": [{"name": "x_ProjectCode", "type": "Edm.String", ...}]}
    """
    # Check cache first (unless force refresh)
    if not force_refresh:
        cached = _get_cached_fields(processor_id, owner_id)
        if cached:
            return cached

    # Get config
    config = get_dynamics_config(processor_id, owner_id)
    if not config:
        raise ValueError("No Dynamics configuration found")

    # Fetch metadata from BC
    client = DynamicsAPIClient(processor_id, owner_id)
    metadata_xml = client.get_metadata()

    if not metadata_xml:
        raise ValueError("Failed to fetch metadata from Business Central")

    # Parse the EDMX/XML
    fields = _parse_metadata(metadata_xml)

    # Save to cache
    _save_fields_to_cache(processor_id, owner_id, fields)

    return fields


def get_available_fields(
    processor_id: str,
    owner_id: str,
    entity_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Get cached available fields for a processor.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        entity_type: Optional filter by entity type.

    Returns:
        List of field definitions.
    """
    supabase = supabase_client()

    query = supabase.table("dynamics_available_fields").select("*").eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    )

    if entity_type:
        query = query.eq("entity_type", entity_type)

    result = query.execute()
    return result.data or []


def get_custom_fields_only(
    processor_id: str,
    owner_id: str,
    entity_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Get only custom/extension fields (not standard BC fields).

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        entity_type: Optional filter by entity type.

    Returns:
        List of custom field definitions.
    """
    supabase = supabase_client()

    query = supabase.table("dynamics_available_fields").select("*").eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).eq(
        "is_standard", False
    )

    if entity_type:
        query = query.eq("entity_type", entity_type)

    result = query.execute()
    return result.data or []


def _parse_metadata(metadata_xml: str) -> Dict[str, List[Dict[str, Any]]]:
    """
    Parse EDMX/XML metadata to extract field definitions.

    Args:
        metadata_xml: The raw XML string from $metadata endpoint.

    Returns:
        Dict mapping entity type to list of field definitions.
    """
    fields: Dict[str, List[Dict[str, Any]]] = {
        entity: [] for entity in SUPPORTED_ENTITIES
    }

    try:
        root = ET.fromstring(metadata_xml)
    except ET.ParseError as e:
        logger.error(f"Failed to parse metadata XML: {e}")
        return fields

    # Find all EntityType elements
    for entity_type in root.findall(".//edm:EntityType", EDMX_NS):
        entity_name = entity_type.get("Name", "")

        if entity_name not in SUPPORTED_ENTITIES:
            continue

        # Get standard fields set for this entity
        if entity_name == "purchaseInvoice":
            standard_fields = STANDARD_PURCHASE_INVOICE_FIELDS
        elif entity_name == "purchaseInvoiceLine":
            standard_fields = STANDARD_PURCHASE_INVOICE_LINE_FIELDS
        else:
            standard_fields = set()

        # Extract properties
        for prop in entity_type.findall("edm:Property", EDMX_NS):
            field_name = prop.get("Name", "")
            field_type = prop.get("Type", "Edm.String")

            if not field_name:
                continue

            # Determine if this is a standard or extension field
            is_standard = field_name in standard_fields

            # Extension fields often have prefixes like x_, custom, etc.
            if not is_standard and not _is_extension_field(field_name):
                # Unknown field, assume standard for safety
                is_standard = True

            fields[entity_name].append({
                "name": field_name,
                "type": field_type,
                "is_standard": is_standard,
            })

    return fields


def _is_extension_field(field_name: str) -> bool:
    """
    Check if a field name indicates an extension/custom field.

    Common conventions:
    - x_ prefix
    - custom prefix
    - Company-specific prefixes (often 3-4 letter codes)
    """
    name_lower = field_name.lower()

    # Common extension prefixes
    extension_prefixes = [
        "x_",
        "custom",
        "ext_",
        "ext",
        "usr_",
        "app_",
    ]

    for prefix in extension_prefixes:
        if name_lower.startswith(prefix):
            return True

    return False


def _get_cached_fields(
    processor_id: str,
    owner_id: str,
) -> Optional[Dict[str, List[Dict[str, Any]]]]:
    """
    Get cached fields if they exist and are recent enough.

    Cache is considered valid for 24 hours.
    """
    supabase = supabase_client()

    # Check if we have any cached data
    result = supabase.table("dynamics_available_fields").select(
        "entity_type, field_name, field_type, is_standard, last_fetched_at"
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).limit(1).execute()

    if not result.data:
        return None

    # Check cache age (24 hours)
    first_record = result.data[0]
    last_fetched = first_record.get("last_fetched_at")
    if last_fetched:
        try:
            fetched_dt = datetime.fromisoformat(last_fetched.replace("Z", "+00:00"))
            age_hours = (datetime.now(timezone.utc) - fetched_dt).total_seconds() / 3600
            if age_hours > 24:
                return None  # Cache expired
        except ValueError:
            return None

    # Fetch all cached fields
    all_result = supabase.table("dynamics_available_fields").select(
        "entity_type, field_name, field_type, is_standard"
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()

    # Organize by entity type
    fields: Dict[str, List[Dict[str, Any]]] = {entity: [] for entity in SUPPORTED_ENTITIES}
    for row in all_result.data or []:
        entity = row.get("entity_type", "")
        if entity in fields:
            fields[entity].append({
                "name": row.get("field_name"),
                "type": row.get("field_type"),
                "is_standard": row.get("is_standard", True),
            })

    return fields


def _save_fields_to_cache(
    processor_id: str,
    owner_id: str,
    fields: Dict[str, List[Dict[str, Any]]],
) -> None:
    """
    Save discovered fields to the cache table.
    """
    supabase = supabase_client()
    now = datetime.now(timezone.utc).isoformat()

    # Delete old cached data for this processor
    supabase.table("dynamics_available_fields").delete().eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()

    # Insert new data
    rows = []
    for entity_type, field_list in fields.items():
        for field in field_list:
            rows.append({
                "processor_id": processor_id,
                "owner_id": owner_id,
                "entity_type": entity_type,
                "field_name": field["name"],
                "field_type": field["type"],
                "is_standard": field["is_standard"],
                "last_fetched_at": now,
            })

    if rows:
        supabase.table("dynamics_available_fields").insert(rows).execute()

    logger.info(
        f"Cached {len(rows)} BC fields for processor {processor_id}"
    )


def get_field_stats(processor_id: str, owner_id: str) -> Dict[str, Any]:
    """
    Get statistics about available fields.

    Returns:
        Dict with field counts and last fetch time.
    """
    supabase = supabase_client()

    result = supabase.table("dynamics_available_fields").select(
        "entity_type, is_standard, last_fetched_at"
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()

    if not result.data:
        return {
            "total": 0,
            "standard": 0,
            "custom": 0,
            "last_fetched_at": None,
        }

    total = len(result.data)
    standard = sum(1 for r in result.data if r.get("is_standard"))
    custom = total - standard
    last_fetched = result.data[0].get("last_fetched_at") if result.data else None

    return {
        "total": total,
        "standard": standard,
        "custom": custom,
        "last_fetched_at": last_fetched,
    }
