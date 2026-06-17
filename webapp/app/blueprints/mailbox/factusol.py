"""
Blueprint for Factusol Cloud integration.

Handles:
- Credential-based authentication (no OAuth)
- Connection management (connect, disconnect, select empresa)
- Feature toggles (proveedor sync, factura export)
- Sync history and status
"""

import logging
from datetime import datetime, timezone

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
from app.services import factusol
from app.services.factusol.api_client import FactusolAPIClient, FactusolAPIError
from app.services.factusol.auth import FactusolAuthError, authenticate
from app.services.mailboxes import get_mailbox
from app.utils.csrf import validate_csrf_token

logger = logging.getLogger(__name__)

factusol_bp = Blueprint("factusol", __name__)


def _is_safe_redirect_url(url: str) -> bool:
    """
    Validate that a redirect URL is safe (same host or relative).

    Prevents open redirect attacks by ensuring the URL belongs to our domain.
    """
    if not url:
        return False

    from urllib.parse import urlparse

    # Parse the referrer URL
    parsed = urlparse(url)

    # Allow relative URLs (no scheme or netloc)
    if not parsed.scheme and not parsed.netloc:
        return True

    # For absolute URLs, verify they match our host
    host = request.host
    return parsed.netloc == host or parsed.netloc.endswith(f".{host}")


@factusol_bp.before_request
def enforce_auth_and_csrf():
    """Require an authenticated user and validate CSRF for mutations.

    Without forcing authentication, owner_id would be None and, since the
    backend uses the service-role key (RLS bypassed), any tenant's Factusol
    config could be read or modified by knowing only the processor_id.

    Checks for CSRF token in:
    1. X-CSRF-Token header (for AJAX requests)
    2. csrf_token form field (for HTML form submissions)
    """
    current_supabase_user(force=True)
    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        # Try header first (AJAX requests)
        token = request.headers.get("X-CSRF-Token")

        # Fall back to form field (HTML form submissions)
        if not token:
            token = request.form.get("csrf_token")

        if not validate_csrf_token(token):
            # Return appropriate response based on request type
            if request.headers.get("Accept") == "application/json":
                return jsonify({"error": "Invalid CSRF token"}), 403
            flash("Token de seguridad inválido. Recarga la página e intenta de nuevo.", "error")
            # Validate referrer to prevent open redirect attacks
            referrer = request.referrer
            if referrer and _is_safe_redirect_url(referrer):
                return redirect(referrer)
            # Fall back to safe default URL
            return redirect(url_for("factusol.factusol_index", mailbox_id=request.view_args.get("mailbox_id", "")))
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


def _get_sync_history(processor_id: str, owner_id: str, limit: int = 10):
    """Get sync history for display."""
    from app.services.db_shared import _client

    sb = _client()
    try:
        result = (
            sb.table("factusol_sync_history")
            .select("*")
            .eq("processor_id", processor_id)
            .eq("owner_id", owner_id)
            .order("started_at", desc=True)
            .limit(limit)
            .execute()
        )
        return result.data or []
    except Exception as e:
        logger.error(f"Failed to get sync history: {e}")
        return []


