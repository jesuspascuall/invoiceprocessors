"""
Blueprint for Microsoft Dynamics 365 Business Central integration.

Handles:
- OAuth authentication flow with Azure AD
- Connection management (connect, disconnect, select company)
- Feature toggles (vendor sync, invoice export)
- Sync history and status
"""

import os
import secrets
from datetime import datetime, timedelta, timezone

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app import limiter
from app.auth_utils import current_supabase_user
from app.services import dynamics
from app.services.mailboxes import get_mailbox
from app.utils.csrf import validate_csrf_token

dynamics_bp = Blueprint("dynamics", __name__)


@dynamics_bp.before_request
def enforce_auth_and_csrf():
    """Require an authenticated user and validate CSRF for mutations.

    Every route here (including the OAuth callback, which carries the
    sb-access-token cookie on the top-level redirect) needs a logged-in
    user; otherwise owner_id would be None and, since the backend uses the
    service-role key, any tenant's Dynamics config could be read/modified.
    """
    current_supabase_user(force=True)
    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        token = request.headers.get("X-CSRF-Token")
        if not validate_csrf_token(token):
            return jsonify({"error": "Invalid CSRF token"}), 403
    return None


def _get_mailbox_or_404(mailbox_id: str):
    """Get mailbox/processor or abort with 404."""
    mailbox = get_mailbox(mailbox_id)
    if not mailbox or not mailbox.get("id"):
        abort(404)
    return mailbox


def _get_owner_processor(mailbox_id: str):
    """Get owner_id and processor_id from mailbox."""
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id = mailbox.get("owner_id") or getattr(g, "supabase_owner_id", None)
    return owner_id, mailbox_id


# =============================================================================
# Main Integration Page
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics", methods=["GET"])
def dynamics_index(mailbox_id: str):
    """
    Main Dynamics integration page.

    Shows connection status, feature toggles, and sync history.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Get connection status
    status = dynamics.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    # Get sync history (last 10 entries)
    sync_history = _get_sync_history(processor_id, owner_id, limit=10)

    return render_template(
        "integrations/dynamics.html",
        mailbox=mailbox,
        current_processor=mailbox,
        status=status,
        sync_history=sync_history,
    )


# =============================================================================
# OAuth Flow
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/connect", methods=["GET"])
def dynamics_connect(mailbox_id: str):
    """
    Initiate OAuth flow to connect to Dynamics 365.

    Redirects user to Microsoft login page.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    try:
        auth_url, state = dynamics.build_auth_url(
            processor_id=processor_id,
            owner_id=owner_id,
        )
        return redirect(auth_url)

    except Exception as e:
        current_app.logger.error(f"Failed to build auth URL: {e}")
        flash("Error al conectar con Microsoft. Verifica la configuración.", "error")
        return redirect(url_for("dynamics.dynamics_index", mailbox_id=mailbox_id))


