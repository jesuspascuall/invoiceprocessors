from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from flask import current_app

from .db_contact import (
    CONTACT_ADDRESS_FULL_KEY,
    CONTACT_ADDRESS_SUFFIXES,
    _contact_columns,
)
from .db_shared import (
    _apply_context,
    _client,
    _current_owner,
    _current_processor,
    _table_columns,
    _table_has_column,
)

EXPORT_DISTRIBUTION_RESERVED_COLUMNS: Tuple[str, ...] = ("owner_id", "processor_id", "updated_at")
EXPORT_DISTRIBUTION_INVOICE_COLUMNS: Tuple[str, ...] = (
    "doc_name",
    "issue_date",
    "due_date",
    "invoice_number",
    "net_worth",
    "total_vat",
    "gross_worth",
    "currency",
    "payment_method",
    "language",
    "identity_name",
    "identity_tax_id",
    "contact_name",
    "contact_tax_id",
    "contact_number",
    "contact_email",
    "contact_full_address",
    "contact_address",
    "contact_city",
    "contact_postal_code",
    "contact_province",
    "contact_country",
)
EXPORT_DISTRIBUTION_ITEM_COLUMNS: Tuple[str, ...] = (
    "item_description",
    "item_unit_price",
    "item_quantity",
    "item_total_price",
    "item_tax_rate",
    "item_tax_amount",
    "item_discount_rate",
    "item_gross_total",
    "item_line_number",
)
EXPORT_DISTRIBUTION_COLUMNS: Tuple[str, ...] = EXPORT_DISTRIBUTION_INVOICE_COLUMNS + EXPORT_DISTRIBUTION_ITEM_COLUMNS
EXPORT_DISTRIBUTION_CONFLICT_KEY = ",".join(("owner_id", "processor_id"))