# =============================================================================
# Main Integration Page
# =============================================================================


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol", methods=["GET"])
def factusol_index(mailbox_id: str):
    """
    Main Factusol integration page.

    Shows connection status, feature toggles, and sync history.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    # Get connection status
    status = factusol.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    # Get sync history (last 10 entries)
    sync_history = _get_sync_history(processor_id, owner_id, limit=10)

    return render_template(
        "integrations/factusol.html",
        mailbox=mailbox,
        current_processor=mailbox,
        status=status,
        sync_history=sync_history,
    )


# =============================================================================
# Connection Management
# =============================================================================


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/connect", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def factusol_connect(mailbox_id: str):
    """
    Connect to Factusol with credentials.

    GET: Show credentials form.
    POST: Validate credentials and store config.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    if request.method == "GET":
        return render_template(
            "integrations/factusol_connect.html",
            mailbox=mailbox,
            current_processor=mailbox,
        )

    # POST: Process credentials
    codigo_fabricante = request.form.get("codigo_fabricante", "").strip()
    api_email = request.form.get("api_email", "").strip()
    api_password = request.form.get("api_password", "").strip()

    # Validate required fields
    if not all([codigo_fabricante, api_email, api_password]):
        flash("Todos los campos son obligatorios.", "error")
        return redirect(url_for("factusol.factusol_connect", mailbox_id=mailbox_id))

    try:
        # Try to authenticate
        access_token = authenticate(codigo_fabricante, api_email, api_password)

        # Check if config exists
        existing_config = factusol.get_factusol_config(
            processor_id=processor_id,
            owner_id=owner_id,
        )

        if existing_config:
            # Update existing config
            factusol.update_factusol_config(
                processor_id=processor_id,
                owner_id=owner_id,
                codigo_fabricante=codigo_fabricante,
                api_email=api_email,
                api_password=api_password,
                access_token=access_token,
                token_obtained_at=datetime.now(timezone.utc).isoformat(),
            )
        else:
            # Create new config
            factusol.create_factusol_config(
                processor_id=processor_id,
                owner_id=owner_id,
                codigo_fabricante=codigo_fabricante,
                api_email=api_email,
                api_password=api_password,
                access_token=access_token,
                token_obtained_at=datetime.now(timezone.utc).isoformat(),
            )

        flash("Credenciales validadas correctamente.", "success")

        # Redirect to empresa selection
        return redirect(
            url_for("factusol.factusol_select_empresa", mailbox_id=mailbox_id)
        )

    except FactusolAuthError as e:
        logger.error(f"Factusol auth failed: {e}")
        # Don't expose internal error details to user
        flash("Error de autenticación. Verifica tus credenciales.", "error")
        return redirect(url_for("factusol.factusol_connect", mailbox_id=mailbox_id))

    except Exception as e:
        logger.error(f"Factusol connect failed: {e}")
        flash("Error al conectar. Verifica las credenciales.", "error")
        return redirect(url_for("factusol.factusol_connect", mailbox_id=mailbox_id))


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/select-empresa", methods=["GET", "POST"])
@limiter.limit("20 per minute")
def factusol_select_empresa(mailbox_id: str):
    """
    Select empresa (company) from Factusol.

    GET: List available empresas.
    POST: Save selected empresa.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    if request.method == "GET":
        # List empresas from Factusol
        try:
            with FactusolAPIClient(processor_id, owner_id) as client:
                empresas = client.list_empresas()

            return render_template(
                "integrations/factusol_select_empresa.html",
                mailbox=mailbox,
                current_processor=mailbox,
                empresas=empresas,
            )

        except FactusolAPIError as e:
            logger.error(f"Failed to list empresas: {e}")
            flash("Error al obtener empresas. Verifica la conexion.", "error")
            return redirect(url_for("factusol.factusol_index", mailbox_id=mailbox_id))

    # POST: Save selected empresa
    empresa_id = request.form.get("empresa_id", "").strip()
    empresa_nombre = request.form.get("empresa_nombre", "").strip()

    if not empresa_id:
        flash("Selecciona una empresa.", "error")
        return redirect(url_for("factusol.factusol_select_empresa", mailbox_id=mailbox_id))

    try:
        # Validate empresa_id exists in Factusol
        with FactusolAPIClient(processor_id, owner_id) as client:
            empresas = client.list_empresas()
            valid_ids = {str(e.get("CODEMP")) for e in empresas if e.get("CODEMP")}

            if empresa_id not in valid_ids:
                logger.warning(
                    f"Invalid empresa_id '{empresa_id}' submitted for processor {processor_id}"
                )
                flash("Empresa no válida. Selecciona una de la lista.", "error")
                return redirect(url_for("factusol.factusol_select_empresa", mailbox_id=mailbox_id))

            # Get the actual nombre from Factusol (don't trust form data)
            empresa_data = next(
                (e for e in empresas if str(e.get("CODEMP")) == empresa_id),
                None
            )
            if empresa_data:
                empresa_nombre = empresa_data.get("NOMEMP", empresa_nombre)

        factusol.update_factusol_config(
            processor_id=processor_id,
            owner_id=owner_id,
            empresa_id=empresa_id,
            empresa_nombre=empresa_nombre,
            enabled=True,
        )

        flash(f"Empresa '{empresa_nombre}' seleccionada.", "success")
        return redirect(url_for("factusol.factusol_index", mailbox_id=mailbox_id))

    except FactusolAPIError as e:
        logger.error(f"Failed to validate empresa: {e}")
        flash("Error al validar la empresa.", "error")
        return redirect(url_for("factusol.factusol_select_empresa", mailbox_id=mailbox_id))

    except Exception as e:
        logger.error(f"Failed to save empresa: {e}")
        flash("Error al guardar la empresa.", "error")
        return redirect(url_for("factusol.factusol_select_empresa", mailbox_id=mailbox_id))


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/disconnect", methods=["POST"])
@limiter.limit("10 per minute")
def factusol_disconnect(mailbox_id: str):
    """
    Disconnect from Factusol.

    Clears all stored credentials and tokens.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    try:
        success = factusol.delete_factusol_config(
            processor_id=processor_id,
            owner_id=owner_id,
        )

        if success:
            flash("Desconectado de Factusol.", "success")
        else:
            flash("Error al desconectar.", "error")

    except Exception as e:
        logger.error(f"Disconnect failed: {e}")
        flash("Error al desconectar.", "error")
        success = False

    if request.headers.get("Accept") == "application/json":
        return jsonify({"success": success})

    return redirect(url_for("factusol.factusol_index", mailbox_id=mailbox_id))