@dynamics_bp.route("/integrations/dynamics/callback", methods=["GET"])
def dynamics_callback():
    """
    OAuth callback from Azure AD (fixed URL for all processors).

    Extracts processor_id from state parameter and exchanges
    authorization code for tokens.
    """
    # Check for errors from Azure AD
    error = request.args.get("error")
    state = request.args.get("state")

    # Validate state and extract processor_id
    processor_id = dynamics.validate_oauth_state(state) if state else None

    if error:
        error_desc = request.args.get("error_description", error)
        current_app.logger.error(f"OAuth error: {error_desc}")

        if processor_id:
            flash(f"Error de autenticación: {error_desc}", "error")
            return redirect(url_for("dynamics.dynamics_index", mailbox_id=processor_id))
        else:
            # Can't determine processor, redirect to home
            flash(f"Error de autenticación: {error_desc}", "error")
            return redirect(url_for("home.index"))

    if not processor_id:
        current_app.logger.warning("Invalid OAuth state - could not extract processor_id")
        flash("Error de seguridad: estado inválido. Intenta de nuevo.", "error")
        return redirect(url_for("home.index"))

    # Get owner_id from the mailbox
    mailbox = get_mailbox(processor_id)
    if not mailbox:
        current_app.logger.error(f"Mailbox not found for processor {processor_id}")
        flash("Procesador no encontrado.", "error")
        return redirect(url_for("home.index"))

    owner_id = mailbox.get("owner_id") or getattr(g, "supabase_owner_id", None)

    # Get authorization code
    code = request.args.get("code")
    if not code:
        flash("No se recibió código de autorización.", "error")
        return redirect(url_for("dynamics.dynamics_index", mailbox_id=processor_id))

    try:
        # Exchange code for tokens
        dynamics.acquire_token_by_code(
            processor_id=processor_id,
            owner_id=owner_id,
            authorization_code=code,
        )

        flash("Conexión exitosa con Microsoft Dynamics 365.", "success")

        # Redirect to company selection
        return redirect(
            url_for("dynamics.dynamics_select_company_page", mailbox_id=processor_id)
        )

    except Exception as e:
        current_app.logger.error(f"Token acquisition failed: {e}")
        flash("Error al obtener tokens. Intenta de nuevo.", "error")
        return redirect(url_for("dynamics.dynamics_index", mailbox_id=processor_id))


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/disconnect", methods=["POST"])
@limiter.limit("10 per minute")
def dynamics_disconnect(mailbox_id: str):
    """
    Disconnect from Dynamics 365.

    Revokes tokens and clears configuration.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    try:
        success = dynamics.revoke_tokens(
            processor_id=processor_id,
            owner_id=owner_id,
        )

        if success:
            flash("Desconectado de Microsoft Dynamics 365.", "success")
        else:
            flash("Error al desconectar.", "error")

    except Exception as e:
        current_app.logger.error(f"Disconnect failed: {e}")
        flash("Error al desconectar.", "error")

    if request.headers.get("Accept") == "application/json":
        return jsonify({"success": success})

    return redirect(url_for("dynamics.dynamics_index", mailbox_id=mailbox_id))


# =============================================================================
# Company Selection
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/select-company", methods=["GET"])
def dynamics_select_company_page(mailbox_id: str):
    """
    Page to select Business Central company after OAuth.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Check if connected
    if not dynamics.is_connected(processor_id=processor_id, owner_id=owner_id):
        flash("Primero debes conectar con Microsoft Dynamics 365.", "warning")
        return redirect(url_for("dynamics.dynamics_index", mailbox_id=mailbox_id))

    # Get list of companies from BC
    try:
        with dynamics.DynamicsAPIClient(processor_id, owner_id) as client:
            companies = client.list_companies()
    except Exception as e:
        current_app.logger.error(f"Failed to get companies: {e}")
        companies = []

    return render_template(
        "integrations/dynamics_select_company.html",
        mailbox=mailbox,
        current_processor=mailbox,
        companies=companies,
    )


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/select-company", methods=["POST"])
@limiter.limit("10 per minute")
def dynamics_select_company(mailbox_id: str):
    """
    Save selected Business Central company and create webhook subscription.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    data = request.get_json() or request.form

    company_id = data.get("company_id")
    company_name = data.get("company_name")
    environment = data.get("environment", "Production")

    if not company_id:
        if request.is_json:
            return jsonify({"error": "company_id is required"}), 400
        flash("Selecciona una empresa.", "error")
        return redirect(
            url_for("dynamics.dynamics_select_company_page", mailbox_id=mailbox_id)
        )

    try:
        # Save company configuration
        dynamics.update_dynamics_config(
            processor_id=processor_id,
            owner_id=owner_id,
            company_id=company_id,
            company_name=company_name,
            environment_name=environment,
            enabled=True,
        )

        # Create webhook subscription for vendor changes
        _create_vendor_webhook_subscription(processor_id, owner_id, company_id)

        if request.is_json:
            return jsonify({"success": True})

        flash(f"Empresa '{company_name}' seleccionada.", "success")
        return redirect(url_for("dynamics.dynamics_index", mailbox_id=mailbox_id))

    except Exception as e:
        current_app.logger.error(f"Failed to select company: {e}")
        if request.is_json:
            return jsonify({"error": str(e)}), 500
        flash("Error al guardar la empresa.", "error")
        return redirect(
            url_for("dynamics.dynamics_select_company_page", mailbox_id=mailbox_id)
        )


# =============================================================================
# Feature Toggles
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/enable", methods=["POST"])
@limiter.limit("20 per minute")
def dynamics_toggle_features(mailbox_id: str):
    """
    Enable/disable Dynamics features (vendor sync, invoice export).
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    data = request.get_json() or {}

    updates = {}

    if "enabled" in data:
        updates["enabled"] = bool(data["enabled"])

    if "vendor_sync_enabled" in data:
        updates["vendor_sync_enabled"] = bool(data["vendor_sync_enabled"])

    if "invoice_export_enabled" in data:
        updates["invoice_export_enabled"] = bool(data["invoice_export_enabled"])

    if not updates:
        return jsonify({"error": "No updates provided"}), 400

    try:
        config = dynamics.update_dynamics_config(
            processor_id=processor_id,
            owner_id=owner_id,
            **updates,
        )

        if config:
            return jsonify({
                "success": True,
                "enabled": config.get("enabled"),
                "vendor_sync_enabled": config.get("vendor_sync_enabled"),
                "invoice_export_enabled": config.get("invoice_export_enabled"),
            })
        else:
            return jsonify({"error": "Configuration not found"}), 404

    except Exception as e:
        current_app.logger.error(f"Failed to toggle features: {e}")
        return jsonify({"error": str(e)}), 500


