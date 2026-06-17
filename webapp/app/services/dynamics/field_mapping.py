"""
Field mapping for Microsoft Dynamics 365 Business Central.

This module manages the mapping between custom fields in our app
and fields in BC's Purchase Invoice/Line entities.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.services.db import supabase_client

logger = logging.getLogger(__name__)


def get_field_mappings(
    processor_id: str,
    owner_id: str,
    source_entity: Optional[str] = None,
    enabled_only: bool = True,
) -> List[Dict[str, Any]]:
    """
    Get field mappings for a processor.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        source_entity: Optional filter by source entity ('invoice' or 'invoice_item').
        enabled_only: If True, only return enabled mappings.

    Returns:
        List of field mapping records.
    """
    supabase = supabase_client()

    query = supabase.table("dynamics_field_mapping").select("*").eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    )

    if source_entity:
        query = query.eq("source_entity", source_entity)

    if enabled_only:
        query = query.eq("enabled", True)

    result = query.execute()
    return result.data or []


def get_field_mapping(
    mapping_id: str,
    processor_id: str,
    owner_id: str,
) -> Optional[Dict[str, Any]]:
    """
    Get a single field mapping by ID.

    Args:
        mapping_id: The mapping UUID.
        processor_id: The processor ID.
        owner_id: The owner ID.

    Returns:
        Field mapping record if found.
    """
    supabase = supabase_client()

    result = supabase.table("dynamics_field_mapping").select("*").eq(
        "id", mapping_id
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()

    if result.data:
        return result.data[0]
    return None


def create_field_mapping(
    processor_id: str,
    owner_id: str,
    source_entity: str,
    source_field: str,
    target_entity: str,
    target_field: str,
    transform_type: Optional[str] = None,
    transform_config: Optional[Dict] = None,
) -> Dict[str, Any]:
    """
    Create a new field mapping.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        source_entity: Source entity ('invoice' or 'invoice_item').
        source_field: Field name in custom_fields.
        target_entity: Target BC entity ('purchaseInvoice' or 'purchaseInvoiceLine').
        target_field: Field name in BC entity.
        transform_type: Optional transformation type.
        transform_config: Optional transformation configuration.

    Returns:
        Created field mapping record.
    """
    supabase = supabase_client()
    now = datetime.now(timezone.utc).isoformat()

    data = {
        "processor_id": processor_id,
        "owner_id": owner_id,
        "source_entity": source_entity,
        "source_field": source_field,
        "target_entity": target_entity,
        "target_field": target_field,
        "transform_type": transform_type or "none",
        "transform_config": transform_config or {},
        "enabled": True,
        "created_at": now,
        "updated_at": now,
    }

    result = supabase.table("dynamics_field_mapping").insert(data).execute()
    return result.data[0] if result.data else data


def update_field_mapping(
    mapping_id: str,
    processor_id: str,
    owner_id: str,
    updates: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Update a field mapping.

    Args:
        mapping_id: The mapping UUID.
        processor_id: The processor ID.
        owner_id: The owner ID.
        updates: Fields to update.

    Returns:
        Updated field mapping record.
    """
    supabase = supabase_client()

    # Only allow updating certain fields
    allowed_fields = {
        "target_field", "transform_type", "transform_config", "enabled"
    }
    filtered_updates = {k: v for k, v in updates.items() if k in allowed_fields}
    filtered_updates["updated_at"] = datetime.now(timezone.utc).isoformat()

    result = supabase.table("dynamics_field_mapping").update(
        filtered_updates
    ).eq(
        "id", mapping_id
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()

    return result.data[0] if result.data else {}


def delete_field_mapping(
    mapping_id: str,
    processor_id: str,
    owner_id: str,
) -> bool:
    """
    Delete a field mapping.

    Args:
        mapping_id: The mapping UUID.
        processor_id: The processor ID.
        owner_id: The owner ID.

    Returns:
        True if deleted.
    """
    supabase = supabase_client()

    supabase.table("dynamics_field_mapping").delete().eq(
        "id", mapping_id
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()

    return True


def get_mapped_fields_for_export(
    processor_id: str,
    owner_id: str,
    invoice: Dict[str, Any],
    items: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Apply field mappings to get additional fields for BC export.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        invoice: Invoice record with custom_fields.
        items: Optional list of invoice items with custom_fields.

    Returns:
        Dict with:
        - header_fields: Additional fields for purchaseInvoice
        - line_fields: List of additional fields per line
    """
    result = {
        "header_fields": {},
        "line_fields": [],
    }

    # Get all enabled mappings
    mappings = get_field_mappings(processor_id, owner_id)

    # Process header mappings
    invoice_custom = invoice.get("custom_fields") or {}
    for mapping in mappings:
        if mapping.get("source_entity") != "invoice":
            continue

        source_field = mapping.get("source_field", "")
        source_value = invoice_custom.get(source_field)

        if source_value is None:
            continue

        target_field = mapping.get("target_field", "")
        transformed = _apply_transform(
            source_value,
            mapping.get("transform_type", "none"),
            mapping.get("transform_config"),
        )

        if transformed is not None:
            result["header_fields"][target_field] = transformed

    # Process line mappings if items provided
    if items:
        line_mappings = [m for m in mappings if m.get("source_entity") == "invoice_item"]

        for item in items:
            item_custom = item.get("custom_fields") or {}
            line_extra = {}

            for mapping in line_mappings:
                source_field = mapping.get("source_field", "")
                source_value = item_custom.get(source_field)

                if source_value is None:
                    continue

                target_field = mapping.get("target_field", "")
                transformed = _apply_transform(
                    source_value,
                    mapping.get("transform_type", "none"),
                    mapping.get("transform_config"),
                )

                if transformed is not None:
                    line_extra[target_field] = transformed

            result["line_fields"].append(line_extra)

    return result


def _apply_transform(
    value: Any,
    transform_type: str,
    config: Optional[Dict],
) -> Any:
    """
    Apply a transformation to a value.

    Supported transforms:
    - none: Return as-is
    - string: Convert to string
    - number: Convert to number
    - date_format: Format date string
    - uppercase: Convert to uppercase
    - lowercase: Convert to lowercase
    - prefix: Add prefix
    - suffix: Add suffix
    """
    if value is None:
        return None

    config = config or {}

    if transform_type == "none":
        return value

    if transform_type == "string":
        return str(value)

    if transform_type == "number":
        try:
            if isinstance(value, (int, float)):
                return value
            return float(value)
        except (ValueError, TypeError):
            return None

    if transform_type == "date_format":
        # Convert date string format
        source_format = config.get("source_format", "%d/%m/%Y")
        target_format = config.get("target_format", "%Y-%m-%d")
        try:
            if isinstance(value, str):
                dt = datetime.strptime(value, source_format)
                return dt.strftime(target_format)
            return str(value)
        except ValueError:
            return str(value)

    if transform_type == "uppercase":
        return str(value).upper()

    if transform_type == "lowercase":
        return str(value).lower()

    if transform_type == "prefix":
        prefix = config.get("prefix", "")
        return f"{prefix}{value}"

    if transform_type == "suffix":
        suffix = config.get("suffix", "")
        return f"{value}{suffix}"

    # Unknown transform, return as-is
    return value


def get_source_fields(
    processor_id: str,
    owner_id: str,
    source_entity: str = "invoice",
) -> List[str]:
    """
    Get available source fields (custom fields configured in the app).

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        source_entity: 'invoice' or 'invoice_item'.

    Returns:
        List of field names from custom_fields.
    """
    from app.services.db import get_custom_fields

    # Get configured custom fields for this processor
    custom_fields = get_custom_fields(
        owner_id=owner_id,
        processor_id=processor_id,
        active_only=True,
    )

    # Filter by entity type
    # Custom fields with target 'invoice_header' map to invoice.custom_fields
    # Custom fields with target 'invoice_items' map to invoice_items[].custom_fields
    field_names = []
    for field in custom_fields:
        target = field.get("target", "invoice_header")

        if source_entity == "invoice" and target == "invoice_header":
            field_names.append(field.get("key", ""))
        elif source_entity == "invoice_item" and target == "invoice_items":
            field_names.append(field.get("key", ""))

    return [f for f in field_names if f]


def validate_mapping(
    processor_id: str,
    owner_id: str,
    source_entity: str,
    source_field: str,
    target_entity: str,
    target_field: str,
) -> Dict[str, Any]:
    """
    Validate a field mapping before saving.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        source_entity: Source entity.
        source_field: Source field name.
        target_entity: Target BC entity.
        target_field: Target BC field name.

    Returns:
        Dict with 'valid' bool and optional 'error' message.
    """
    from .field_discovery import get_available_fields

    # Validate source entity
    if source_entity not in ("invoice", "invoice_item"):
        return {"valid": False, "error": "Invalid source entity"}

    # Validate target entity
    if target_entity not in ("purchaseInvoice", "purchaseInvoiceLine"):
        return {"valid": False, "error": "Invalid target entity"}

    # Entity matching
    if source_entity == "invoice" and target_entity != "purchaseInvoice":
        return {"valid": False, "error": "Invoice fields must map to purchaseInvoice"}

    if source_entity == "invoice_item" and target_entity != "purchaseInvoiceLine":
        return {"valid": False, "error": "Item fields must map to purchaseInvoiceLine"}

    # Check if target field exists in BC
    available = get_available_fields(processor_id, owner_id, entity_type=target_entity)
    field_names = {f.get("field_name") for f in available}

    if target_field not in field_names:
        return {
            "valid": False,
            "error": f"Field '{target_field}' not found in BC. "
                     "Try refreshing available fields.",
        }

    # Check for duplicate mapping
    existing = get_field_mappings(
        processor_id, owner_id,
        source_entity=source_entity,
        enabled_only=False,
    )
    for m in existing:
        if m.get("source_field") == source_field:
            return {
                "valid": False,
                "error": f"Field '{source_field}' is already mapped",
            }

    return {"valid": True}
