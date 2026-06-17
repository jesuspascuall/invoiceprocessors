"""
Custom Extracted Fields API Endpoints

This module provides REST API endpoints for managing custom extraction fields
per processor, including:
- Listing all custom fields (active and available defaults)
- Creating new custom fields
- Updating existing custom fields
- Deleting (soft delete) custom fields
- Enabling/disabling default fields
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from flask import g, jsonify, request, session

from app.services import db as db_service
from app.services.i18n import get_translations, normalize_language
from . import bp, _ctx


def _get_current_language() -> str:
    """Get the current user's language preference."""
    lang = getattr(g, "current_language", None)
    if not lang:
        lang = normalize_language(session.get("preferred_language"))
    return lang or "en"


def _translate_default_field(field: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """
    Translate a default field's display name and description based on language.

    Args:
        field: The field dictionary from the database
        lang: The target language code ('en' or 'es')

    Returns:
        A copy of the field with translated display name and description
    """
    if lang == "en":
        # English is the default, no translation needed
        return field

    translations = get_translations(lang)
    fields_i18n = translations.get("fields", {})

    # Get the translation dictionaries
    default_names = fields_i18n.get("default_field_names", {})
    default_descriptions = fields_i18n.get("default_field_descriptions", {})

    # Create a copy to avoid modifying the original
    translated = dict(field)

    field_name = field.get("field_name", "")
    field_group = field.get("field_group", "")

    # Translate display name
    if field_name in default_names:
        translated["field_display_name"] = default_names[field_name]

    # Translate description using group_fieldname key
    desc_key = f"{field_group}_{field_name}"
    if desc_key in default_descriptions:
        translated["field_description"] = default_descriptions[desc_key]

    return translated


@bp.get("/<mailbox_id>/custom-fields")
def list_custom_fields(mailbox_id: str):
    """
    List all custom fields for the processor.

    Query params:
        active_only: bool (default: false) - If true, only return active fields
        group: str (optional) - Filter by field group

    Returns:
        {
            "ok": true,
            "fields": [...],
            "by_group": {...}
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    try:
        active_only = request.args.get("active_only", "false").lower() == "true"
        group_filter = request.args.get("group")

        # Get all custom fields
        fields = db_service.get_custom_fields(
            owner_id=owner_id,
            processor_id=processor_id,
            active_only=active_only,
        )

        # Filter by group if specified
        if group_filter:
            fields = [f for f in fields if f.get("field_group") == group_filter]

        # Group fields
        by_group = db_service.get_custom_fields_by_group(
            owner_id=owner_id,
            processor_id=processor_id,
            active_only=active_only,
        )

        return jsonify({
            "ok": True,
            "fields": fields,
            "by_group": by_group,
        })

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.get("/<mailbox_id>/custom-fields/available-defaults")
def list_available_default_fields(mailbox_id: str):
    """
    List available (inactive) default fields that can be enabled.

    Query params:
        group: str (required) - Field group to get defaults for

    Note: identity group has no default fields - only mandatory name/tax_id

    Returns:
        {
            "ok": true,
            "fields": [...]
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    group = request.args.get("group")
    if not group:
        return jsonify({"ok": False, "error": "group parameter is required"}), 400

    # Identity group has no default fields
    if group == "identity":
        return jsonify({
            "ok": True,
            "fields": [],
        })

    try:
        fields = db_service.get_available_default_fields(
            group,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        # Translate field names and descriptions based on user's language
        lang = _get_current_language()
        translated_fields = [_translate_default_field(f, lang) for f in fields]

        return jsonify({
            "ok": True,
            "fields": translated_fields,
        })

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.post("/<mailbox_id>/custom-fields")
def create_custom_field(mailbox_id: str):
    """
    Create a new custom extraction field.

    Request body:
        {
            "field_group": "invoice|contact|totals|items",
            "field_name": "string (snake_case)",
            "field_type": "string|number|boolean|date",
            "field_description": "string",
            "field_display_name": "string (optional)"
        }

    Note: identity group does not allow custom fields - only mandatory name/tax_id

    Returns:
        {
            "ok": true,
            "field": {...}
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    payload = request.get_json(silent=True) or {}

    field_group = payload.get("field_group")
    field_name = payload.get("field_name")
    field_type = payload.get("field_type", "string")
    field_description = payload.get("field_description", "")
    field_display_name = payload.get("field_display_name")

    # Validation
    if not field_group:
        return jsonify({"ok": False, "error": "field_group is required"}), 400
    if not field_name:
        return jsonify({"ok": False, "error": "field_name is required"}), 400

    # Block identity group - it only supports mandatory name/tax_id fields
    if field_group == "identity":
        return jsonify({
            "ok": False,
            "error": "Identity group does not allow custom fields. Only mandatory name and tax_id are supported."
        }), 400

    try:
        field = db_service.create_custom_field(
            field_group=field_group,
            field_name=field_name,
            field_type=field_type,
            field_description=field_description,
            field_display_name=field_display_name,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        response = {
            "ok": True,
            "field": field,
        }

        # Extract and propagate warnings (e.g., export distribution failures)
        if field and "_warnings" in field:
            response["warnings"] = field.pop("_warnings")

        return jsonify(response)

    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.put("/<mailbox_id>/custom-fields/<int:field_id>")
@bp.patch("/<mailbox_id>/custom-fields/<int:field_id>")
def update_custom_field(mailbox_id: str, field_id: int):
    """
    Update an existing custom field.

    Request body (all optional):
        {
            "field_type": "string|number|boolean|date",
            "field_description": "string",
            "field_display_name": "string",
            "is_active": boolean,
            "display_order": number
        }

    Returns:
        {
            "ok": true,
            "field": {...}
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    payload = request.get_json(silent=True) or {}

    try:
        field = db_service.update_custom_field(
            field_id,
            field_type=payload.get("field_type"),
            field_description=payload.get("field_description"),
            field_display_name=payload.get("field_display_name"),
            is_active=payload.get("is_active"),
            display_order=payload.get("display_order"),
            owner_id=owner_id,
            processor_id=processor_id,
        )

        if not field:
            return jsonify({"ok": False, "error": "Field not found or no changes made"}), 404

        return jsonify({
            "ok": True,
            "field": field,
        })

    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.delete("/<mailbox_id>/custom-fields/<int:field_id>")
def delete_custom_field(mailbox_id: str, field_id: int):
    """
    Delete a custom field.

    - Custom fields: Permanently deleted (hard delete)
    - Default fields: Deactivated (soft delete, can be re-enabled via 'Add Field')

    Existing extracted data in invoices is preserved. If a field with the same
    name is created later, it will reconnect to the existing data.

    Returns:
        {
            "ok": true
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    try:
        success = db_service.delete_custom_field(
            field_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        if not success:
            return jsonify({"ok": False, "error": "Field not found or could not be deleted"}), 404

        return jsonify({"ok": True})

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.post("/<mailbox_id>/custom-fields/enable-defaults")
def enable_default_fields(mailbox_id: str):
    """
    Enable (activate) selected default fields.

    Request body:
        {
            "field_ids": [1, 2, 3, ...]
        }

    Returns:
        {
            "ok": true,
            "enabled_count": number
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    payload = request.get_json(silent=True) or {}
    field_ids = payload.get("field_ids", [])

    if not field_ids or not isinstance(field_ids, list):
        return jsonify({"ok": False, "error": "field_ids array is required"}), 400

    try:
        # Ensure all IDs are integers
        field_ids = [int(fid) for fid in field_ids]

        count = db_service.enable_default_fields(
            field_ids,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        return jsonify({
            "ok": True,
            "enabled_count": count,
        })

    except (ValueError, TypeError) as e:
        return jsonify({"ok": False, "error": f"Invalid field_ids: {e}"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.post("/<mailbox_id>/custom-fields/<int:field_id>/toggle")
def toggle_custom_field(mailbox_id: str, field_id: int):
    """
    Toggle a custom field's active state.

    Request body:
        {
            "is_active": boolean
        }

    Returns:
        {
            "ok": true,
            "field": {...}
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    payload = request.get_json(silent=True) or {}
    is_active = payload.get("is_active")

    if is_active is None:
        return jsonify({"ok": False, "error": "is_active is required"}), 400

    try:
        field = db_service.update_custom_field(
            field_id,
            is_active=bool(is_active),
            owner_id=owner_id,
            processor_id=processor_id,
        )

        if not field:
            return jsonify({"ok": False, "error": "Field not found"}), 404

        return jsonify({
            "ok": True,
            "field": field,
        })

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp.get("/<mailbox_id>/custom-fields/<int:field_id>")
def get_custom_field(mailbox_id: str, field_id: int):
    """
    Get a single custom field by ID.

    Returns:
        {
            "ok": true,
            "field": {...}
        }
    """
    owner_id, processor_id = _ctx(mailbox_id)

    try:
        field = db_service.get_custom_field_by_id(
            field_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        if not field:
            return jsonify({"ok": False, "error": "Field not found"}), 404

        return jsonify({
            "ok": True,
            "field": field,
        })

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