# =============================================================================
# Manual Sync
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/sync", methods=["POST"])
@limiter.limit("5 per minute")
def dynamics_sync_manual(mailbox_id: str):
    """
    Trigger manual vendor synchronization.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Check if connected and enabled
    status = dynamics.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    if not status.get("connected"):
        return jsonify({"error": "Not connected to Dynamics 365"}), 400

    if not status.get("vendor_sync_enabled"):
        return jsonify({"error": "Vendor sync is not enabled"}), 400

    # Queue sync task via Celery
    try:
        from app.services.dynamics.tasks import process_vendor_sync
        task = process_vendor_sync.delay(processor_id, owner_id)
        return jsonify({
            "success": True,
            "message": "Sync initiated",
            "task_id": task.id,
        })
    except Exception as e:
        current_app.logger.error(f"Failed to queue sync task: {e}")
        # Fallback to synchronous sync
        try:
            result = dynamics.sync_all_vendors(processor_id, owner_id)
            return jsonify({
                "success": True,
                "message": "Sync completed",
                "result": result,
            })
        except Exception as sync_error:
            return jsonify({"error": str(sync_error)}), 500


# =============================================================================
# Sync History
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/history", methods=["GET"])
def dynamics_history(mailbox_id: str):
    """
    Get sync history for the processor.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Get sync history
    history = _get_sync_history(processor_id, owner_id, limit=50)

    if request.headers.get("Accept") == "application/json":
        return jsonify({"history": history})

    # Return partial for HTMX if requested
    if request.headers.get("HX-Request"):
        return render_template(
            "integrations/partials/dynamics_history.html",
            history=history,
        )

    # Full page
    mailbox = _get_mailbox_or_404(mailbox_id)
    return render_template(
        "integrations/dynamics_history.html",
        mailbox=mailbox,
        current_processor=mailbox,
        history=history,
    )


# =============================================================================
# Status API (for AJAX polling)
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/status", methods=["GET"])
def dynamics_status_json(mailbox_id: str):
    """
    Get current connection status as JSON.

    Used for AJAX status updates.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    status = dynamics.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    return jsonify(status)


# =============================================================================
# Field Mapping
# =============================================================================


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/field-mapping", methods=["GET"])
def dynamics_field_mapping(mailbox_id: str):
    """
    Field mapping configuration page.

    Allows users to map custom fields from invoices to BC fields.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Check if connected
    status = dynamics.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    if not status.get("connected"):
        flash("Connect to Dynamics 365 first to configure field mapping.", "warning")
        return redirect(url_for("dynamics.dynamics_index", mailbox_id=mailbox_id))

    # Get available BC fields
    try:
        bc_fields = dynamics.get_available_fields(processor_id, owner_id)
    except Exception:
        bc_fields = []

    # Get field stats
    try:
        field_stats = dynamics.get_field_stats(processor_id, owner_id)
    except Exception:
        field_stats = {"total": 0, "custom": 0, "last_fetched_at": None}

    # Get current mappings
    mappings = dynamics.get_field_mappings(
        processor_id, owner_id, enabled_only=False
    )

    # Get available source fields from custom fields config
    source_fields = {
        "invoice": dynamics.get_source_fields(processor_id, owner_id, "invoice"),
        "invoice_item": dynamics.get_source_fields(processor_id, owner_id, "invoice_item"),
    }

    return render_template(
        "integrations/dynamics_field_mapping.html",
        mailbox=mailbox,
        current_processor=mailbox,
        bc_fields=bc_fields,
        field_stats=field_stats,
        mappings=mappings,
        source_fields=source_fields,
    )


