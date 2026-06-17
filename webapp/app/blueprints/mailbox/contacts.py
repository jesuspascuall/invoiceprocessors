from __future__ import annotations

import math
from typing import Dict, Any, List

from flask import (
    current_app,
    flash,
    jsonify,
    render_template,
    request,
)

from app.services.mailboxes import get_mailbox
from app.services import db as db_service
from app.services.db_contact import CONTACT_FIELDS

def rebuild_sellers_db(*args, **kwargs):
    pass
from app.utils import get_error_message
from . import bp, _ctx, _t

@bp.get("/<mailbox_id>/contactos")
def mailbox_contactos(mailbox_id: str):
    per_page = 50
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        contacts, total = db_service.fetch_contacts_paginated(
            per_page,
            offset=0,
            search=None,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        has_more = total > len(contacts)
    except Exception as e:
        current_app.logger.error(f"Error loading contacts: {e}", exc_info=True)
        flash(get_error_message('database_error'), "error")
        contacts = []
        has_more = False
        total = 0

    return render_template(
        "mailbox.html",
        mailbox_id=mailbox_id,
        mailbox_name=get_mailbox(mailbox_id).get("name"),
        active_tab="contactos",
        resultados=None,
        allowed=sorted(current_app.config.get("ALLOWED_EXTENSIONS", [])),
        records=contacts,
        contacts=contacts,
        contacts_total=total,
        contacts_has_more=has_more,
        contacts_page_size=per_page,
        title=_t("menu.contacts", "Contacts"),
    )

@bp.get("/<mailbox_id>/contactos/list.json")
def mailbox_contactos_list_json(mailbox_id: str):
    try:
        limit = int(request.args.get("limit", 50))
    except Exception:
        limit = 50
    if limit <= 0:
        limit = 50
    try:
        offset = int(request.args.get("offset", 0))
    except Exception:
        offset = 0
    if offset < 0:
        offset = 0
    search = (request.args.get("q") or "").strip() or None
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        contacts, total = db_service.fetch_contacts_paginated(
            limit,
            offset=offset,
            search=search,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        has_more = total > offset + len(contacts)
        next_offset = offset + len(contacts)
        return jsonify({
            "ok": True,
            "records": contacts,
            "total": total,
            "has_more": has_more,
            "next_offset": next_offset,
        })
    except Exception as e:
        current_app.logger.error(f"Error loading contacts JSON: {e}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400

@bp.post("/<mailbox_id>/contactos/crear")
def mailbox_contact_manual_create(mailbox_id: str):
    payload = request.get_json(silent=True) or {}
    owner_id, processor_id = _ctx(mailbox_id)

    # Standard contact fields
    contact_data = {}
    field_list = CONTACT_FIELDS.split(",") if isinstance(CONTACT_FIELDS, str) else CONTACT_FIELDS
    field_set = set(f.strip() for f in field_list)

    # Separate standard fields from custom fields
    custom_fields_data = {}
    for key, val in payload.items():
        key = key.strip()
        if key in field_set:
            # Standard field
            if isinstance(val, str):
                contact_data[key] = val.strip()
            elif val is not None:
                contact_data[key] = val
        elif key not in ('id', 'owner_id', 'processor_id', 'created_at', 'updated_at', 'archivado', 'verified'):
            # Potential custom field
            if val is not None:
                if isinstance(val, str):
                    custom_fields_data[key] = val.strip() if val.strip() else None
                else:
                    custom_fields_data[key] = val

    if not contact_data.get("name"):
        return jsonify({"ok": False, "error": "name_required"}), 400

    # Include custom_fields in the contact data if any
    custom_fields_data = {k: v for k, v in custom_fields_data.items() if v is not None}
    if custom_fields_data:
        contact_data["custom_fields"] = custom_fields_data

    try:
        new_contact = db_service.insert_contact(
            contact_data,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        # insert_contact returns the contact dict directly
        contact_id = new_contact.get("id") if isinstance(new_contact, dict) else new_contact
        created = db_service.fetch_contact_by_id(
            contact_id,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({"ok": True, "contact": created})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.post("/<mailbox_id>/contactos/<contact_id>/actualizar")
def mailbox_contact_update(mailbox_id: str, contact_id: str):
    payload = request.get_json(silent=True) or {}
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        cid_int = int(contact_id)
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "Invalid contact ID"}), 400

    # Standard contact fields
    update_data = {}
    field_list = CONTACT_FIELDS.split(",") if isinstance(CONTACT_FIELDS, str) else CONTACT_FIELDS
    field_set = set(f.strip() for f in field_list)

    # Separate standard fields from custom fields
    custom_fields_data = {}
    for key, val in payload.items():
        key = key.strip()
        if key in field_set:
            # Standard field
            if isinstance(val, str):
                update_data[key] = val.strip()
            else:
                update_data[key] = val
        elif key not in ('id', 'owner_id', 'processor_id', 'created_at', 'updated_at', 'archivado', 'verified'):
            # Potential custom field - store in custom_fields
            if val is not None:
                if isinstance(val, str):
                    custom_fields_data[key] = val.strip() if val.strip() else None
                else:
                    custom_fields_data[key] = val

    try:
        # Update standard fields
        updated = db_service.update_contact(
            cid_int,
            update_data,
            owner_id=owner_id,
            processor_id=processor_id,
        )

        # Update custom fields if any were provided
        if custom_fields_data:
            # Filter out None values
            custom_fields_data = {k: v for k, v in custom_fields_data.items() if v is not None}
            if custom_fields_data:
                db_service.update_contact_custom_fields(
                    cid_int,
                    custom_fields_data,
                    merge=True,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )
                # Re-fetch to get updated custom_fields
                updated = db_service.fetch_contact_by_id(
                    cid_int,
                    owner_id=owner_id,
                    processor_id=processor_id,
                )

        return jsonify({"ok": True, "contact": updated})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.delete("/<mailbox_id>/contactos/<contact_id>")
def mailbox_contact_delete(mailbox_id: str, contact_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        # Handle __CONTACT__ placeholder or non-numeric IDs gracefully
        cid_int = int(contact_id)
    except (ValueError, TypeError):
        # If it's a placeholder or invalid, return error or success depending on desired behavior.
        # Returning error 400 is safer so the frontend knows it sent garbage.
        return jsonify({"ok": False, "error": "Invalid contact ID"}), 400

    try:
        removed = db_service.delete_contact(
            cid_int,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        if removed:
            rebuild_sellers_db(owner_id=owner_id, processor_id=processor_id)
        return jsonify({"ok": True, "removed": removed})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.post("/<mailbox_id>/contactos/<contact_id>/archivar")
def mailbox_contact_archive(mailbox_id: str, contact_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        cid_int = int(contact_id)
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "Invalid contact ID"}), 400
    try:
        success = db_service.archive_contact(
            cid_int,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({"ok": True, "archived": success})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.post("/<mailbox_id>/contactos/<contact_id>/restaurar")
def mailbox_contact_unarchive(mailbox_id: str, contact_id: str):
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        cid_int = int(contact_id)
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "Invalid contact ID"}), 400

    try:
        restored = db_service.unarchive_contact(
            cid_int,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({"ok": True, "restored": restored})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@bp.get("/<mailbox_id>/contactos/sugerencias")
def mailbox_contact_suggestions(mailbox_id: str):
    """Sugerencias de contacto para dropdowns/autocompletar."""
    owner_id, processor_id = _ctx(mailbox_id)
    q = (request.args.get("q") or "").strip()
    try:
        limit = int(request.args.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    results = db_service.search_contacts(
        q,
        limit=limit,
        owner_id=owner_id,
        processor_id=processor_id,
    )
    return jsonify({"ok": True, "results": results})


@bp.get("/<mailbox_id>/contactos/archivados/list.json")
def mailbox_contactos_archivados_list_json(mailbox_id: str):
    """Listado JSON de contactos archivados."""
    try:
        limit = int(request.args.get("limit", 50))
    except Exception:
        limit = 50
    if limit <= 0:
        limit = 50
    try:
        offset = int(request.args.get("offset", 0))
    except Exception:
        offset = 0
    if offset < 0:
        offset = 0

    owner_id, processor_id = _ctx(mailbox_id)
    try:
        contacts = db_service.fetch_archived_contacts(
            limit=limit,
            offset=offset,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        # Check if there might be more
        # The fetch_archived_contacts currently returns a list, not (list, total).
        # We can guess 'has_more' if we received 'limit' items.
        has_more = len(contacts) >= limit
        return jsonify({
            "ok": True,
            "records": contacts,
            "has_more": has_more,
        })
    except Exception as e:
        current_app.logger.error(f"Error loading archived contacts JSON: {e}", exc_info=True)
        return jsonify({"ok": False, "error": get_error_message('database_error')}), 400


@bp.get("/<mailbox_id>/contactos/<contact_id>/detalle.json")
def mailbox_contact_detail_json(mailbox_id: str, contact_id: str):
    """Returns the detail of a specific contact (for the drawer/modal)."""
    owner_id, processor_id = _ctx(mailbox_id)
    try:
        try:
            cid_int = int(contact_id)
        except (ValueError, TypeError):
            # If the ID is not numeric, return an empty object or error as appropriate.
            # Here we assume that if it is not numeric it does not exist.
            return jsonify({"ok": True, "contact": None})
        
        contact = db_service.fetch_contact_by_id(
            cid_int,
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({"ok": True, "contact": contact or None})
    except Exception as e:
        current_app.logger.error(f"Error loading contact detail: {e}", exc_info=True)
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.get("/<mailbox_id>/contactos/campos.json")
def mailbox_contact_fields_json(mailbox_id: str):
    """
    Get the contact fields configuration for the contact editor drawer.

    Returns a list of field definitions including mandatory fields (name, tax_id)
    plus any active default or custom fields from the 'contact' group.

    Each field includes: key, label, type, required, autocomplete, is_mandatory,
    is_default, is_custom, description, display_order.
    """
    from app.services.db_custom_fields import get_contact_fields_for_drawer

    owner_id, processor_id = _ctx(mailbox_id)
    try:
        fields = get_contact_fields_for_drawer(
            owner_id=owner_id,
            processor_id=processor_id,
        )
        return jsonify({"ok": True, "fields": fields})
    except Exception as e:
        current_app.logger.error(f"Error loading contact fields: {e}", exc_info=True)
        return jsonify({"ok": False, "error": str(e)}), 400
