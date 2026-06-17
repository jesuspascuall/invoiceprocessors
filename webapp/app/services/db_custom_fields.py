"""
Custom Extracted Fields Service Module

This module provides functions for managing custom extracted fields per processor,
including:
- Querying custom fields for a processor
- Building dynamic invoice schemas for Gemini extraction
- CRUD operations for custom fields
- Managing default extra fields
"""

from __future__ import annotations

import copy
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from .db_shared import (
    _apply_context,
    _client,
    _current_owner,
    _current_processor,
    _table_has_column,
)

logger = logging.getLogger(__name__)

# ============================================================================
# BASE MANDATORY SCHEMA
# ============================================================================

# Mandatory fields that are ALWAYS extracted (cannot be disabled)
# String fields have maxLength to limit extraction to ~100 tokens
BASE_MANDATORY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        # Invoice mandatory fields (3)
        "invoice_number": {"type": "string", "maxLength": 100, "description": "Invoice identifier"},
        "issue_date": {"type": "string", "maxLength": 20, "description": "Date invoice was issued in DD/MM/YYYY format"},
        "language": {"type": "string", "maxLength": 10, "description": "Document language as two-letter ISO 639-1 code (es, en, fr, etc.)"},

        # Seller mandatory fields (nested in 'seller' object) (2)
        "seller": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "maxLength": 400, "description": "Seller company legal name"},
                "tax_id": {"type": "string", "maxLength": 50, "description": "Seller tax identification number (CIF/NIF/VAT)"},
            },
            "required": ["name", "tax_id"],
        },

        # Buyer mandatory fields (nested in 'buyer' object) (2)
        "buyer": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "maxLength": 400, "description": "Buyer company legal name"},
                "tax_id": {"type": "string", "maxLength": 50, "description": "Buyer tax identification number (CIF/NIF/VAT)"},
            },
            "required": ["name", "tax_id"],
        },

        # Items mandatory fields (7)
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "maxLength": 400, "description": "Item description"},
                    "quantity": {"type": "number", "description": "Number of units"},
                    "net_price": {"type": "number", "description": "Unit price before tax"},
                    "discount_rate": {"type": "number", "description": "Percentage discount applied"},
                    "net_total": {"type": "number", "description": "Line subtotal (quantity * net_price - discount)"},
                    "vat_rate": {"type": "number", "description": "Tax percentage"},
                    "gross_total": {"type": "number", "description": "Line total including tax"},
                },
                "required": ["description", "quantity", "net_price", "discount_rate", "net_total", "vat_rate", "gross_total"],
            },
        },

        # Totals mandatory fields (4)
        "totals": {
            "type": "object",
            "properties": {
                "net_worth": {"type": "number", "description": "Subtotal before tax"},
                "vat": {"type": "number", "description": "Total VAT/tax amount"},
                "gross_worth": {"type": "number", "description": "Final total including tax"},
                "currency": {"type": "string", "maxLength": 10, "description": "Currency code (EUR, USD, GBP, etc.)"},
            },
            "required": ["net_worth", "vat", "gross_worth", "currency"],
        },
    },
    "required": ["invoice_number", "issue_date", "seller", "buyer", "items", "totals", "language"],
}

# Field type mapping from database to JSON Schema
FIELD_TYPE_MAP: Dict[str, str] = {
    "string": "string",
    "number": "number",
    "boolean": "boolean",
    "date": "string",  # Dates are strings in JSON Schema with format
}

# Valid field groups for custom fields (identity group does NOT allow custom fields)
VALID_FIELD_GROUPS: Set[str] = {"invoice", "contact", "totals", "items"}

# All field groups (including identity for mandatory fields display)
ALL_FIELD_GROUPS: Set[str] = {"invoice", "identity", "contact", "totals", "items"}

# Maximum number of custom fields allowed per processor (security limit)
MAX_CUSTOM_FIELDS_PER_PROCESSOR: int = 50

# Maximum length for extracted string fields (~100 tokens ≈ 400 characters)
MAX_FIELD_LENGTH_CHARS: int = 400


# ============================================================================
# QUERY FUNCTIONS
# ============================================================================

def count_custom_fields(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    exclude_defaults: bool = True,
) -> int:
    """
    Count the number of custom fields for a processor.

    Args:
        owner_id: Owner UUID (uses context if not provided)
        processor_id: Processor UUID (uses context if not provided)
        exclude_defaults: If True, only count user-created fields (not default fields)

    Returns:
        Number of custom fields
    """
    sb = _client()
    oid = _current_owner(owner_id, required=False)
    pid = _current_processor(processor_id, required=False)

    if not pid:
        return 0

    try:
        query = sb.table("custom_extracted_fields").select("id", count="exact")
        query = query.eq("processor_id", pid)

        if oid:
            query = query.eq("owner_id", oid)

        if exclude_defaults:
            query = query.eq("is_default_field", False)

        result = query.execute()
        return result.count or 0

    except Exception as e:
        logger.error(f"Failed to count custom fields for processor {pid}: {e}")
        return 0


def get_custom_fields(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    active_only: bool = True,
    include_defaults: bool = True,
) -> List[Dict[str, Any]]:
    """
    Retrieve custom extracted fields for a processor.

    Args:
        owner_id: Owner UUID (uses context if not provided)
        processor_id: Processor UUID (uses context if not provided)
        active_only: If True, only return active fields
        include_defaults: If True, include default extra fields

    Returns:
        List of custom field dictionaries
    """
    sb = _client()
    oid = _current_owner(owner_id, required=False)
    pid = _current_processor(processor_id, required=False)

    if not pid:
        return []

    try:
        query = sb.table("custom_extracted_fields").select("*")
        query = query.eq("processor_id", pid)

        if oid:
            query = query.eq("owner_id", oid)

        if active_only:
            query = query.eq("is_active", True)

        if not include_defaults:
            query = query.eq("is_default_field", False)

        query = query.order("field_group").order("display_order")

        result = query.execute()
        return result.data or []

    except Exception as e:
        logger.error(f"Failed to fetch custom fields for processor {pid}: {e}")
        return []