@dynamics_bp.route("/mailbox/<mailbox_id>/integrations/dynamics/field-mapping", methods=["POST"])
@limiter.limit("30 per minute")
def dynamics_create_mapping(mailbox_id: str):
    """
    Create a new field mapping.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)
    data = request.get_json() or {}

    required = ["source_entity", "source_field", "target_entity", "target_field"]
    for field in required:
        if not data.get(field):
            return jsonify({"error": f"Missing required field: {field}"}), 400

    # Validate mapping
    validation = dynamics.validate_mapping(
        processor_id, owner_id,
        source_entity=data["source_entity"],
        source_field=data["source_field"],
        target_entity=data["target_entity"],
        target_field=data["target_field"],
    )

    if not validation.get("valid"):
        return jsonify({"error": validation.get("error")}), 400

    try:
        mapping = dynamics.create_field_mapping(
            processor_id=processor_id,
            owner_id=owner_id,
            source_entity=data["source_entity"],
            source_field=data["source_field"],
            target_entity=data["target_entity"],
            target_field=data["target_field"],
            transform_type=data.get("transform_type"),
            transform_config=data.get("transform_config"),
        )

        return jsonify({"success": True, "mapping": mapping})

    except Exception as e:
        current_app.logger.error(f"Failed to create mapping: {e}")
        return jsonify({"error": str(e)}), 500


@dynamics_bp.route(
    "/mailbox/<mailbox_id>/integrations/dynamics/field-mapping/<mapping_id>",
    methods=["PATCH"]
)
@limiter.limit("30 per minute")
def dynamics_update_mapping(mailbox_id: str, mapping_id: str):
    """
    Update a field mapping.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)
    data = request.get_json() or {}

    try:
        mapping = dynamics.update_field_mapping(
            mapping_id=mapping_id,
            processor_id=processor_id,
            owner_id=owner_id,
            updates=data,
        )

        return jsonify({"success": True, "mapping": mapping})

    except Exception as e:
        current_app.logger.error(f"Failed to update mapping: {e}")
        return jsonify({"error": str(e)}), 500


@dynamics_bp.route(
    "/mailbox/<mailbox_id>/integrations/dynamics/field-mapping/<mapping_id>",
    methods=["DELETE"]
)
@limiter.limit("30 per minute")
def dynamics_delete_mapping(mailbox_id: str, mapping_id: str):
    """
    Delete a field mapping.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    try:
        dynamics.delete_field_mapping(
            mapping_id=mapping_id,
            processor_id=processor_id,
            owner_id=owner_id,
        )

        return jsonify({"success": True})

    except Exception as e:
        current_app.logger.error(f"Failed to delete mapping: {e}")
        return jsonify({"error": str(e)}), 500


@dynamics_bp.route(
    "/mailbox/<mailbox_id>/integrations/dynamics/refresh-fields",
    methods=["POST"]
)
@limiter.limit("5 per minute")
def dynamics_refresh_fields(mailbox_id: str):
    """
    Refresh available BC fields from $metadata.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Check if connected
    status = dynamics.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    if not status.get("connected"):
        return jsonify({"error": "Not connected to Dynamics 365"}), 400

    try:
        fields = dynamics.fetch_available_fields(
            processor_id=processor_id,
            owner_id=owner_id,
            force_refresh=True,
        )

        stats = dynamics.get_field_stats(processor_id, owner_id)

        return jsonify({
            "success": True,
            "stats": stats,
            "fields_count": sum(len(f) for f in fields.values()),
        })

    except Exception as e:
        current_app.logger.error(f"Failed to refresh fields: {e}")
        return jsonify({"error": str(e)}), 500


