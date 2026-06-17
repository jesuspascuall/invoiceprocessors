from __future__ import annotations

from flask import (
    current_app,
    jsonify,
    render_template,
    request,
)

from app.services.mailboxes import get_mailbox
from app.services import db as db_service
from . import bp, _ctx, _t, _coerce_bool

@bp.get("/<mailbox_id>/campos")
def mailbox_campos(mailbox_id: str):
    # Provide available fields and current preferences to the template
    owner_id, processor_id = _ctx(mailbox_id)
    # Get field states from custom_extracted_fields (selected = enabled fields)
    field_data = db_service.get_available_and_selected_fields(
        owner_id=owner_id,
        processor_id=processor_id,
    )
    prefs = field_data.get("selected", {})
    # Get custom fields grouped by field_group
    custom_fields_data = db_service.get_custom_fields_by_group(
        owner_id=owner_id,
        processor_id=processor_id,
        active_only=False,  # Show all fields (active and inactive)
    )
    return render_template(
        "mailbox.html",
        mailbox_id=mailbox_id,
        mailbox_name=get_mailbox(mailbox_id).get("name"),
        active_tab="campos",
        resultados=None,
        records=None,
        allowed=sorted(current_app.config.get("ALLOWED_EXTENSIONS", [])),
        field_prefs=prefs,
        custom_fields_data=custom_fields_data,
        title=_t("menu.fields", "Fields"),
    )

@bp.get("/<mailbox_id>/campos/json")
def mailbox_campos_json(mailbox_id: str):
    """
    Get field preferences for the drawer.

    Now uses custom_extracted_fields table to determine visible fields:
    - Mandatory fields are always visible
    - Active default/custom fields are visible
    - Inactive fields are available but not selected
    """
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        # Use the new function that reads from custom_extracted_fields
        result = db_service.get_available_and_selected_fields(
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify(result)
    except Exception as e:
        current_app.logger.error(f"Error in mailbox_campos_json: {e}")
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.post("/<mailbox_id>/campos/toggle")
def mailbox_campos_toggle(mailbox_id: str):
    """
    Toggle a field's active state.

    Handles both default fields (default_extracted_fields table) and
    custom fields (custom_extracted_fields table).

    Mandatory fields cannot be toggled (will return error).
    """
    owner_id, processor_id = _ctx(mailbox_id)
    payload = request.get_json(silent=True) or {}
    group = payload.get("group")
    field = payload.get("field")
    desired = payload.get("enabled")

    # Normalize field name
    if isinstance(field, str):
        if (group or "").strip().lower() == "items":
            lowered = field.strip().lower()
            if lowered == "discount":
                field = "discount_rate"

    try:
        # Use the unified toggle function that handles both default and custom fields
        enabled = db_service.toggle_field_active(
            group,
            field,
            _coerce_bool(desired),
            owner_id=owner_id,
            processor_id=processor_id,
        )

        # Get updated states from both tables
        result = db_service.get_available_and_selected_fields(
            owner_id=owner_id,
            processor_id=processor_id,
        )

        return jsonify({
            "ok": True,
            "group": group,
            "field": field,
            "enabled": enabled,
            "states": result.get("states", {}),
        })
    except ValueError as err:
        return jsonify({"ok": False, "error": str(err)}), 400
    except RuntimeError as err:
        return jsonify({"ok": False, "error": str(err)}), 400
    except Exception as err:
        current_app.logger.error(f"Toggle field error: {err}")
        return jsonify({"ok": False, "error": "unexpected_error", "detail": str(err)}), 500