def get_custom_fields_by_group(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    active_only: bool = True,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Retrieve custom extracted fields grouped by field_group.

    Returns:
        Dictionary mapping field_group to list of fields
    """
    fields = get_custom_fields(
        owner_id=owner_id,
        processor_id=processor_id,
        active_only=active_only,
    )

    grouped: Dict[str, List[Dict[str, Any]]] = {
        group: [] for group in ALL_FIELD_GROUPS
    }

    for field in fields:
        group = field.get("field_group")
        if group in grouped:
            grouped[group].append(field)

    return grouped


def get_available_default_fields(
    field_group: str,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Get default extra fields that are NOT yet enabled for this processor.
    These are pre-configured fields users can quickly enable.

    Args:
        field_group: The group to get default fields for

    Returns:
        List of inactive default field definitions
    """
    sb = _client()
    oid = _current_owner(owner_id, required=False)
    pid = _current_processor(processor_id, required=False)

    if not pid:
        return []

    try:
        query = sb.table("custom_extracted_fields").select("*")
        query = query.eq("processor_id", pid)
        query = query.eq("field_group", field_group)
        query = query.eq("is_default_field", True)
        query = query.eq("is_active", False)
        query = query.order("display_order")

        if oid:
            query = query.eq("owner_id", oid)

        result = query.execute()
        return result.data or []

    except Exception as e:
        logger.error(f"Failed to fetch available default fields: {e}")
        return []


# ============================================================================
# SCHEMA BUILDING
# ============================================================================

def get_base_invoice_schema() -> Dict[str, Any]:
    """Return a deep copy of the base mandatory schema."""
    return copy.deepcopy(BASE_MANDATORY_SCHEMA)


def build_invoice_schema(
    processor_id: Optional[str] = None,
    *,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Builds INVOICE_SCHEMA_BODY dynamically per processor.

    The schema is organized into 5 main groups:
    - Invoice: Top-level invoice fields (invoice_number, issue_date, language, etc.)
    - Seller: Seller/vendor information (mapped from field_group="contact")
    - Buyer: Buyer/customer information (mapped from field_group="identity")
    - Totals: Financial totals (net_worth, vat, gross_worth, currency, etc.)
    - Items: Line items array, each item with its own fields

    This function:
    1. Starts with mandatory fields organized in these 5 groups
    2. Gets all active fields from custom_extracted_fields table (both default and custom)
    3. Adds custom fields to their corresponding group based on field_group:
       - "invoice" → Invoice group (root level)
       - "contact" → Seller group (seller object)
       - "identity" → Buyer group (buyer object)
       - "totals" → Totals group (totals object)
       - "items" → Items group (items array - each item gets the field)

    IMPORTANT: For field_group="items", custom fields are extracted as an array
    (one value per line item) and stored in public.invoice_items.custom_fields JSONB column.

    Args:
        processor_id: Processor UUID (uses context if not provided)
        owner_id: Owner UUID (uses context if not provided)

    Returns:
        Complete JSON Schema for invoice extraction with structure:
        {
            "invoice_number": ...,      # Invoice group
            "issue_date": ...,          # Invoice group
            "language": ...,            # Invoice group
            "seller": { ... },          # Seller group (field_group="contact")
            "buyer": { ... },           # Buyer group (field_group="identity")
            "items": [ { ... } ],       # Items group (field_group="items")
            "totals": { ... },          # Totals group
        }
    """
    schema = get_base_invoice_schema()

    pid = _current_processor(processor_id, required=False)
    oid = _current_owner(owner_id, required=False)

    logger.info(f"build_invoice_schema called - processor_id={pid}, owner_id={oid}")

    if not pid:
        # No processor context - return base schema only
        logger.warning("build_invoice_schema: No processor_id, returning base schema only")
        return schema

    try:
        # Get all active fields from custom_extracted_fields (both default and custom)
        # Default fields have is_default_field=true, custom fields have is_default_field=false
        # Only fields with is_active=true will be included in the schema
        all_fields = get_custom_fields(
            owner_id=oid,
            processor_id=pid,
            active_only=True,
            include_defaults=True,  # Include both default and custom fields
        )
        logger.info(f"build_invoice_schema: Found {len(all_fields)} active fields for processor {pid}")

        if not all_fields:
            logger.info("build_invoice_schema: No active fields, returning base schema only")
            return schema

        # Group fields by their field_group for organized logging
        fields_by_group: Dict[str, List[str]] = {
            "invoice": [],
            "contact": [],  # Maps to Seller
            "identity": [],  # Maps to Buyer
            "totals": [],
            "items": [],
        }

        # Merge all custom fields into schema organized by group
        for field in all_fields:
            group = field.get("field_group")
            name = field.get("field_name")
            field_type = field.get("field_type", "string")
            description = field.get("field_description", "")

            if not group or not name:
                continue

            # Track field for logging
            if group in fields_by_group:
                fields_by_group[group].append(name)

            # Build field definition
            json_type = FIELD_TYPE_MAP.get(field_type, "string")
            field_def: Dict[str, Any] = {"type": json_type}

            # Add maxLength for string fields (~100 tokens ≈ 400 chars)
            if json_type == "string":
                field_def["maxLength"] = MAX_FIELD_LENGTH_CHARS

            if description:
                field_def["description"] = description

            # Add date format hint for date fields (with shorter maxLength)
            if field_type == "date":
                field_def["description"] = (description or "") + " (format: DD/MM/YYYY)"
                field_def["maxLength"] = 20  # Dates are short

            # ================================================================
            # GROUP: Invoice (top-level invoice fields)
            # ================================================================
            if group == "invoice":
                schema["properties"][name] = field_def

            # ================================================================
            # GROUP: Buyer (field_group="identity")
            # Identity group does NOT allow custom/default fields.
            # Only mandatory name and tax_id are extracted (defined in BASE_MANDATORY_SCHEMA)
            # Skip any identity fields that might exist in the database
            # ================================================================
            elif group == "identity":
                logger.warning(f"Skipping identity field '{name}' - identity group does not support custom fields")
                continue

            # ================================================================
            # GROUP: Seller (field_group="contact" → seller object)
            # The company issuing the invoice
            # ================================================================
            elif group == "contact":
                if "seller" not in schema["properties"]:
                    schema["properties"]["seller"] = {
                        "type": "object",
                        "properties": {},
                        "required": [],
                    }
                schema["properties"]["seller"]["properties"][name] = field_def

            # ================================================================
            # GROUP: Totals (financial totals)
            # ================================================================
            elif group == "totals":
                if "totals" not in schema["properties"]:
                    schema["properties"]["totals"] = {
                        "type": "object",
                        "properties": {},
                        "required": [],
                    }
                schema["properties"]["totals"]["properties"][name] = field_def

            # ================================================================
            # GROUP: Items (line items array)
            # Each custom field in items group is added to each item in the array
            # Extracted values are per-item and stored in invoice_items.custom_fields
            # ================================================================
            elif group == "items":
                if "items" not in schema["properties"]:
                    schema["properties"]["items"] = {
                        "type": "array",
                        "items": {"type": "object", "properties": {}, "required": []},
                    }
                # Add the custom field to each item's properties
                # This means Gemini will extract this field for EACH line item
                schema["properties"]["items"]["items"]["properties"][name] = field_def

        # Log the fields added per group for debugging
        logger.info(f"build_invoice_schema: Schema groups populated:")
        logger.info(f"  - Invoice (root): {fields_by_group['invoice']}")
        logger.info(f"  - Seller (contact): {fields_by_group['contact']}")
        logger.info(f"  - Buyer (identity): {fields_by_group['identity']}")
        logger.info(f"  - Totals: {fields_by_group['totals']}")
        logger.info(f"  - Items (per-item): {fields_by_group['items']}")

        return schema

    except Exception as e:
        logger.error(f"Failed to build custom schema for processor {pid}: {e}")
        # Fallback to base schema on error
        return schema




# ============================================================================
# CRUD OPERATIONS
# ============================================================================

def _add_custom_field_to_export_distribution(
    field_group: str,
    field_name: str,
    owner_id: str,
    processor_id: str,
) -> Dict[str, Any]:
    """
    Add a newly created custom field to the export_distribution table's custom_fields JSONB.

    The field is added with the next available position (max position + 1).

    Args:
        field_group: The field group (invoice, contact, totals, items)
        field_name: The normalized field name
        owner_id: Owner UUID
        processor_id: Processor UUID

    Returns:
        Dict with 'success' (bool) and optionally 'error' (str) if failed
    """
    sb = _client()

    # Determine target table based on field_group
    if field_group == "items":
        table_name = "export_distribution_items"
        # For items, prefix with "item_" for export column name
        export_field_name = f"item_{field_name}" if not field_name.startswith("item_") else field_name
    else:
        table_name = "export_distribution_invoices"
        # For invoice-level fields, use appropriate prefix
        if field_group == "contact":
            export_field_name = f"contact_{field_name}" if not field_name.startswith("contact_") else field_name
        elif field_group == "identity":
            export_field_name = f"identity_{field_name}" if not field_name.startswith("identity_") else field_name
        else:
            # invoice, totals - no prefix needed
            export_field_name = field_name

    try:
        # First, get or create the distribution row for this processor
        existing = sb.table(table_name) \
            .select("id, custom_fields") \
            .eq("owner_id", owner_id) \
            .eq("processor_id", processor_id) \
            .limit(1) \
            .execute()

        current_custom_fields = {}
        row_exists = bool(existing.data)

        if row_exists:
            current_custom_fields = existing.data[0].get("custom_fields") or {}

        # Calculate next position: max of all positions in the table row + 1
        # We need to check both fixed columns and custom_fields
        max_position = 0

        if row_exists:
            row_data = existing.data[0]
            # Check all integer columns for max position
            for key, value in row_data.items():
                if key in ("id", "owner_id", "processor_id", "updated_at", "custom_fields"):
                    continue
                if isinstance(value, int) and value > max_position:
                    max_position = value
            # Check custom_fields for max position
            for pos in current_custom_fields.values():
                if isinstance(pos, int) and pos > max_position:
                    max_position = pos

        next_position = max_position + 1

        # Add the new field to custom_fields
        current_custom_fields[export_field_name] = next_position

        # Upsert the row
        payload = {
            "owner_id": owner_id,
            "processor_id": processor_id,
            "custom_fields": current_custom_fields,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        sb.table(table_name).upsert(
            payload,
            on_conflict="owner_id,processor_id",
            returning="minimal",
        ).execute()

        logger.info(f"Added custom field '{export_field_name}' to {table_name}.custom_fields at position {next_position}")
        return {"success": True}

    except Exception as e:
        error_msg = f"Failed to add custom field to export distribution: {e}"
        logger.warning(error_msg)
        return {"success": False, "error": error_msg}


def create_custom_field(
    field_group: str,
    field_name: str,
    field_type: str = "string",
    field_description: str = "",
    field_display_name: Optional[str] = None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Create a new custom extraction field.

    Args:
        field_group: One of: invoice, identity, contact, totals, items
        field_name: Snake_case field identifier
        field_type: One of: string, number, boolean, date
        field_description: Guidance for Gemini extraction
        field_display_name: Human-readable name (auto-generated if not provided)

    Returns:
        Created field record or None on error
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    # Validate group
    if field_group not in VALID_FIELD_GROUPS:
        raise ValueError(f"Invalid field_group: {field_group}. Must be one of {VALID_FIELD_GROUPS}")

    # Check custom field limit per processor
    current_count = count_custom_fields(owner_id=oid, processor_id=pid, exclude_defaults=True)
    if current_count >= MAX_CUSTOM_FIELDS_PER_PROCESSOR:
        raise ValueError(
            f"Maximum number of custom fields ({MAX_CUSTOM_FIELDS_PER_PROCESSOR}) reached for this processor. "
            f"Delete unused fields before creating new ones."
        )

    # Validate and normalize field_name
    field_name = _normalize_field_name(field_name)
    if not field_name:
        raise ValueError("field_name is required and must contain alphanumeric characters")

    # Validate field_type
    if field_type not in FIELD_TYPE_MAP:
        raise ValueError(f"Invalid field_type: {field_type}. Must be one of {list(FIELD_TYPE_MAP.keys())}")

    # Generate display name if not provided
    if not field_display_name:
        field_display_name = field_name.replace("_", " ").title()

    # Get next display_order
    try:
        existing = sb.table("custom_extracted_fields") \
            .select("display_order") \
            .eq("processor_id", pid) \
            .eq("field_group", field_group) \
            .order("display_order", desc=True) \
            .limit(1) \
            .execute()

        max_order = 0
        if existing.data:
            max_order = existing.data[0].get("display_order", 0) or 0
        next_order = max_order + 10

    except Exception:
        next_order = 100  # Default for custom fields

    # Insert
    payload = {
        "owner_id": oid,
        "processor_id": pid,
        "field_group": field_group,
        "field_name": field_name,
        "field_display_name": field_display_name,
        "field_description": field_description,
        "field_type": field_type,
        "is_default_field": False,
        "is_active": True,
        "display_order": next_order,
    }

    try:
        result = sb.table("custom_extracted_fields").insert(payload).execute()
        created_field = result.data[0] if result.data else None

        # Add the custom field to export_distribution table's custom_fields JSONB
        warnings: List[str] = []
        if created_field:
            export_result = _add_custom_field_to_export_distribution(
                field_group=field_group,
                field_name=field_name,
                owner_id=oid,
                processor_id=pid,
            )
            if not export_result.get("success"):
                warnings.append(export_result.get("error", "Failed to add field to export distribution"))

        # Include warnings in the response if any occurred
        if created_field and warnings:
            created_field["_warnings"] = warnings

        return created_field

    except Exception as e:
        logger.error(f"Failed to create custom field: {e}")
        raise RuntimeError(f"Failed to create custom field: {e}")


def update_custom_field(
    field_id: int,
    *,
    field_type: Optional[str] = None,
    field_description: Optional[str] = None,
    field_display_name: Optional[str] = None,
    is_active: Optional[bool] = None,
    display_order: Optional[int] = None,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Update an existing custom field.

    Note: field_name and field_group cannot be changed (would break existing data).
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    updates: Dict[str, Any] = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    if field_type is not None:
        if field_type not in FIELD_TYPE_MAP:
            raise ValueError(f"Invalid field_type: {field_type}")
        updates["field_type"] = field_type

    if field_description is not None:
        updates["field_description"] = field_description

    if field_display_name is not None:
        updates["field_display_name"] = field_display_name

    if is_active is not None:
        updates["is_active"] = bool(is_active)

    if display_order is not None:
        updates["display_order"] = int(display_order)

    if len(updates) <= 1:  # Only updated_at
        return None

    try:
        result = sb.table("custom_extracted_fields") \
            .update(updates) \
            .eq("id", field_id) \
            .eq("owner_id", oid) \
            .eq("processor_id", pid) \
            .execute()

        return result.data[0] if result.data else None

    except Exception as e:
        logger.error(f"Failed to update custom field {field_id}: {e}")
        raise RuntimeError(f"Failed to update custom field: {e}")


def delete_custom_field(
    field_id: int,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """
    Delete a custom field.

    - Custom fields (is_default_field=False): Permanently deleted (hard delete)
    - Default fields (is_default_field=True): Soft delete (set is_active=False)

    Note: Existing data in invoices.custom_fields, invoice_items.custom_fields,
    and contacts.custom_fields JSONB columns is preserved. If a field with the
    same name is created later, it will automatically reconnect to existing data.

    Args:
        field_id: ID of field to delete

    Returns:
        True if successful, False otherwise
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    try:
        # First, check if this is a default field or custom field
        field_query = sb.table("custom_extracted_fields") \
            .select("is_default_field") \
            .eq("id", field_id) \
            .eq("owner_id", oid) \
            .eq("processor_id", pid) \
            .execute()

        if not field_query.data:
            return False

        is_default = field_query.data[0].get("is_default_field", False)

        if is_default:
            # Default fields: soft delete (can be re-enabled later)
            result = sb.table("custom_extracted_fields") \
                .update({"is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}) \
                .eq("id", field_id) \
                .eq("owner_id", oid) \
                .eq("processor_id", pid) \
                .execute()
        else:
            # Custom fields: hard delete (permanently remove definition)
            result = sb.table("custom_extracted_fields") \
                .delete() \
                .eq("id", field_id) \
                .eq("owner_id", oid) \
                .eq("processor_id", pid) \
                .eq("is_default_field", False) \
                .execute()

        return bool(result.data)

    except Exception as e:
        logger.error(f"Failed to delete custom field {field_id}: {e}")
        return False


def enable_default_fields(
    field_ids: List[int],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> int:
    """
    Activate selected default fields for this processor.

    Args:
        field_ids: List of field IDs to enable

    Returns:
        Number of fields enabled
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    if not field_ids:
        return 0

    try:
        result = sb.table("custom_extracted_fields") \
            .update({"is_active": True, "updated_at": datetime.now(timezone.utc).isoformat()}) \
            .in_("id", field_ids) \
            .eq("processor_id", pid) \
            .eq("owner_id", oid) \
            .eq("is_default_field", True) \
            .execute()

        return len(result.data) if result.data else 0

    except Exception as e:
        logger.error(f"Failed to enable default fields: {e}")
        return 0


def disable_default_field(
    field_id: int,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """
    Disable a default field (set is_active=False).
    Default fields can be re-enabled later.
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    try:
        result = sb.table("custom_extracted_fields") \
            .update({"is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}) \
            .eq("id", field_id) \
            .eq("processor_id", pid) \
            .eq("owner_id", oid) \
            .eq("is_default_field", True) \
            .execute()

        return bool(result.data)

    except Exception as e:
        logger.error(f"Failed to disable default field {field_id}: {e}")
        return False


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def _normalize_field_name(name: str) -> str:
    """
    Normalize field name to snake_case.

    Examples:
        "Purchase Order Number" -> "purchase_order_number"
        "project-code" -> "project_code"
        "DeliveryDate" -> "delivery_date"
    """
    if not name:
        return ""

    import re

    # Replace hyphens and spaces with underscores
    result = name.replace("-", "_").replace(" ", "_")

    # Insert underscore before uppercase letters (camelCase -> snake_case)
    result = re.sub(r'(?<!^)(?=[A-Z])', '_', result)

    # Convert to lowercase
    result = result.lower()

    # Remove consecutive underscores
    result = re.sub(r'_+', '_', result)

    # Remove leading/trailing underscores
    result = result.strip("_")

    # Remove any non-alphanumeric characters except underscore
    result = re.sub(r'[^a-z0-9_]', '', result)

    return result


def get_custom_field_by_id(
    field_id: int,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Get a single custom field by ID."""
    sb = _client()
    oid = _current_owner(owner_id, required=False)
    pid = _current_processor(processor_id, required=False)

    try:
        query = sb.table("custom_extracted_fields").select("*").eq("id", field_id)

        if oid:
            query = query.eq("owner_id", oid)
        if pid:
            query = query.eq("processor_id", pid)

        result = query.limit(1).execute()
        return result.data[0] if result.data else None

    except Exception as e:
        logger.error(f"Failed to fetch custom field {field_id}: {e}")
        return None


def seed_default_fields_for_processor(
    processor_id: str,
    owner_id: str,
) -> int:
    """
    Seed default extra fields for a newly created processor.
    This is the Python equivalent of the SQL function.

    Returns:
        Number of fields created
    """
    sb = _client()

    # Define all default fields
    # Note: Identity group (buyer) does NOT have default fields - only mandatory name/tax_id
    default_fields = [
        # Invoice group
        ("invoice", "due_date", "Due Date", "Payment due date in DD/MM/YYYY format. When the invoice must be paid.", "string", 10),
        ("invoice", "payment_method", "Payment Method", "Payment method used (transfer, card, cash, check, etc.)", "string", 20),
        # Contact group (seller) - full address fields
        ("contact", "address", "Address", "Street address of the seller company (street name and number) e.g. (Gran Vía, 15)", "string", 10),
        ("contact", "postal_code", "Postal Code", "Postal or ZIP code of the seller", "string", 20),
        ("contact", "city", "City", "City name of the seller company", "string", 30),
        ("contact", "province", "Province", "Province or state of the seller", "string", 40),
        ("contact", "country", "Country", "Country name of the seller", "string", 50),
        ("contact", "contact_number", "Contact Number", "Phone number of the seller company (with country code) e.g. (+34 768925565)", "string", 60),
        ("contact", "email", "Email", "Email address of the seller company", "string", 70),
    ]

    created_count = 0

    for field_group, field_name, display_name, description, field_type, order in default_fields:
        try:
            payload = {
                "owner_id": owner_id,
                "processor_id": processor_id,
                "field_group": field_group,
                "field_name": field_name,
                "field_display_name": display_name,
                "field_description": description,
                "field_type": field_type,
                "is_default_field": True,
                "is_active": False,  # Inactive by default
                "display_order": order,
            }

            # Use upsert to avoid duplicates
            sb.table("custom_extracted_fields").upsert(
                payload,
                on_conflict="owner_id,processor_id,field_group,field_name",
                returning="minimal",
            ).execute()

            created_count += 1

        except Exception as e:
            logger.warning(f"Failed to seed default field {field_name}: {e}")
            continue

    return created_count


# ============================================================================
# VISIBLE FIELDS FOR UI (DRAWER)
# ============================================================================

# Mandatory fields that are always visible in the drawer (mapped to invoice table columns)
MANDATORY_DRAWER_FIELDS = {
    "invoice": ["invoice_number", "issue_date", "language", "doc_name"],
    "contact": ["contact_name", "contact_tax_id"],  # seller name/tax_id shown as contact_*
    "identity": ["buyer_name", "buyer_tax_id"],  # buyer fields
    "totals": ["net_worth", "total_vat", "gross_worth", "currency"],
    "items": ["description", "quantity", "net_price", "discount_rate", "net_total", "vat_rate", "gross_total"],
}

# Map custom field names to drawer field names (for consistency with existing UI)
# Note: Identity (buyer) group does NOT have custom/default fields - only mandatory name/tax_id
CUSTOM_FIELD_TO_DRAWER_MAP = {
    # Contact (seller) fields
    ("contact", "address"): "contact_address",
    ("contact", "postal_code"): "contact_postal_code",
    ("contact", "city"): "contact_city",
    ("contact", "province"): "contact_province",
    ("contact", "country"): "contact_country",
    ("contact", "contact_number"): "contact_number",
    ("contact", "email"): "contact_email",
    # Invoice fields
    ("invoice", "due_date"): "due_date",
    ("invoice", "payment_method"): "payment_method",
    # Totals fields
    ("totals", "discount"): "discount",
}

# Reverse map: drawer field name -> (group, custom field name)
DRAWER_TO_CUSTOM_FIELD_MAP = {v: k for k, v in CUSTOM_FIELD_TO_DRAWER_MAP.items()}

# Mandatory field names in custom_extracted_fields format (these cannot be toggled off)
MANDATORY_FIELD_NAMES = {
    ("invoice", "invoice_number"),
    ("invoice", "issue_date"),
    ("invoice", "language"),
    ("invoice", "doc_name"),
    ("contact", "name"),  # contact_name in drawer
    ("contact", "tax_id"),  # contact_tax_id in drawer
    ("identity", "name"),  # buyer_name in drawer
    ("identity", "tax_id"),  # buyer_tax_id in drawer
    ("totals", "net_worth"),
    ("totals", "total_vat"),
    ("totals", "gross_worth"),
    ("totals", "currency"),
    ("items", "description"),
    ("items", "quantity"),
    ("items", "net_price"),
    ("items", "discount_rate"),
    ("items", "net_total"),
    ("items", "vat_rate"),
    ("items", "gross_total"),
}


# ============================================================================
# DEFAULT FIELDS CONSTANTS
# ============================================================================

# Mapping from drawer column name to schema field info: (group, field_name, description, field_type)
# Used by toggle_field_active() to identify default fields and get their metadata
COLUMN_TO_SCHEMA_FIELD: Dict[str, tuple[str, str, str, str]] = {
    # Invoice fields
    "due_date": ("invoice", "due_date", "Payment due date in DD/MM/YYYY format", "string"),
    "payment_method": ("invoice", "payment_method", "Payment method (transfer, card, cash, check, etc.)", "string"),
    # Seller fields -> go into "seller" object in schema
    "seller_address": ("contact", "address", "Street address of the seller company", "string"),
    "seller_postal_code": ("contact", "postal_code", "Postal or ZIP code of the seller", "string"),
    "seller_city": ("contact", "city", "City name of the seller company", "string"),
    "seller_province": ("contact", "province", "Province or state of the seller", "string"),
    "seller_country": ("contact", "country", "Country name of the seller", "string"),
    "seller_contact_number": ("contact", "contact_number", "Phone number of the seller company", "string"),
    "seller_email": ("contact", "email", "Email address of the seller company", "string"),
    # Totals fields
    "discount": ("totals", "discount", "Total discount amount applied to the invoice", "number"),
}

# Mapping from "column name" (internal ID for default fields) to drawer field name
# Note: Identity (buyer) fields removed - only mandatory name/tax_id are supported
COLUMN_TO_DRAWER_FIELD: Dict[str, str] = {
    "due_date": "due_date",
    "payment_method": "payment_method",
    "seller_address": "contact_address",
    "seller_postal_code": "contact_postal_code",
    "seller_city": "contact_city",
    "seller_province": "contact_province",
    "seller_country": "contact_country",
    "seller_contact_number": "contact_number",
    "seller_email": "contact_email",
    "discount": "discount",
}

# Reverse mapping: drawer field name -> column name
DRAWER_FIELD_TO_COLUMN: Dict[str, str] = {v: k for k, v in COLUMN_TO_DRAWER_FIELD.items()}


def toggle_field_active(
    group: str,
    field_name: str,
    enabled: bool,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """
    Toggle a field's active status. Handles both default and custom fields.

    This is the unified toggle function that determines whether the field
    is a default field (in default_extracted_fields table) or a custom field
    (in custom_extracted_fields table) and updates accordingly.

    Args:
        group: The field group (invoice, contact, identity, totals, items)
        field_name: The field name (drawer field name format)
        enabled: Whether the field should be active
        owner_id: Optional owner ID override
        processor_id: Optional processor ID override

    Returns:
        The new is_active status

    Raises:
        ValueError: If the field is mandatory and cannot be toggled
        RuntimeError: If the field doesn't exist or update fails
    """
    # Check if this is a default field (identified by being in DRAWER_FIELD_TO_COLUMN)
    # We now handle default fields in the SAME table (custom_extracted_fields)
    # but we need to ensure we set is_default_field=True and use correct metadata
    if field_name in DRAWER_FIELD_TO_COLUMN:
        col_name = DRAWER_FIELD_TO_COLUMN[field_name]
        logger.info(f"toggle_field_active: {field_name} is a default field (col={col_name})")
        
        if col_name not in COLUMN_TO_SCHEMA_FIELD:
             raise ValueError(f"Configuration error: {col_name} not in COLUMN_TO_SCHEMA_FIELD")
             
        group_s, name_s, desc_s, type_s = COLUMN_TO_SCHEMA_FIELD[col_name]
        
        # Upsert into custom_extracted_fields
        return _upsert_custom_field_state(
            group=group_s,
            field_name=name_s,
            is_active=enabled,
            is_default=True,
            description=desc_s,
            field_type=type_s,
            owner_id=owner_id,
            processor_id=processor_id
        )

    # Otherwise, it's a custom field
    logger.info(f"toggle_field_active: {field_name} is a custom field, using custom_extracted_fields")
    return toggle_custom_field_active(
        group,
        field_name,
        enabled,
        owner_id=owner_id,
        processor_id=processor_id,
    )


def _upsert_custom_field_state(
    group: str,
    field_name: str,
    is_active: bool,
    is_default: bool,
    description: str,
    field_type: str,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """Helper to upsert a field state into custom_extracted_fields."""
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)
    
    # Check if exists
    existing = sb.table("custom_extracted_fields") \
        .select("id") \
        .eq("owner_id", oid) \
        .eq("processor_id", pid) \
        .eq("field_group", group) \
        .eq("field_name", field_name) \
        .execute()
        
    if existing.data:
        # Update
        identity = existing.data[0]["id"]
        sb.table("custom_extracted_fields").update({
            "is_active": is_active,
            "is_default_field": is_default,
            # We enforce is_default_field just in case
            "updated_at": datetime.now(timezone.utc).isoformat()
        }).eq("id", identity).execute()
    else:
        # Insert
        sb.table("custom_extracted_fields").insert({
            "owner_id": oid,
            "processor_id": pid,
            "field_group": group,
            "field_name": field_name,
            "field_type": field_type,
            "field_description": description,
            "is_active": is_active,
            "is_default_field": is_default,
            "display_order": 0 # Default order
        }).execute()
        
    return is_active


def toggle_custom_field_active(
    group: str,
    field_name: str,
    enabled: bool,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> bool:
    """
    Toggle a custom field's is_active status (custom_extracted_fields table only).

    For the unified toggle function that handles both default and custom fields,
    use toggle_field_active() instead.

    Args:
        group: The field group (invoice, contact, identity, totals, items)
        field_name: The field name (can be drawer name or custom field name)
        enabled: Whether the field should be active
        owner_id: Optional owner ID override
        processor_id: Optional processor ID override

    Returns:
        The new is_active status

    Raises:
        ValueError: If the field is mandatory and cannot be toggled
        RuntimeError: If the field doesn't exist or update fails
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    # Normalize field name from drawer format to custom field format
    # e.g., "contact_address" -> ("contact", "address")
    normalized_group = group
    normalized_name = field_name

    # Check if this is a drawer field name that needs mapping
    if field_name in DRAWER_TO_CUSTOM_FIELD_MAP:
        normalized_group, normalized_name = DRAWER_TO_CUSTOM_FIELD_MAP[field_name]
    else:
        # Handle prefixed drawer names like contact_address, buyer_city
        if field_name.startswith("contact_") and group == "contact":
            normalized_name = field_name.replace("contact_", "", 1)
        elif field_name.startswith("buyer_") and group in ("contact", "identity"):
            normalized_name = field_name.replace("buyer_", "", 1)
            normalized_group = "identity"

    # Check if this is a mandatory field
    if (normalized_group, normalized_name) in MANDATORY_FIELD_NAMES:
        raise ValueError(f"Cannot toggle mandatory field: {normalized_group}.{normalized_name}")

    logger.info(f"toggle_custom_field_active: group={normalized_group}, field={normalized_name}, enabled={enabled}")

    try:
        # Find the custom field by group and name
        result = sb.table("custom_extracted_fields") \
            .select("id, is_active") \
            .eq("owner_id", oid) \
            .eq("processor_id", pid) \
            .eq("field_group", normalized_group) \
            .eq("field_name", normalized_name) \
            .execute()

        if not result.data:
            raise RuntimeError(f"Field not found: {normalized_group}.{normalized_name}")

        field_id = result.data[0]["id"]
        current_active = result.data[0]["is_active"]

        # Update if status is different
        if current_active != enabled:
            update_result = sb.table("custom_extracted_fields") \
                .update({
                    "is_active": enabled,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }) \
                .eq("id", field_id) \
                .eq("owner_id", oid) \
                .eq("processor_id", pid) \
                .execute()

            if not update_result.data:
                raise RuntimeError(f"Failed to update field: {normalized_group}.{normalized_name}")

            logger.info(f"Toggled field {normalized_group}.{normalized_name} to is_active={enabled}")
            return enabled

        return current_active

    except RuntimeError:
        raise
    except Exception as e:
        logger.error(f"Failed to toggle custom field {normalized_group}.{normalized_name}: {e}")
        raise RuntimeError(f"Failed to toggle field: {e}")


def get_visible_fields_for_drawer(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, List[str]]:
    """
    Get the fields that should be visible in the invoice drawer.

    Returns a dictionary mapping UI groups to lists of field names.
    Includes:
    - Mandatory fields (always visible)
    - Active default fields (from unified table)
    - Active custom fields (from unified table)

    The field names are mapped to match the existing drawer field naming convention.
    """
    # Start with mandatory fields
    result: Dict[str, List[str]] = {
        group: list(fields) for group, fields in MANDATORY_DRAWER_FIELDS.items()
    }

    # Fetch ALL active fields from unified table
    active_fields = get_custom_fields(
        owner_id=owner_id,
        processor_id=processor_id,
        active_only=True,
        include_defaults=True,
    )

    for field in active_fields:
        group = field.get("field_group")
        name = field.get("field_name")

        if not group or not name:
            continue

        # Map to drawer field name
        drawer_name = CUSTOM_FIELD_TO_DRAWER_MAP.get((group, name))
        if not drawer_name:
            # For custom fields without mapping, use prefixed name
            if group == "invoice":
                drawer_name = name
            elif group == "contact":
                drawer_name = f"contact_{name}" if not name.startswith("contact_") else name
            elif group == "identity":
                drawer_name = f"buyer_{name}" if not name.startswith("buyer_") else name
            elif group == "totals":
                drawer_name = name
            elif group == "items":
                drawer_name = name
            else:
                drawer_name = name

        # Keep identity and contact as separate groups
        ui_group = group

        # Avoid duplicates
        if ui_group not in result:
            result[ui_group] = []
        if drawer_name not in result[ui_group]:
            result[ui_group].append(drawer_name)

    return result


def get_available_and_selected_fields(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Get the field configuration for the drawer preferences API.

    Returns:
        {
            "available": { group: [all possible fields] },
            "selected": { group: [currently enabled fields] },
            "states": { group: { field: bool } }
        }
    """
    pid = _current_processor(processor_id, required=False)
    oid = _current_owner(owner_id, required=False)

    # 1. Fetch ALL fields from DB (both default and custom)
    all_db_fields = get_custom_fields(
        owner_id=oid,
        processor_id=pid,
        active_only=False,
        include_defaults=True, 
    )
    
    # Index DB fields by (group, name) for easy lookup
    db_map = {}
    for f in all_db_fields:
        g = f.get("field_group")
        n = f.get("field_name")
        if g and n:
            db_map[(g, n)] = f.get("is_active", False)

    # 2. Build result structures
    
    # A. Start with Mandatory fields
    available: Dict[str, List[str]] = {
        group: list(fields) for group, fields in MANDATORY_DRAWER_FIELDS.items()
    }
    selected: Dict[str, List[str]] = {
        group: list(fields) for group, fields in MANDATORY_DRAWER_FIELDS.items()
    }
    states: Dict[str, Dict[str, bool]] = {
        group: {f: True for f in fields} for group, fields in MANDATORY_DRAWER_FIELDS.items()
    }
    
    # B. Add "Default" fields (Hardcoded list, so they appear even if not in DB yet)
    for col_name, (group_s, name_s, _, _) in COLUMN_TO_SCHEMA_FIELD.items():
        drawer_name = COLUMN_TO_DRAWER_FIELD.get(col_name)
        if not drawer_name:
            continue
            
        # Determine UI/Drawer grouping (some mapping logic needed or use schema group)
        # We can use the schema group 'group_s' 
        # But wait, invoice/contact etc mapping might be slightly different for drawer 
        # Let's reuse logic: 
        #   seller_X -> contact
        #   buyer_X -> identity
        #   discount -> totals
        #   others -> invoice
        
        ui_group = "invoice"
        if col_name.startswith("seller_"): ui_group = "contact"
        elif col_name.startswith("buyer_"): ui_group = "identity"
        elif col_name == "discount": ui_group = "totals"
        
        # State: Check DB map
        is_active = db_map.get((group_s, name_s), False) # Default to False if not in DB
        
        if ui_group not in available: available[ui_group] = []
        if ui_group not in selected: selected[ui_group] = []
        if ui_group not in states: states[ui_group] = {}
        
        if drawer_name not in available[ui_group]:
            available[ui_group].append(drawer_name)
            
        states[ui_group][drawer_name] = is_active
        if is_active and drawer_name not in selected[ui_group]:
            selected[ui_group].append(drawer_name)
            
    # C. Add "Custom" fields (from DB that are NOT default fields)
    for f in all_db_fields:
        if f.get("is_default_field"):
            continue # Already handled in B
            
        group = f.get("field_group")
        name = f.get("field_name")
        is_active = f.get("is_active", False)
        
        if not group or not name: continue
        
        # Map to drawer name logic
        drawer_name = CUSTOM_FIELD_TO_DRAWER_MAP.get((group, name))
        if not drawer_name:
             if group == "invoice": drawer_name = name
             elif group == "contact": drawer_name = f"contact_{name}" if not name.startswith("contact_") else name
             elif group == "identity": drawer_name = f"buyer_{name}" if not name.startswith("buyer_") else name
             elif group == "totals": drawer_name = name
             elif group == "items": drawer_name = name
             else: drawer_name = name
             
        ui_group = group # Use DB group as UI group for customs
        
        if ui_group not in available: available[ui_group] = []
        if ui_group not in selected: selected[ui_group] = []
        if ui_group not in states: states[ui_group] = {}
        
        if drawer_name not in available[ui_group]:
            available[ui_group].append(drawer_name)
            
        states[ui_group][drawer_name] = is_active
        if is_active and drawer_name not in selected[ui_group]:
            selected[ui_group].append(drawer_name)

    return {
        "available": available,
        "selected": selected,
        "states": states,
    }


def get_contact_fields_for_drawer(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Get the contact fields that should be shown in the contact editor drawer.

    Returns a list of field definitions including:
    - Mandatory fields (name, tax_id - always shown)
    - Active default fields from the 'contact' group
    - Active custom fields from the 'contact' group

    Each field definition includes:
    - key: The field key (used for form input name and contact object property)
    - label: Display label (from field_display_name or generated)
    - type: Input type (text, email, tel, number)
    - required: Whether the field is required
    - autocomplete: Autocomplete hint for browsers
    - is_mandatory: True if this is a mandatory field that cannot be disabled
    - is_default: True if this is a default field
    - is_custom: True if this is a custom field
    - description: Field description (for tooltips)

    The fields are ordered: mandatory first, then by display_order.
    """
    pid = _current_processor(processor_id, required=False)
    oid = _current_owner(owner_id, required=False)

    # Start with mandatory contact fields
    mandatory_fields = [
        {
            "key": "name",
            "label": "Name",
            "type": "text",
            "required": True,
            "autocomplete": "organization",
            "is_mandatory": True,
            "is_default": False,
            "is_custom": False,
            "description": "Contact/company name",
            "display_order": -20,
        },
        {
            "key": "tax_id",
            "label": "Tax ID",
            "type": "text",
            "required": True,
            "autocomplete": "off",
            "is_mandatory": True,
            "is_default": False,
            "is_custom": False,
            "description": "Tax identification number (CIF/NIF/VAT)",
            "display_order": -10,
        },
    ]

    result_fields = list(mandatory_fields)

    # Fetch active fields from the 'contact' group
    active_fields = get_custom_fields(
        owner_id=oid,
        processor_id=pid,
        active_only=True,
        include_defaults=True,
    )

    # Filter to only contact group fields
    contact_fields = [f for f in active_fields if f.get("field_group") == "contact"]

    # Input type mapping based on field name
    input_type_map = {
        "email": "email",
        "contact_number": "tel",
        "postal_code": "text",
    }

    # Autocomplete mapping
    autocomplete_map = {
        "email": "email",
        "contact_number": "tel",
        "address": "street-address",
        "city": "address-level2",
        "province": "address-level1",
        "postal_code": "postal-code",
        "country": "country-name",
    }

    for field in contact_fields:
        field_name = field.get("field_name")
        if not field_name:
            continue

        # Skip if this is actually a mandatory field
        if field_name in ("name", "tax_id"):
            continue

        display_name = field.get("field_display_name") or field_name.replace("_", " ").title()
        field_type = field.get("field_type", "string")
        is_default = field.get("is_default_field", False)

        # Determine input type
        input_type = input_type_map.get(field_name, "text")
        if field_type == "number":
            input_type = "number"

        # Determine autocomplete
        autocomplete = autocomplete_map.get(field_name, "off")

        result_fields.append({
            "key": field_name,
            "label": display_name,
            "type": input_type,
            "required": False,  # Only mandatory fields are required
            "autocomplete": autocomplete,
            "is_mandatory": False,
            "is_default": is_default,
            "is_custom": not is_default,
            "description": field.get("field_description") or "",
            "display_order": field.get("display_order", 0),
        })

    # Sort by display_order (mandatory fields have negative order so they come first)
    result_fields.sort(key=lambda f: f.get("display_order", 0))

    return result_fields