# =============================================================================
# Feature Toggles
# =============================================================================


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/enable", methods=["POST"])
@limiter.limit("30 per minute")
def factusol_enable(mailbox_id: str):
    """
    Toggle Factusol features (proveedor sync, factura export).
    """
    # Verify user has access to this mailbox (authorization check)
    _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    feature = request.form.get("feature")
    enabled = request.form.get("enabled", "false").lower() == "true"

    updates = {}
    if feature == "proveedor_sync":
        updates["proveedor_sync_enabled"] = enabled
    elif feature == "factura_export":
        updates["factura_export_enabled"] = enabled
    elif feature == "enabled":
        updates["enabled"] = enabled
    else:
        if request.headers.get("Accept") == "application/json":
            return jsonify({"error": "Unknown feature"}), 400
        flash("Caracteristica desconocida.", "error")
        return redirect(url_for("factusol.factusol_index", mailbox_id=mailbox_id))

    try:
        factusol.update_factusol_config(
            processor_id=processor_id,
            owner_id=owner_id,
            **updates,
        )

        if request.headers.get("Accept") == "application/json":
            return jsonify({"success": True, "feature": feature, "enabled": enabled})

        status_text = "activado" if enabled else "desactivado"
        flash(f"Caracteristica {status_text}.", "success")

    except Exception as e:
        logger.error(f"Failed to toggle feature: {e}")
        # Don't expose internal error details
        if request.headers.get("Accept") == "application/json":
            return jsonify({"error": "Error al cambiar configuración"}), 500
        flash("Error al cambiar configuración.", "error")

    return redirect(url_for("factusol.factusol_index", mailbox_id=mailbox_id))


# =============================================================================
# Manual Sync
# =============================================================================


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/sync", methods=["POST"])
@limiter.limit("5 per minute")
def factusol_sync(mailbox_id: str):
    """
    Trigger manual proveedor synchronization.
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    try:
        # Check if Celery is available
        from celery import current_app as celery_app

        if celery_app.control.ping():
            # Async via Celery
            from app.services.factusol.tasks import sync_proveedores_manual

            task = sync_proveedores_manual.delay(processor_id, owner_id)
            logger.info(f"Started proveedor sync task: {task.id}")

            if request.headers.get("Accept") == "application/json":
                return jsonify({
                    "success": True,
                    "message": "Sincronizacion iniciada",
                    "task_id": task.id,
                })

            flash("Sincronizacion iniciada en segundo plano.", "success")
        else:
            raise Exception("Celery not available")

    except Exception as e:
        logger.warning(f"Celery not available, running sync synchronously: {e}")

        # Fallback to synchronous
        try:
            from app.services.factusol.proveedor_sync import sync_all_proveedores

            result = sync_all_proveedores(processor_id, owner_id)

            if request.headers.get("Accept") == "application/json":
                return jsonify({"success": True, "result": result})

            flash(
                f"Sincronizacion completada: {result.get('synced', 0)} proveedores.",
                "success",
            )

        except Exception as sync_error:
            logger.error(f"Sync failed: {sync_error}")
            # Don't expose internal error details to user
            if request.headers.get("Accept") == "application/json":
                return jsonify({"error": "Error en sincronización. Consulta el historial para más detalles."}), 500
            flash("Error en sincronización. Consulta el historial para más detalles.", "error")

    return redirect(url_for("factusol.factusol_index", mailbox_id=mailbox_id))


# =============================================================================
# History & Status
# =============================================================================


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/history", methods=["GET"])
@limiter.limit("60 per minute")
def factusol_history(mailbox_id: str):
    """
    Get sync history.

    Returns JSON for AJAX, partial for HTMX, or full page.
    """
    mailbox = _get_mailbox_or_404(mailbox_id)
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    limit = request.args.get("limit", 20, type=int)
    sync_history = _get_sync_history(processor_id, owner_id, limit=limit)

    # JSON response for AJAX
    if request.headers.get("Accept") == "application/json":
        return jsonify({"history": sync_history})

    # HTMX partial
    if request.headers.get("HX-Request"):
        return render_template(
            "integrations/partials/factusol_history.html",
            sync_history=sync_history,
        )

    # Full page
    return render_template(
        "integrations/factusol_history.html",
        mailbox=mailbox,
        current_processor=mailbox,
        sync_history=sync_history,
    )


@factusol_bp.route("/mailbox/<mailbox_id>/integrations/factusol/status", methods=["GET"])
@limiter.limit("60 per minute")
def factusol_status(mailbox_id: str):
    """
    Get connection status (JSON for AJAX polling).
    """
    owner_id, processor_id = _get_owner_processor(mailbox_id)

    status = factusol.get_connection_status(
        processor_id=processor_id,
        owner_id=owner_id,
    )

    return jsonify(status)