# =============================================================================
# Helper Functions
# =============================================================================


def _create_vendor_webhook_subscription(
    processor_id: str,
    owner_id: str,
    company_id: str,
) -> None:
    """
    Create a webhook subscription for vendor changes in Business Central.

    This is called after company selection to enable real-time vendor sync.
    If subscription creation fails, it logs the error but doesn't fail the
    company selection (subscription can be created later via the renewal task).

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        company_id: BC Company UUID.
    """
    try:
        # Generate secure client_state for webhook validation
        client_state = secrets.token_urlsafe(32)

        # Build the notification URL (must be HTTPS in production)
        app_url = os.environ.get("APP_URL", "").rstrip("/")
        if not app_url:
            current_app.logger.warning(
                "APP_URL not configured, skipping webhook subscription"
            )
            return

        notification_url = f"{app_url}/api/webhooks/dynamics/vendor"

        # Create subscription in Business Central
        with dynamics.DynamicsAPIClient(processor_id, owner_id) as client:
            subscription = client.create_subscription(
                company_id=company_id,
                resource="vendors",
                notification_url=notification_url,
                client_state=client_state,
                expiration_days=2,  # BC max is 3 days
            )

        # Save subscription details to database
        subscription_id = subscription.get("subscriptionId") or subscription.get("id")
        expires_at_str = subscription.get("expirationDateTime")

        if subscription_id and expires_at_str:
            # Parse expiration datetime
            expires_at = datetime.fromisoformat(
                expires_at_str.replace("Z", "+00:00")
            )

            dynamics.update_webhook_subscription(
                processor_id=processor_id,
                subscription_id=subscription_id,
                client_state=client_state,
                expires_at=expires_at,
            )

            current_app.logger.info(
                f"Created webhook subscription {subscription_id} for processor {processor_id}"
            )
        else:
            current_app.logger.warning(
                f"Webhook subscription created but missing ID or expiration: {subscription}"
            )

    except dynamics.DynamicsAPIError as e:
        # Log but don't fail company selection - subscription can be created later
        current_app.logger.error(
            f"Failed to create webhook subscription for {processor_id}: {e}"
        )
    except Exception as e:
        current_app.logger.error(
            f"Unexpected error creating webhook subscription for {processor_id}: {e}"
        )


def _get_sync_history(processor_id: str, owner_id: str, limit: int = 10):
    """
    Get sync history from dynamics_sync_history table.

    Returns list of history records ordered by started_at desc.
    """
    from app.services.db import supabase_client

    try:
        supabase = supabase_client()
        result = supabase.table("dynamics_sync_history").select(
            "id, sync_type, status, items_processed, items_succeeded, "
            "items_failed, error_message, started_at, completed_at"
        ).eq(
            "processor_id", processor_id
        ).eq(
            "owner_id", owner_id
        ).order(
            "started_at", desc=True
        ).limit(limit).execute()

        history = result.data or []

        # Calculate duration for each entry
        from datetime import datetime

        for item in history:
            if item.get("started_at") and item.get("completed_at"):
                try:
                    start = datetime.fromisoformat(
                        item["started_at"].replace("Z", "+00:00")
                    )
                    end = datetime.fromisoformat(
                        item["completed_at"].replace("Z", "+00:00")
                    )
                    delta = end - start
                    seconds = delta.total_seconds()
                    if seconds < 60:
                        item["duration"] = f"{int(seconds)}s"
                    else:
                        minutes = int(seconds // 60)
                        secs = int(seconds % 60)
                        item["duration"] = f"{minutes}m {secs}s"
                except (ValueError, TypeError):
                    item["duration"] = "-"
            else:
                item["duration"] = "-"

            # Format dates for display
            if item.get("started_at"):
                try:
                    dt = datetime.fromisoformat(
                        item["started_at"].replace("Z", "+00:00")
                    )
                    item["started_at"] = dt.strftime("%d/%m/%Y %H:%M")
                except (ValueError, TypeError):
                    pass

        return history

    except Exception as e:
        current_app.logger.error(f"Failed to get sync history: {e}")
        return []
