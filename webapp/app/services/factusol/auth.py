"""
Authentication service for Factusol Cloud API (API DELSOL).

Handles Bearer token authentication via the /admin/Autenticar endpoint.
Unlike OAuth, Factusol uses direct credential submission.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx

from .config import get_factusol_config, update_factusol_config

logger = logging.getLogger(__name__)

# API Configuration
DEFAULT_BASE_URL = "https://api.sdelsol.com"
DEFAULT_TIMEOUT = 30.0


class FactusolAuthError(Exception):
    """Authentication error with Factusol API."""

    def __init__(self, message: str, response_body: Optional[Dict] = None):
        super().__init__(message)
        self.response_body = response_body


def _get_base_url() -> str:
    """Get Factusol API base URL from environment."""
    return os.getenv("FACTUSOL_API_BASE_URL", DEFAULT_BASE_URL)


def _get_timeout() -> float:
    """Get API timeout from environment."""
    try:
        return float(os.getenv("FACTUSOL_API_TIMEOUT_SECONDS", DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT


def authenticate(
    codigo_fabricante: str,
    email: str,
    password: str,
) -> str:
    """
    Authenticate with Factusol API and get Bearer token.

    Args:
        codigo_fabricante: Developer code from DELSOL registration.
        email: User email registered with DELSOL.
        password: API password configured in Factusol.

    Returns:
        Bearer token string.

    Raises:
        FactusolAuthError: If authentication fails.
    """
    url = f"{_get_base_url()}/admin/Autenticar"

    payload = {
        "codigoFabricante": codigo_fabricante,
        "email": email,
        "password": password,
    }

    try:
        with httpx.Client(timeout=_get_timeout()) as client:
            response = client.post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
            )

            data = response.json()

            # Check for successful authentication
            if data.get("respuesta") == "OK" and data.get("resultado"):
                token = data["resultado"]
                logger.info("Factusol authentication successful")
                return token

            # Handle error responses
            error_msg = data.get("respuesta", "Unknown error")
            logger.error(f"Factusol authentication failed: {error_msg}")
            raise FactusolAuthError(
                f"Authentication failed: {error_msg}",
                response_body=data,
            )

    except httpx.TimeoutException as e:
        logger.error(f"Factusol authentication timeout: {e}")
        raise FactusolAuthError("Authentication timeout") from e

    except httpx.RequestError as e:
        logger.error(f"Factusol authentication request error: {e}")
        raise FactusolAuthError(f"Request failed: {e}") from e


def ensure_valid_token(
    processor_id: str,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
) -> str:
    """
    Ensure a valid access token is available, re-authenticating if needed.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID (optional for service role).
        use_service_role: Use service role for DB operations.

    Returns:
        Valid Bearer token.

    Raises:
        FactusolAuthError: If token cannot be obtained.
    """
    from .config import get_factusol_config_by_processor

    # Get current config
    if use_service_role:
        config = get_factusol_config_by_processor(
            processor_id, use_service_role=True
        )
    else:
        config = get_factusol_config(processor_id, owner_id)

    if not config:
        raise FactusolAuthError("Factusol configuration not found")

    # Check if we have required credentials
    codigo_fabricante = config.get("codigo_fabricante")
    api_email = config.get("api_email")
    api_password = config.get("api_password")

    if not all([codigo_fabricante, api_email, api_password]):
        raise FactusolAuthError("Incomplete Factusol credentials")

    # Check if current token is still valid
    # Note: Factusol doesn't provide token expiry info, so we always try existing token first
    # and re-authenticate on 401 in api_client
    access_token = config.get("access_token")
    if access_token:
        return access_token

    # No token - authenticate
    logger.info(f"No access token, authenticating for processor {processor_id}")
    new_token = authenticate(codigo_fabricante, api_email, api_password)

    # Store new token
    update_factusol_config(
        processor_id=processor_id,
        owner_id=owner_id,
        use_service_role=use_service_role,
        access_token=new_token,
        token_obtained_at=datetime.now(timezone.utc).isoformat(),
    )

    return new_token


def refresh_token(
    processor_id: str,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
) -> str:
    """
    Force re-authentication to get a new token.

    Called when API returns 401 Unauthorized.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role for DB operations.

    Returns:
        New Bearer token.

    Raises:
        FactusolAuthError: If re-authentication fails.
    """
    from .config import get_factusol_config_by_processor

    # Get credentials
    if use_service_role:
        config = get_factusol_config_by_processor(
            processor_id, use_service_role=True
        )
    else:
        config = get_factusol_config(processor_id, owner_id)

    if not config:
        raise FactusolAuthError("Factusol configuration not found")

    codigo_fabricante = config.get("codigo_fabricante")
    api_email = config.get("api_email")
    api_password = config.get("api_password")

    if not all([codigo_fabricante, api_email, api_password]):
        raise FactusolAuthError("Incomplete Factusol credentials")

    logger.info(f"Re-authenticating for processor {processor_id}")
    new_token = authenticate(codigo_fabricante, api_email, api_password)

    # Store new token
    update_factusol_config(
        processor_id=processor_id,
        owner_id=owner_id,
        use_service_role=use_service_role,
        access_token=new_token,
        token_obtained_at=datetime.now(timezone.utc).isoformat(),
    )

    return new_token


def get_connection_status(
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Get Factusol connection status for UI display.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        Status dict with connection info.
    """
    config = get_factusol_config(
        processor_id=processor_id,
        owner_id=owner_id,
        decrypt_credentials=False,  # Don't need decrypted creds for status
    )

    if not config:
        return {
            "connected": False,
            "enabled": False,
            "empresa_nombre": None,
            "proveedor_sync_enabled": False,
            "factura_export_enabled": False,
            "last_proveedor_sync_at": None,
            "last_factura_export_at": None,
            "total_proveedores_synced": 0,
            "total_facturas_exported": 0,
        }

    # Check if we have valid credentials configured
    has_credentials = all([
        config.get("codigo_fabricante"),
        config.get("api_email"),
        config.get("api_password"),
    ])

    # Check if empresa is selected
    has_empresa = bool(config.get("empresa_id"))

    return {
        "connected": has_credentials and has_empresa,
        "has_credentials": has_credentials,
        "has_empresa": has_empresa,
        "enabled": config.get("enabled", False),
        "empresa_id": config.get("empresa_id"),
        "empresa_nombre": config.get("empresa_nombre"),
        "proveedor_sync_enabled": config.get("proveedor_sync_enabled", False),
        "factura_export_enabled": config.get("factura_export_enabled", False),
        "last_proveedor_sync_at": config.get("last_proveedor_sync_at"),
        "last_factura_export_at": config.get("last_factura_export_at"),
        "total_proveedores_synced": config.get("total_proveedores_synced", 0),
        "total_facturas_exported": config.get("total_facturas_exported", 0),
        "token_obtained_at": config.get("token_obtained_at"),
    }