def get_export_distribution(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Retrieve the stored column distribution for exports, enforcing group order.

    Returns:
        Dict with keys:
        - order: List of field names in display order (includes both standard and custom fields)
        - updated_at: Timestamp of last update
        - custom_fields_invoices: Dict mapping custom invoice field names to positions
        - custom_fields_items: Dict mapping custom item field names to positions
    """
    sb = _client()
    oid = _current_owner(owner_id, required=False)
    pid = _current_processor(processor_id, required=False)
    if not oid or not pid:
        return {"order": [], "updated_at": None, "custom_fields_invoices": {}, "custom_fields_items": {}}

    def _fetch_order(table_name: str, valid_columns: Tuple[str, ...]) -> Tuple[List[str], Any, Dict[str, int]]:
        """Fetch order from table, returning (ordered_fields, updated_at, custom_fields_dict)."""
        query = sb.table(table_name).select("*").limit(1)
        query = _apply_context(query, owner_id=oid, processor_id=pid, table=table_name)
        try:
            resp = query.execute()
        except Exception:
            return [], None, {}

        rows = resp.data or []
        if not rows:
            return [], None, {}

        record = dict(rows[0])
        positions: List[Tuple[int, str]] = []

        # Process standard columns
        for column in valid_columns:
            raw = record.get(column)
            if raw in (None, ""):
                continue
            try:
                pos = int(raw)
            except (TypeError, ValueError):
                continue
            if pos <= 0:
                continue
            positions.append((pos, column))

        # Process custom_fields JSONB
        custom_fields = record.get("custom_fields") or {}
        if isinstance(custom_fields, dict):
            for field_name, pos in custom_fields.items():
                if not field_name or pos in (None, ""):
                    continue
                try:
                    pos_int = int(pos)
                except (TypeError, ValueError):
                    continue
                if pos_int <= 0:
                    continue
                positions.append((pos_int, field_name))

        positions.sort(key=lambda item: (item[0], item[1]))
        return [col for _, col in positions], record.get("updated_at"), custom_fields

    inv_order, inv_updated, custom_invoices = _fetch_order("export_distribution_invoices", EXPORT_DISTRIBUTION_INVOICE_COLUMNS)
    item_order, item_updated, custom_items = _fetch_order("export_distribution_items", EXPORT_DISTRIBUTION_ITEM_COLUMNS)

    # Combine orders: Invoices ALWAYS first, then Items
    full_order = inv_order + item_order

    # Use the most recent updated_at
    updated_at = inv_updated
    if item_updated:
        if not updated_at:
            updated_at = item_updated
        elif updated_at and item_updated > updated_at:
            updated_at = item_updated

    return {
        "order": full_order,
        "updated_at": updated_at,
        "custom_fields_invoices": custom_invoices if isinstance(custom_invoices, dict) else {},
        "custom_fields_items": custom_items if isinstance(custom_items, dict) else {},
    }


def set_export_distribution(
    order: List[str],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> List[str]:
    """Persist the column distribution used during exports, splitting by group.

    Handles both standard columns and custom fields:
    - Standard columns are stored as integer positions in dedicated columns
    - Custom fields are stored in the custom_fields JSONB column
    """
    sb = _client()
    oid = _current_owner(owner_id)
    pid = _current_processor(processor_id)

    inv_allowed = set(EXPORT_DISTRIBUTION_INVOICE_COLUMNS)
    item_allowed = set(EXPORT_DISTRIBUTION_ITEM_COLUMNS)

    inv_order: List[str] = []
    item_order: List[str] = []
    inv_custom_fields: Dict[str, int] = {}
    item_custom_fields: Dict[str, int] = {}

    seen: Set[str] = set()
    position = 1  # Global position counter for maintaining order across all fields

    # Split incoming order into groups
    for field in order or []:
        if field in (None, ""):
            continue
        normalized = str(field).strip()
        if not normalized or normalized in seen:
            continue

        if normalized in inv_allowed:
            # Standard invoice field
            inv_order.append((normalized, position))
            seen.add(normalized)
        elif normalized in item_allowed:
            # Standard item field
            item_order.append((normalized, position))
            seen.add(normalized)
        elif normalized.startswith("item_"):
            # Custom item field (prefixed with item_)
            item_custom_fields[normalized] = position
            seen.add(normalized)
        else:
            # Custom invoice-level field (invoice, contact, totals, identity)
            inv_custom_fields[normalized] = position
            seen.add(normalized)

        position += 1

    # Save to respective tables
    def _save_order(
        table_name: str,
        ordered_fields: List[Tuple[str, int]],
        all_columns: Tuple[str, ...],
        custom_fields: Dict[str, int],
    ):
        payload: Dict[str, Any] = {
            "owner_id": oid,
            "processor_id": pid,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        # Reset all standard columns to None
        for column in all_columns:
            payload[column] = None
        # Set positions for standard fields
        for field_name, pos in ordered_fields:
            payload[field_name] = pos
        # Set custom_fields JSONB
        payload["custom_fields"] = custom_fields

        sb.table(table_name).upsert(
            payload,
            on_conflict=EXPORT_DISTRIBUTION_CONFLICT_KEY,
            returning="minimal",
        ).execute()

    try:
        _save_order(
            "export_distribution_invoices",
            inv_order,
            EXPORT_DISTRIBUTION_INVOICE_COLUMNS,
            inv_custom_fields,
        )
        _save_order(
            "export_distribution_items",
            item_order,
            EXPORT_DISTRIBUTION_ITEM_COLUMNS,
            item_custom_fields,
        )
    except Exception as err:
        try:
            current_app.logger.exception(
                "Failed to save export_distribution for owner=%s processor=%s",
                oid,
                pid,
            )
        except Exception:
            pass
        raise RuntimeError("export_distribution_save_failed") from err

    # Reconstruct the final order for return
    all_fields = [(f, p) for f, p in inv_order] + [(f, p) for f, p in item_order]
    all_fields += [(f, p) for f, p in inv_custom_fields.items()]
    all_fields += [(f, p) for f, p in item_custom_fields.items()]
    all_fields.sort(key=lambda x: x[1])
    return [f for f, _ in all_fields]


ITEM_FIELD_ALIASES: Dict[str, str] = {
    "discount": "discount_rate",
}


def _canonical_group_field_name(group_name: Optional[str], field_name: str) -> str:
    if not field_name:
        return field_name
    if (group_name or "") == "items":
        return ITEM_FIELD_ALIASES.get(field_name, field_name)
    return field_name


EXPORT_PREF_FLAG_COLUMNS: tuple[str, ...] = ("show_invoice_items_group", "repeat_invoice_data")
EXPORT_PREF_DEFAULTS: Dict[str, bool] = {
    "show_invoice_items_group": True,
    "repeat_invoice_data": True,
}






def get_available_fields_grouped(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    include_custom_fields: bool = True,
) -> Dict[str, list[str]]:
    """Return the editable field groups available for export.

    Combines:
    1. Base fields from database schema introspection
    2. Active custom fields from custom_extracted_fields table (if include_custom_fields=True)

    Args:
        owner_id: Owner UUID (uses context if not provided)
        processor_id: Processor UUID (uses context if not provided)
        include_custom_fields: Whether to include custom fields from db_custom_fields

    Returns:
        Dict mapping group names to lists of field names:
        - invoice: Invoice-level fields
        - contact: Contact/seller fields (includes identity_ prefix fields)
        - totals: Financial totals
        - items: Line item fields
    """
    from .db_invoice import _invoice_columns  # Local import to avoid circular dependency

    inv_cols = set(_invoice_columns())
    contact_cols = set(_contact_columns())
    item_cols = set(_table_columns(
        "invoice_items",
        [
            "invoice_id",
            "line_number",
            "description",
            "quantity",
            "net_price",
            "discount",
            "discount_rate",
            "net_total",
            "vat_rate",
            "gross_total",
            "tax_amount",
            "id",
            "owner_id",
            "processor_id",
        ],
    ))
    if "discount_rate" in item_cols and not _table_has_column("invoice_items", "discount_rate"):
        item_cols.discard("discount_rate")

    has_payment_method = "payment_method" in inv_cols
    invoice_fields = []
    for field in [
        "invoice_number",
        "issue_date",
        "due_date",
        "language",
        "doc_name",
        "doc_name",
        "payment_method",
    ]:
        if field == "payment_method":
            if has_payment_method and field not in invoice_fields:
                invoice_fields.append(field)
            continue
        if field in inv_cols and field not in invoice_fields:
            invoice_fields.append(field)
    mandatory_invoice = [
        field
        for field in ["invoice_number"]
        if field in invoice_fields
    ]
    if mandatory_invoice:
        remaining_invoice = [f for f in invoice_fields if f not in mandatory_invoice]
        invoice_fields = mandatory_invoice + remaining_invoice

    def _contact_has(column: str) -> bool:
        return (f"contact_{column}" in inv_cols) or (column in contact_cols)

    contact_fields: list[str] = []
    # Add Identity fields (Processor) as pseudo-contact fields (or their own thing, but user asked for them before contact_name)
    # We always include them as available for export if the system supports them.
    contact_fields.append("identity_name")
    contact_fields.append("identity_tax_id")

    if _contact_has("name"):
        contact_fields.append("contact_name")
    if _contact_has("tax_id"):
        contact_fields.append("contact_tax_id")

    address_components = [
        suffix
        for suffix in CONTACT_ADDRESS_SUFFIXES
        if _contact_has(suffix)
    ]
    if address_components:
        contact_fields.append(CONTACT_ADDRESS_FULL_KEY)
        for component in address_components:
            key = f"contact_{component}"
            if key not in contact_fields:
                contact_fields.append(key)

    if _contact_has("contact_number") or _contact_has("number"):
        contact_fields.append("contact_number")
    if _contact_has("email"):
        contact_fields.append("contact_email")

    totals_fields = [
        field
        for field in ["net_worth", "total_vat", "gross_worth", "currency"]
        if field in inv_cols
    ]

    excluded_item_keys = {
        "id",
        "invoice_number",
        "invoice_id",
        "line_number",
        "owner_id",
        "processor_id",
        "custom_fields",  # JSONB column for custom field values, not a regular export field
    }
    items_fields = [
        "discount_rate" if c == "discount" else c
        for c in item_cols
        if c not in excluded_item_keys
    ]
    preferred_order = [
        "description",
        "unit_price",
        "net_price",
        "quantity",
        "discount_rate",
        "net_total",
        "tax_rate",
        "vat_rate",
        "tax_amount",
        "gross_total",
    ]
    ordered_items: list[str] = [f for f in preferred_order if f in items_fields]
    items_fields = ordered_items + [f for f in items_fields if f not in ordered_items]

    normalized_items: list[str] = []
    seen_items: Set[str] = set()
    for item_field in items_fields:
        canonical = _canonical_group_field_name("items", item_field)
        if canonical in seen_items:
            continue
        seen_items.add(canonical)
        normalized_items.append(canonical)
    if "discount_rate" not in seen_items and "discount" in item_cols: # Check actual column presence before forcing
        normalized_items.append("discount_rate")
    items_fields = normalized_items

    result = {
        "invoice": invoice_fields,
        "contact": contact_fields,
        "totals": totals_fields,
        "items": items_fields,
    }

    # Append active custom fields from custom_extracted_fields table
    if include_custom_fields:
        result = _append_custom_fields_to_groups(
            result,
            owner_id=owner_id,
            processor_id=processor_id,
        )

    return result


def _append_custom_fields_to_groups(
    groups: Dict[str, list[str]],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, list[str]]:
    """Append active custom fields to the appropriate export groups.

    Custom fields are fetched from custom_extracted_fields table and added
    to their corresponding group with appropriate prefixes for export.
    """
    from .db_custom_fields import get_custom_fields  # Local import to avoid circular dependency

    try:
        custom_fields = get_custom_fields(
            owner_id=owner_id,
            processor_id=processor_id,
            active_only=True,
            include_defaults=False,  # Only user-created custom fields
        )
    except Exception:
        return groups

    if not custom_fields:
        return groups

    # Track existing fields to avoid duplicates
    invoice_seen = set(groups.get("invoice", []))
    contact_seen = set(groups.get("contact", []))
    totals_seen = set(groups.get("totals", []))
    items_seen = set(groups.get("items", []))

    for field in custom_fields:
        group = field.get("field_group")
        name = field.get("field_name")
        if not group or not name:
            continue

        # Determine export field name based on group
        if group == "invoice":
            export_name = name
            if export_name not in invoice_seen:
                groups["invoice"].append(export_name)
                invoice_seen.add(export_name)

        elif group == "contact":
            # Contact custom fields get contact_ prefix
            export_name = f"contact_{name}" if not name.startswith("contact_") else name
            if export_name not in contact_seen:
                groups["contact"].append(export_name)
                contact_seen.add(export_name)

        elif group == "identity":
            # Identity custom fields get identity_ prefix
            export_name = f"identity_{name}" if not name.startswith("identity_") else name
            if export_name not in contact_seen:
                groups["contact"].append(export_name)
                contact_seen.add(export_name)

        elif group == "totals":
            export_name = name
            if export_name not in totals_seen:
                groups["totals"].append(export_name)
                totals_seen.add(export_name)

        elif group == "items":
            # Item custom fields - stored without prefix in items group
            export_name = name
            if export_name not in items_seen:
                groups["items"].append(export_name)
                items_seen.add(export_name)

    return groups


def get_export_preferences(
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, bool]:
    """Return export-related preferences stored in export_distribution_invoices."""
    owner = _current_owner(owner_id, required=False)
    processor = _current_processor(processor_id, required=False)
    prefs = dict(EXPORT_PREF_DEFAULTS)

    if not owner or not processor:
        return prefs

    sb = _client()

    try:
        query = sb.table("export_distribution_invoices").select(
            "show_invoice_items_group,repeat_invoice_data"
        )
        query = _apply_context(query, owner_id=owner, processor_id=processor, table="export_distribution_invoices")
        res = query.limit(1).execute()
        rows = res.data or []

        if rows:
            record = rows[0]
            for col in EXPORT_PREF_FLAG_COLUMNS:
                if col in record and record[col] is not None:
                    prefs[col] = bool(record[col])

        return prefs
    except Exception:
        return prefs


def set_export_preferences(
    *,
    show_invoice_items_group: Optional[bool] = None,
    repeat_invoice_data: Optional[bool] = None,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, bool]:
    """Persist export-related toggles in export_distribution_invoices."""
    owner = _current_owner(owner_id)
    processor = _current_processor(processor_id)

    updates: Dict[str, Any] = {}
    if show_invoice_items_group is not None:
        updates["show_invoice_items_group"] = bool(show_invoice_items_group)
    if repeat_invoice_data is not None:
        updates["repeat_invoice_data"] = bool(repeat_invoice_data)

    if not updates:
        return get_export_preferences(owner_id=owner, processor_id=processor)

    sb = _client()

    try:
        # Use upsert to create row if it doesn't exist
        payload: Dict[str, Any] = {
            "owner_id": owner,
            "processor_id": processor,
            **updates,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        sb.table("export_distribution_invoices").upsert(
            payload,
            on_conflict=EXPORT_DISTRIBUTION_CONFLICT_KEY,
            returning="minimal",
        ).execute()
    except Exception as exc:
        raise RuntimeError("export_distribution_invoices_update_failed") from exc

    merged = get_export_preferences(owner_id=owner, processor_id=processor)
    merged.update({k: updates.get(k, merged.get(k)) for k in updates})
    return merged




