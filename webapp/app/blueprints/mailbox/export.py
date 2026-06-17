from __future__ import annotations

import io
from datetime import datetime, date, timedelta
from typing import Optional

from flask import (
    current_app,
    jsonify,
    render_template,
    request,
    send_file,
)
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Font, PatternFill

from app.services.mailboxes import get_mailbox
from app.services import db as db_service
from . import bp, _ctx, _t, _bool_label, _coerce_bool

EXPORT_DEFAULT_LIMIT = 50
EXPORT_MAX_LIMIT = 1000
EXPORT_MAX_ROWS = 10_000
EXPORT_PREFERRED_SEQUENCE: tuple[str, ...] = (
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
EXPORT_REQUIRED_FIELDS: set[str] = set()

INVOICE_GROUP_KEY = "invoices"
ITEMS_GROUP_KEY = "invoice_items"
INVOICE_GROUP_COLOR = "3b82f6"
ITEM_GROUP_COLOR = "fb923c"

ITEM_EXPORT_SOURCE_MAP: dict[str, str] = {
    "item_description": "description",
    "item_quantity": "quantity",
    "item_unit_price": "net_price",
    "item_total_price": "net_total",
    "item_tax_rate": "vat_rate",
    "item_tax_amount": "tax_amount",
    "item_discount_rate": "discount_rate",
    "item_gross_total": "gross_total",
    "item_line_number": "line_number",
}
ITEM_EXPORT_PREFERRED_ORDER: tuple[str, ...] = (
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
ITEM_EXPORT_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "item_tax_amount": ("tax_amount", "gross_total", "net_total", "vat_rate"),
}

EXPORT_FALLBACK_FIELDS: tuple[str, ...] = EXPORT_PREFERRED_SEQUENCE + ITEM_EXPORT_PREFERRED_ORDER

EXPORT_FIELD_LABELS: dict[str, str] = {
    "id": "ID",
    "id_user": "Internal ID",
    "verified": "Verified",
    "invoice_number": "Invoice number",
    "issue_date": "Issue date",
    "due_date": "Due date",
    "language": "Language",
    "doc_name": "Document name",
    "payment_method": "Payment method",
    "identity_name": "Identity name",
    "identity_tax_id": "Identity Tax ID",
    "contact_name": "Contact name",
    "contact_tax_id": "Tax ID",
    "contact_full_address": "Full address",
    "contact_address": "Address",
    "contact_city": "City",
    "contact_postal_code": "Postal code",
    "contact_province": "Province",
    "contact_country": "Country",
    "contact_number": "Phone number",
    "contact_email": "Email",
    "net_worth": "Net amount",
    "total_vat": "Total VAT",
    "gross_worth": "Gross amount",
    "currency": "Currency",
    "description": "Description",
    "discount_rate": "Discount %",
    "net_price": "Net unit cost",
    "quantity": "Quantity",
    "net_total": "Net total cost",
    "vat_rate": "VAT %",
    "gross_total": "Gross total cost",
    # Invoice items (export)
    "item_description": "Description",
    "item_unit_price": "Unit price",
    "item_quantity": "Quantity",
    "item_total_price": "Total price",
    "item_tax_rate": "Tax rate",
    "item_tax_amount": "Tax amount",
    "item_discount_rate": "Discount %",
    "item_gross_total": "Gross total",
    "item_line_number": "Line number",
    "item_id": "Item ID",
}

def _humanize_export_field(field: str) -> str:
    if not field:
        return ""
    parts = [segment.capitalize() for segment in field.split("_") if segment]
    return " ".join(parts) if parts else field

def _export_label_for_field(field: str, custom_field_labels: Optional[dict[str, str]] = None) -> str:
    """Get display label for an export field.

    Args:
        field: The field name
        custom_field_labels: Optional dict mapping custom field names to their display names

    Returns:
        The display label for the field
    """
    # First check if there's a custom label provided
    if custom_field_labels and field in custom_field_labels:
        return custom_field_labels[field]
    # Then check standard labels
    fallback = EXPORT_FIELD_LABELS.get(field) or _humanize_export_field(field)
    return _t(f"fields.{field}", fallback)

def _export_value_for_field(field: str, value: object) -> object:
    return value

def _stringify_export_value(field: str, value: object) -> str:
    coerced = _export_value_for_field(field, value)
    if coerced is None:
        return ""
    if isinstance(coerced, bool):
        return _bool_label(coerced)
    if isinstance(coerced, bytes):
        try:
            return coerced.decode("utf-8")
        except UnicodeDecodeError:
            return coerced.decode("latin-1", errors="replace")
    if isinstance(coerced, datetime):
        return coerced.isoformat()
    if isinstance(coerced, date):
        return coerced.isoformat()
    if isinstance(coerced, timedelta):
        return str(coerced.total_seconds())
    return str(coerced)

def _get_active_custom_fields_for_export(
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Get active custom fields grouped by their target export group.

    Returns:
        Tuple of (grouped_fields, labels_map):
        - grouped_fields: dict mapping export group names to lists of export field names
          - invoice, contact, totals fields go to 'invoices' group
          - items fields go to 'invoice_items' group
        - labels_map: dict mapping export field names to their display labels
    """
    try:
        custom_fields = db_service.get_custom_fields(
            owner_id=owner_id,
            processor_id=processor_id,
            active_only=True,
            include_defaults=False,  # Only get custom fields, not defaults
        )
    except Exception:
        return {"invoices": [], "invoice_items": []}, {}

    invoice_custom: list[str] = []
    item_custom: list[str] = []
    labels_map: dict[str, str] = {}

    for field in custom_fields:
        group = field.get("field_group")
        name = field.get("field_name")
        display_name = field.get("field_display_name") or name.replace("_", " ").title()
        if not group or not name:
            continue

        if group == "items":
            # Item fields get item_ prefix
            export_name = f"item_{name}" if not name.startswith("item_") else name
            item_custom.append(export_name)
        elif group == "contact":
            # Contact fields get contact_ prefix
            export_name = f"contact_{name}" if not name.startswith("contact_") else name
            invoice_custom.append(export_name)
        elif group == "identity":
            # Identity fields get identity_ prefix
            export_name = f"identity_{name}" if not name.startswith("identity_") else name
            invoice_custom.append(export_name)
        else:
            # Invoice and totals fields - no prefix
            export_name = name
            invoice_custom.append(export_name)

        labels_map[export_name] = display_name

    return {
        "invoices": invoice_custom,
        "invoice_items": item_custom,
    }, labels_map


def _export_field_groups(
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[dict[str, list[str]], list[str], list[str], list[str], list[str], dict[str, str], list[str], list[str], dict[str, str]]:
    """Return grouped export fields and ordered lists per group.

    Returns:
        Tuple of (groups, invoice_fields, totals_fields, contact_fields, item_fields, item_source_map,
                  custom_invoice_fields, custom_item_fields, custom_field_labels)
    """
    groups = db_service.get_available_fields_grouped(
        owner_id=owner_id,
        processor_id=processor_id,
    ) or {}
    invoice_fields = list(groups.get("invoice", []))
    totals_fields = list(groups.get("totals", []))
    contact_fields = list(groups.get("contact", []))
    item_fields_raw = list(groups.get("items", []))

    # Get active custom fields for export
    custom_fields_grouped, custom_field_labels = _get_active_custom_fields_for_export(
        owner_id=owner_id,
        processor_id=processor_id,
    )
    custom_invoice_fields = custom_fields_grouped.get("invoices", [])
    custom_item_fields = custom_fields_grouped.get("invoice_items", [])

    def _normalize_item_export_fields(raw_fields: list[str], custom_items: list[str] = None) -> tuple[list[str], dict[str, str]]:
        if not raw_fields and not custom_items:
            return [], {}
        source_to_export = {source: export for export, source in ITEM_EXPORT_SOURCE_MAP.items()}
        export_fields: list[str] = []
        export_to_source: dict[str, str] = {}
        seen: set[str] = set()

        for field in raw_fields or []:
            candidate = str(field or "").strip()
            if not candidate:
                continue
            export_name = source_to_export.get(candidate)
            if not export_name:
                export_name = f"item_{candidate}"
            if export_name in seen:
                continue
            seen.add(export_name)
            export_fields.append(export_name)
            export_to_source[export_name] = candidate

        for export_name, source_name in ITEM_EXPORT_SOURCE_MAP.items():
            if export_name in seen:
                continue
            seen.add(export_name)
            export_fields.append(export_name)
            export_to_source[export_name] = source_name

        # Add custom item fields
        for custom_field in (custom_items or []):
            if custom_field in seen:
                continue
            seen.add(custom_field)
            export_fields.append(custom_field)
            # Custom fields source from custom_fields JSONB
            source_name = custom_field.replace("item_", "", 1) if custom_field.startswith("item_") else custom_field
            export_to_source[custom_field] = source_name

        ordered: list[str] = []
        for name in ITEM_EXPORT_PREFERRED_ORDER:
            if name in seen:
                ordered.append(name)
        for name in export_fields:
            if name not in ordered:
                ordered.append(name)
        return ordered, export_to_source

    item_fields, item_source_map = _normalize_item_export_fields(item_fields_raw, custom_item_fields)

    # Add custom invoice fields to the appropriate lists
    # Custom fields are appended after standard fields
    all_invoice_fields = invoice_fields + [f for f in custom_invoice_fields if f not in invoice_fields]

    return groups, all_invoice_fields, totals_fields, contact_fields, item_fields, item_source_map, custom_invoice_fields, custom_item_fields, custom_field_labels

def _default_export_order(
    invoice_fields: list[str],
    totals_fields: list[str],
    contact_fields: list[str],
) -> list[str]:
    """Compose the default column order for exports."""
    ordered_fields: list[str] = []
    seen: set[str] = set()

    def _append(fields: list[str]) -> None:
        for field in fields:
            if field and field not in seen:
                ordered_fields.append(field)
                seen.add(field)

    for candidate in EXPORT_PREFERRED_SEQUENCE:
        if any(candidate in bucket for bucket in (invoice_fields, totals_fields, contact_fields)):
            _append([candidate])

    _append(invoice_fields)
    _append(totals_fields)
    _append(contact_fields)

    if not ordered_fields:
        ordered_fields = list(EXPORT_FALLBACK_FIELDS)

    return ordered_fields

def _default_item_order(item_fields: list[str]) -> list[str]:
    """Compose the default column order for invoice item exports."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _append(fields: list[str]) -> None:
        for field in fields:
            if field and field not in seen:
                ordered.append(field)
                seen.add(field)

    _append([f for f in ITEM_EXPORT_PREFERRED_ORDER if f in item_fields])
    _append(item_fields)
    return ordered

def _base_export_orders(
    invoice_fields: list[str],
    totals_fields: list[str],
    contact_fields: list[str],
    item_fields: list[str],
) -> tuple[list[str], list[str], list[str]]:
    invoice_order = _default_export_order(invoice_fields, totals_fields, contact_fields)
    item_order = _default_item_order(item_fields)
    return invoice_order, item_order, invoice_order + item_order

def _item_source_fields_for_export(item_fields: list[str], item_source_map: dict[str, str]) -> list[str]:
    required: set[str] = set()
    for field in item_fields:
        source_field = item_source_map.get(field)
        if source_field:
            required.add(source_field)
        for dep in ITEM_EXPORT_DEPENDENCIES.get(field, ()):
            required.add(dep)
    return list(required)

def _column_group_map(invoice_order: list[str], item_order: list[str]) -> dict[str, str]:
    mapping = {field: INVOICE_GROUP_KEY for field in invoice_order}
    mapping.update({field: ITEMS_GROUP_KEY for field in item_order})
    return mapping

def _resolve_visible_export_fields(
    distribution_order: list[str],
    invoice_order: list[str],
    item_order: list[str],
    *,
    show_items_group: bool,
) -> tuple[list[str], list[str], list[str], list[str]]:
    include_items_group = bool(show_items_group)
    if not distribution_order:
        include_items_group = True

    invoice_set = set(invoice_order)
    item_set = set(item_order)
    default_all = list(invoice_order + item_order)
    visible_invoice: list[str] = []
    visible_items: list[str] = []
    saved_order = [
        field for field in (distribution_order or [])
        if field in invoice_set or field in item_set
    ]
    if saved_order:
        for field in saved_order:
            if field in invoice_set and field not in visible_invoice:
                visible_invoice.append(field)
            elif field in item_set and field not in visible_items:
                visible_items.append(field)
        if include_items_group and not visible_items:
            visible_items = list(item_order)
    else:
        visible_invoice = list(invoice_order)
        visible_items = list(item_order) if include_items_group else []

    for required_field in EXPORT_REQUIRED_FIELDS:
        if required_field in invoice_set and required_field not in visible_invoice:
            visible_invoice.insert(0, required_field)

    visible_order = visible_invoice + visible_items
    hidden_fields = [field for field in default_all if field not in set(visible_order)]
    return visible_order, hidden_fields, visible_invoice, visible_items

def _normalize_preview_value(field: str, value: object) -> object:
    coerced = _export_value_for_field(field, value)
    if coerced is None:
        return None
    if isinstance(coerced, datetime):
        return coerced.isoformat()
    if isinstance(coerced, date):
        return coerced.isoformat()
    if isinstance(coerced, timedelta):
        return coerced.total_seconds()
    if isinstance(coerced, (str, int, float, bool)):
        return coerced
    return str(coerced)

def _serialize_invoice_section(row: dict[str, object], fields: list[str]) -> dict[str, object]:
    """Serialize invoice row for export, extracting custom fields from JSONB if needed."""
    result = {}
    custom_fields_jsonb = row.get("custom_fields") or {}
    for field in fields:
        # First try direct column access
        value = row.get(field)
        # If not found and we have custom_fields JSONB, try extracting from there
        if value is None and isinstance(custom_fields_jsonb, dict):
            # Custom fields may be stored with or without prefix
            # e.g., "order_number" or field itself
            if field in custom_fields_jsonb:
                value = custom_fields_jsonb[field]
            # Try without contact_ prefix for contact custom fields stored in invoice
            elif field.startswith("contact_"):
                unprefixed = field.replace("contact_", "", 1)
                if unprefixed in custom_fields_jsonb:
                    value = custom_fields_jsonb[unprefixed]
        result[field] = _normalize_preview_value(field, value)
    return result

def _compute_item_tax_amount(item_row: dict[str, object]) -> object:
    direct = item_row.get("tax_amount")
    if direct not in (None, ""):
        return direct
    try:
        gross = float(item_row.get("gross_total"))
        net = float(item_row.get("net_total"))
        diff = gross - net
        return round(diff, 2)
    except Exception:
        pass
    try:
        rate = float(item_row.get("vat_rate"))
        base = float(item_row.get("net_total"))
        return round(base * rate / 100.0, 2)
    except Exception:
        return None

def _serialize_item_section(
    item_row: dict[str, object],
    item_fields: list[str],
    item_source_map: dict[str, str],
) -> dict[str, object]:
    """Serialize item row for export, extracting custom fields from JSONB if needed."""
    payload: dict[str, object] = {}
    normalized = dict(item_row or {})
    normalized.setdefault("tax_amount", _compute_item_tax_amount(normalized))
    # Get custom_fields JSONB for item custom field extraction
    item_custom_fields = normalized.get("custom_fields") or {}
    for export_field in item_fields:
        source_field = item_source_map.get(export_field) or export_field.replace("item_", "", 1)
        value = normalized.get(source_field)
        if export_field == "item_tax_amount":
            value = normalized.get("tax_amount")
        # If not found in direct columns, try custom_fields JSONB
        if value is None and isinstance(item_custom_fields, dict):
            if source_field in item_custom_fields:
                value = item_custom_fields[source_field]
            elif export_field.replace("item_", "", 1) in item_custom_fields:
                value = item_custom_fields[export_field.replace("item_", "", 1)]
        payload[export_field] = _normalize_preview_value(export_field, value)
    return payload

def _fetch_export_rows(
    invoice_fields: list[str],
    item_fields: list[str],
    item_source_map: dict[str, str],
    *,
    owner_id: Optional[str],
    processor_id: Optional[str],
    limit: int,
    repeat_invoice_data: bool,
    row_limit: int = EXPORT_MAX_ROWS,
    verified_only: bool = False,
    filter_type: str = "limit",
    created_from: Optional[date] = None,
    created_to: Optional[date] = None,
    issue_from: Optional[date] = None,
    issue_to: Optional[date] = None,
) -> list[dict[str, object]]:
    # Build list of additional fields needed for enrichment
    extra_fields = ["custom_fields"]  # Always include for custom field values
    # Include processor_identity_id if identity fields are requested (for enrichment)
    identity_fields = {"identity_name", "identity_tax_id"}
    if any(f in identity_fields for f in invoice_fields):
        extra_fields.append("processor_identity_id")
    # Always include id if item_fields are present
    if item_fields:
        extra_fields.append("id")
    invoice_fetch_fields = list(
        dict.fromkeys(list(invoice_fields) + extra_fields)
    )
    effective_limit = limit or EXPORT_DEFAULT_LIMIT

    # Determine fetch method based on filter_type
    if filter_type == "created" and (created_from or created_to):
        invoices = db_service.fetch_invoices_by_date_range(
            date_field="created_at",
            date_from=created_from,
            date_to=created_to,
            fields=invoice_fetch_fields,
            owner_id=owner_id,
            processor_id=processor_id,
            verified_only=verified_only,
            limit=EXPORT_MAX_LIMIT,
        )
    elif filter_type == "issue" and (issue_from or issue_to):
        invoices = db_service.fetch_invoices_by_date_range(
            date_field="issue_date",
            date_from=issue_from,
            date_to=issue_to,
            fields=invoice_fetch_fields,
            owner_id=owner_id,
            processor_id=processor_id,
            verified_only=verified_only,
            limit=EXPORT_MAX_LIMIT,
        )
    else:
        # Default: fetch by limit
        invoices = db_service.fetch_last_invoices(
            limit=effective_limit,
            fields=invoice_fetch_fields,
            owner_id=owner_id,
            processor_id=processor_id,
            verified_only=verified_only,
        )
    output_invoice_fields = list(invoice_fields)
    if not item_fields:
        return [_serialize_invoice_section(inv, output_invoice_fields) for inv in invoices]

    invoice_ids = [inv.get("id") for inv in invoices if inv.get("id") not in (None, "")]
    source_fields = _item_source_fields_for_export(item_fields, item_source_map)
    # Always include custom_fields JSONB column for item custom field extraction
    if "custom_fields" not in source_fields:
        source_fields.append("custom_fields")
    items_map_raw = db_service.fetch_invoice_items_for_invoices(
        invoice_ids,
        fields=source_fields,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    items_map = {
        str(key): value for key, value in items_map_raw.items()
        if key not in (None, "")
    }

    rows: list[dict[str, object]] = []
    for inv in invoices:
        invoice_section = _serialize_invoice_section(inv, output_invoice_fields)
        inv_id = inv.get("id")
        inv_key = str(inv_id) if inv_id not in (None, "") else None
        item_entries = items_map.get(inv_key, []) if inv_key is not None else []
        if not item_entries:
            combined = dict(invoice_section)
            for field in item_fields:
                combined[field] = ""
            rows.append(combined)
            if len(rows) >= row_limit:
                break
            continue

        for idx, item in enumerate(item_entries):
            if len(rows) >= row_limit:
                break
            if repeat_invoice_data or idx == 0:
                inv_payload = invoice_section
            else:
                inv_payload = {field: "" for field in output_invoice_fields}
            combined = dict(inv_payload)
            combined.update(_serialize_item_section(item, item_fields, item_source_map))
            rows.append(combined)
        if len(rows) >= row_limit:
            break
    return rows[:row_limit]

@bp.get("/<mailbox_id>/exportar")
def mailbox_exportar(mailbox_id: str):
    return render_template(
        "mailbox.html",
        mailbox_id=mailbox_id,
        mailbox_name=get_mailbox(mailbox_id).get("name"),
        active_tab="exportar",
        resultados=None,
        records=None,
        allowed=sorted(current_app.config.get("ALLOWED_EXTENSIONS", [])),
        title=_t("menu.export", "Export"),
    )

@bp.get("/<mailbox_id>/exportar/preferences")
def mailbox_exportar_preferences(mailbox_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        distribution = db_service.get_export_distribution(
            owner_id=owner_id,
            processor_id=processor_id,
        )
        prefs = db_service.get_export_preferences(
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({
            "order": distribution.get("order") or [],
            "updated_at": distribution.get("updated_at"),
            "show_invoice_items_group": bool(prefs.get("show_invoice_items_group", True)),
            "repeat_invoice_data": bool(prefs.get("repeat_invoice_data", True)),
        })
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "unexpected_error", "detail": str(exc)}), 500

@bp.post("/<mailbox_id>/exportar/preferences")
def mailbox_exportar_preferences_save(mailbox_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    payload = request.get_json(silent=True) or {}
    order = payload.get("order")
    if not isinstance(order, list):
        return jsonify({"ok": False, "error": "order_invalid"}), 400
    show_items_raw = payload.get("show_invoice_items_group")
    repeat_invoice_raw = payload.get("repeat_invoice_data")
    show_items_flag = _coerce_bool(show_items_raw) if show_items_raw is not None else None
    repeat_invoice_flag = _coerce_bool(repeat_invoice_raw) if repeat_invoice_raw is not None else None
    try:
        saved = db_service.set_export_distribution(
            order,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        prefs = db_service.set_export_preferences(
            show_invoice_items_group=show_items_flag,
            repeat_invoice_data=repeat_invoice_flag,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({
            "ok": True,
            "order": saved,
            "show_invoice_items_group": bool(prefs.get("show_invoice_items_group", True)),
            "repeat_invoice_data": bool(prefs.get("repeat_invoice_data", True)),
        })
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "unexpected_error", "detail": str(exc)}), 500

@bp.get("/<mailbox_id>/exportar/preview")
def mailbox_exportar_preview(mailbox_id: str):
    """Devuelve una vista previa corta con el orden actual de columnas."""
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        limit = int(request.args.get("limit", 10))
    except Exception:
        limit = 3
    limit = max(1, min(limit, 25))

    (
        groups,
        invoice_fields,
        totals_fields,
        contact_fields,
        item_fields,
        item_source_map,
        custom_invoice_fields,
        custom_item_fields,
        custom_field_labels,
    ) = _export_field_groups(owner_id=owner_id, processor_id=processor_id)
    invoice_order, item_order, default_order = _base_export_orders(
        invoice_fields,
        totals_fields,
        contact_fields,
        item_fields,
    )
    column_groups = _column_group_map(invoice_order, item_order)
    # Add custom fields to column_groups
    for custom_field in custom_invoice_fields:
        column_groups[custom_field] = INVOICE_GROUP_KEY
    for custom_field in custom_item_fields:
        column_groups[custom_field] = ITEMS_GROUP_KEY

    group_labels = {
        INVOICE_GROUP_KEY: _t("fields.group_invoice", "Invoices"),
        ITEMS_GROUP_KEY: _t("fields.group_invoice_items", "Invoice Items"),
    }
    group_colors = {
        INVOICE_GROUP_KEY: INVOICE_GROUP_COLOR,
        ITEMS_GROUP_KEY: ITEM_GROUP_COLOR,
    }

    distribution = db_service.get_export_distribution(
        owner_id=owner_id,
        processor_id=processor_id,
    )
    prefs = db_service.get_export_preferences(
        owner_id=owner_id,
        processor_id=processor_id,
    )
    show_items_group = bool(prefs.get("show_invoice_items_group", True))
    repeat_invoice_data = bool(prefs.get("repeat_invoice_data", True))
    visible_order, hidden_fields, _, _ = _resolve_visible_export_fields(
        distribution.get("order") or [],
        invoice_order,
        item_order,
        show_items_group=show_items_group,
    )

    rows = _fetch_export_rows(
        invoice_order,
        item_order,
        item_source_map,
        owner_id=owner_id,
        processor_id=processor_id,
        limit=limit,
        repeat_invoice_data=repeat_invoice_data,
        row_limit=EXPORT_MAX_ROWS,
        verified_only=True,
    )

    # Generate labels for all fields including custom fields
    labels = {field: _export_label_for_field(field, custom_field_labels) for field in default_order}
    # Add labels for any custom fields not already in default_order
    for custom_field in custom_invoice_fields + custom_item_fields:
        if custom_field not in labels:
            labels[custom_field] = _export_label_for_field(custom_field, custom_field_labels)
    
    # Calculate factory default hidden fields (fields in default_order not in EXPORT_FALLBACK_FIELDS)
    fallback_set = set(EXPORT_FALLBACK_FIELDS)
    default_hidden = [f for f in default_order if f not in fallback_set]

    return jsonify(
        {
            "columns": visible_order,
            "rows": rows,
            "labels": labels,
            "default_order": default_order,
            "hidden": hidden_fields,
            "default_hidden": default_hidden,
            "groups": {
                INVOICE_GROUP_KEY: invoice_order,
                ITEMS_GROUP_KEY: item_order,
            },
            "column_groups": column_groups,
            "required": sorted(f for f in EXPORT_REQUIRED_FIELDS if f in visible_order),
            "group_labels": group_labels,
            "group_colors": group_colors,
            "distribution_order": distribution.get("order") or [],
            "distribution_updated_at": distribution.get("updated_at"),
            "repeat_invoice_data": repeat_invoice_data,
            "show_invoice_items_group": show_items_group,
        }
    )

def _parse_date_param(value: Optional[str]) -> Optional[date]:
    """Parse a date string from request parameters (YYYY-MM-DD format)."""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


@bp.get("/<mailbox_id>/exportar/xlsx")
def mailbox_exportar_xlsx(mailbox_id: str):
    """Descarga un archivo XLSX con los campos seleccionados por el usuario."""
    # Parse filter type and parameters
    filter_type = request.args.get("filter_type", "limit").strip().lower()
    if filter_type not in ("limit", "created", "issue"):
        filter_type = "limit"

    try:
        requested_limit = int(request.args.get("limit", EXPORT_DEFAULT_LIMIT))
    except Exception:
        requested_limit = EXPORT_DEFAULT_LIMIT
    if requested_limit < 1:
        limit = EXPORT_DEFAULT_LIMIT
    else:
        limit = min(requested_limit, EXPORT_MAX_LIMIT)

    # Parse date range parameters
    created_from = _parse_date_param(request.args.get("created_from"))
    created_to = _parse_date_param(request.args.get("created_to"))
    issue_from = _parse_date_param(request.args.get("issue_from"))
    issue_to = _parse_date_param(request.args.get("issue_to"))

    # Log received parameters for debugging
    current_app.logger.info(
        f"[export xlsx] filter_type={filter_type}, limit={limit}, "
        f"created_from={request.args.get('created_from')} -> {created_from}, "
        f"created_to={request.args.get('created_to')} -> {created_to}, "
        f"issue_from={request.args.get('issue_from')} -> {issue_from}, "
        f"issue_to={request.args.get('issue_to')} -> {issue_to}"
    )

    owner_id, processor_id = _ctx(mailbox_id)
    (
        groups,
        invoice_fields,
        totals_fields,
        contact_fields,
        item_fields,
        item_source_map,
        custom_invoice_fields,
        custom_item_fields,
        custom_field_labels,
    ) = _export_field_groups(owner_id=owner_id, processor_id=processor_id)
    invoice_order, item_order, default_order = _base_export_orders(
        invoice_fields,
        totals_fields,
        contact_fields,
        item_fields,
    )
    column_groups = _column_group_map(invoice_order, item_order)
    # Add custom fields to column_groups
    for custom_field in custom_invoice_fields:
        column_groups[custom_field] = INVOICE_GROUP_KEY
    for custom_field in custom_item_fields:
        column_groups[custom_field] = ITEMS_GROUP_KEY

    group_labels = {
        INVOICE_GROUP_KEY: _t("fields.group_invoice", "Invoices"),
        ITEMS_GROUP_KEY: _t("fields.group_invoice_items", "Invoice Items"),
    }
    group_colors = {
        INVOICE_GROUP_KEY: INVOICE_GROUP_COLOR,
        ITEMS_GROUP_KEY: ITEM_GROUP_COLOR,
    }

    distribution = db_service.get_export_distribution(
        owner_id=owner_id,
        processor_id=processor_id,
    )
    prefs = db_service.get_export_preferences(
        owner_id=owner_id,
        processor_id=processor_id,
    )
    visible_order, _, visible_invoice_fields, visible_item_fields = _resolve_visible_export_fields(
        distribution.get("order") or [],
        invoice_order,
        item_order,
        show_items_group=bool(prefs.get("show_invoice_items_group", True)),
    )

    if not visible_order:
        visible_order = list(default_order)

    final_fields: list[str] = []
    seen_final: set[str] = set()
    for field in visible_order:
        if field and field not in seen_final:
            final_fields.append(field)
            seen_final.add(field)

    if not final_fields:
        final_fields = list(EXPORT_FALLBACK_FIELDS)

    for required_field in EXPORT_REQUIRED_FIELDS:
        if required_field in default_order and required_field not in final_fields:
            final_fields.insert(0, required_field)
            seen_final.add(required_field)

    visible_invoice_fields = [f for f in final_fields if column_groups.get(f) == INVOICE_GROUP_KEY]
    visible_item_fields = [f for f in final_fields if column_groups.get(f) == ITEMS_GROUP_KEY]

    rows = _fetch_export_rows(
        visible_invoice_fields,
        visible_item_fields,
        item_source_map,
        owner_id=owner_id,
        processor_id=processor_id,
        limit=limit,
        repeat_invoice_data=bool(prefs.get("repeat_invoice_data", True)),
        row_limit=EXPORT_MAX_ROWS,
        verified_only=True,
        filter_type=filter_type,
        created_from=created_from,
        created_to=created_to,
        issue_from=issue_from,
        issue_to=issue_to,
    )

    for r in rows:
        for date_field in ("issue_date", "due_date"):
            if date_field in r and r.get(date_field) not in (None, ""):
                r[date_field] = db_service.normalize_date_ddmmyyyy(r.get(date_field))

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = _t("documents.title", "Processed documents")

    def _excel_color(hex_color: str, alpha: str = "FF") -> str:
        cleaned = hex_color.replace("#", "").upper()
        return f"{alpha}{cleaned}"

    worksheet.append(["" for _ in final_fields])
    header_labels = [_export_label_for_field(field, custom_field_labels) for field in final_fields]
    worksheet.append(header_labels)

    # Group headers (row 1)
    if final_fields:
        spans: list[tuple[str, int, int]] = []
        current_group = column_groups.get(final_fields[0], INVOICE_GROUP_KEY)
        start_idx = 1
        for idx, field in enumerate(final_fields, start=1):
            group_name = column_groups.get(field, INVOICE_GROUP_KEY)
            if group_name != current_group:
                spans.append((current_group, start_idx, idx - 1))
                current_group = group_name
                start_idx = idx
        spans.append((current_group, start_idx, len(final_fields)))

        for group_name, start, end in spans:
            cell = worksheet.cell(row=1, column=start, value=group_labels.get(group_name, group_name.title()))
            if end > start:
                worksheet.merge_cells(start_row=1, start_column=start, end_row=1, end_column=end)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            color = group_colors.get(group_name)
            if color:
                fill = PatternFill(
                    fill_type="solid",
                    start_color=_excel_color(color),
                    end_color=_excel_color(color),
                )
                cell.fill = fill
                cell.font = Font(color="FFFFFFFF", bold=True)

    # Column headers (row 2) with light fills
    for idx, field in enumerate(final_fields, start=1):
        group_name = column_groups.get(field, INVOICE_GROUP_KEY)
        color = group_colors.get(group_name)
        if color:
            worksheet.cell(row=2, column=idx).fill = PatternFill(
                fill_type="solid",
                start_color=_excel_color(color, alpha="D0"),
                end_color=_excel_color(color, alpha="D0"),
            )
        worksheet.cell(row=2, column=idx).font = Font(bold=True)

    for r in rows:
        worksheet.append([
            _stringify_export_value(field, r.get(field))
            for field in final_fields
        ])

    for col_idx in range(1, worksheet.max_column + 1):
        column_letter = get_column_letter(col_idx)
        max_length = 0
        for cell in worksheet[column_letter]:
            value = cell.value
            if value is None:
                continue
            length = len(str(value))
            if length > max_length:
                max_length = length
        if max_length > 0:
            worksheet.column_dimensions[column_letter].width = max_length + 2

    worksheet.freeze_panes = "A3"

    payload = io.BytesIO()
    workbook.save(payload)
    payload.seek(0)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    # Generate descriptive filename based on filter type
    if filter_type == "created" and (created_from or created_to):
        date_range_str = ""
        if created_from:
            date_range_str += created_from.strftime("%Y%m%d")
        date_range_str += "_to_"
        if created_to:
            date_range_str += created_to.strftime("%Y%m%d")
        fname = f"invoices_created_{date_range_str}_{ts}.xlsx"
    elif filter_type == "issue" and (issue_from or issue_to):
        date_range_str = ""
        if issue_from:
            date_range_str += issue_from.strftime("%Y%m%d")
        date_range_str += "_to_"
        if issue_to:
            date_range_str += issue_to.strftime("%Y%m%d")
        fname = f"invoices_issued_{date_range_str}_{ts}.xlsx"
    else:
        fname = f"invoices_last_{limit}_{ts}.xlsx"
    return send_file(
        payload,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=fname,
    )
