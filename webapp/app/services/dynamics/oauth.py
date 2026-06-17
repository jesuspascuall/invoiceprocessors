"""
OAuth 2.0 authentication for Microsoft Dynamics 365 Business Central.

Uses MSAL (Microsoft Authentication Library) for delegated authentication
with Azure AD. Tokens are encrypted before storage.
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import msal
from flask import session

from .config import (
    create_dynamics_config,
    get_dynamics_config,
    update_dynamics_config,
)

logger = logging.getLogger(__name__)

# OAuth scopes for Business Central API
BC_SCOPES = ["https://api.businesscentral.dynamics.com/.default"]


def _sanitize_oauth_error(error_desc: str) -> str:
    """
    Sanitize OAuth error messages for logging.

    Removes potentially sensitive information like:
    - Correlation IDs that could be used for tracking
    - Tenant-specific information
    - Token hints or partial tokens
    - User identifiers

    Args:
        error_desc: Raw error description from Azure AD.

    Returns:
        Sanitized error message safe for logging.
    """
    if not error_desc:
        return "Unknown error"

    # List of sensitive patterns to redact
    sensitive_patterns = [
        (r"Correlation ID: [a-f0-9-]+", "Correlation ID: [REDACTED]"),
        (r"Trace ID: [a-f0-9-]+", "Trace ID: [REDACTED]"),
        (r"token_hint=[^\s&]+", "token_hint=[REDACTED]"),
        (r"client_id=[a-f0-9-]+", "client_id=[REDACTED]"),
        (r"tenant[_-]?id[=:]\s*[a-f0-9-]+", "tenant_id=[REDACTED]"),
        (r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", "[EMAIL_REDACTED]"),
    ]

    import re
    sanitized = str(error_desc)
    for pattern, replacement in sensitive_patterns:
        sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)

    # Truncate very long messages
    max_length = 200
    if len(sanitized) > max_length:
        sanitized = sanitized[:max_length] + "... [truncated]"

    return sanitized

# Token refresh margin (refresh if expires in less than this)
TOKEN_REFRESH_MARGIN = timedelta(minutes=5)

# Session keys for OAuth state
SESSION_KEY_OAUTH_STATE = "dynamics_oauth_state_{processor_id}"
SESSION_KEY_OAUTH_NONCE = "dynamics_oauth_nonce_{processor_id}"


def _get_client_id() -> str:
    """Get Azure AD client ID from environment."""
    client_id = os.getenv("AZURE_AD_CLIENT_ID", "").strip()
    if not client_id:
        raise RuntimeError("AZURE_AD_CLIENT_ID not configured")
    return client_id


def _get_client_secret() -> str:
    """Get Azure AD client secret from environment."""
    secret = os.getenv("AZURE_AD_CLIENT_SECRET", "").strip()
    if not secret:
        raise RuntimeError("AZURE_AD_CLIENT_SECRET not configured")
    return secret


def _get_tenant_id() -> str:
    """Get Azure AD tenant ID from environment."""
    # Use 'common' for multi-tenant apps, or specific tenant ID
    return os.getenv("AZURE_AD_TENANT_ID", "common").strip()


def _get_redirect_uri() -> str:
    """
    Get OAuth redirect URI (fixed, not processor-specific).

    The redirect URI must be registered in Azure AD app registration.
    Uses a single callback endpoint for all processors.
    """
    redirect_uri = os.getenv("BC_OAUTH_REDIRECT_URI", "").strip()
    if not redirect_uri:
        raise RuntimeError("BC_OAUTH_REDIRECT_URI not configured")

    return redirect_uri


def _get_authority() -> str:
    """Get Azure AD authority URL."""
    tenant = _get_tenant_id()
    return f"https://login.microsoftonline.com/{tenant}"


def _get_msal_app() -> msal.ConfidentialClientApplication:
    """
    Create MSAL confidential client application.

    Returns:
        Configured MSAL application instance.
    """
    return msal.ConfidentialClientApplication(
        client_id=_get_client_id(),
        client_credential=_get_client_secret(),
        authority=_get_authority(),
    )


def generate_oauth_state(processor_id: str) -> str:
    """
    Generate and store OAuth state parameter for CSRF protection.

    The state encodes the processor_id so the callback can identify
    which processor initiated the OAuth flow (since we use a fixed
    callback URL for all processors).

    Format: {random_token}:{processor_id}

    Args:
        processor_id: Processor UUID.

    Returns:
        State token containing random value and processor_id.
    """
    random_token = secrets.token_urlsafe(32)
    state = f"{random_token}:{processor_id}"

    # Store random token in session for validation
    session_key = SESSION_KEY_OAUTH_STATE.format(processor_id=processor_id)
    session[session_key] = random_token

    return state


def validate_oauth_state(received_state: str) -> Optional[str]:
    """
    Validate OAuth state parameter and extract processor_id.

    Args:
        received_state: State received from callback (format: {token}:{processor_id}).

    Returns:
        processor_id if state is valid, None otherwise.
    """
    if not received_state or ":" not in received_state:
        return None

    try:
        random_token, processor_id = received_state.rsplit(":", 1)
    except ValueError:
        return None

    if not random_token or not processor_id:
        return None

    # Get expected token from session
    session_key = SESSION_KEY_OAUTH_STATE.format(processor_id=processor_id)
    expected = session.pop(session_key, None)

    if not expected:
        return None

    try:
        if hmac.compare_digest(str(expected), str(random_token)):
            return processor_id
    except Exception:
        pass

    return None


def build_auth_url(
    processor_id: str,
    owner_id: str,
) -> Tuple[str, str]:
    """
    Build authorization URL for OAuth flow.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        Tuple of (authorization_url, state_token).
    """
    app = _get_msal_app()
    state = generate_oauth_state(processor_id)
    redirect_uri = _get_redirect_uri()

    # Build authorization URL
    auth_url = app.get_authorization_request_url(
        scopes=BC_SCOPES,
        state=state,
        redirect_uri=redirect_uri,
    )

    return auth_url, state


def acquire_token_by_code(
    processor_id: str,
    owner_id: str,
    authorization_code: str,
) -> Dict[str, Any]:
    """
    Exchange authorization code for access/refresh tokens.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        authorization_code: Code received from OAuth callback.

    Returns:
        Token response dict with access_token, refresh_token, etc.

    Raises:
        Exception: If token acquisition fails.
    """
    app = _get_msal_app()
    redirect_uri = _get_redirect_uri()

    result = app.acquire_token_by_authorization_code(
        code=authorization_code,
        scopes=BC_SCOPES,
        redirect_uri=redirect_uri,
    )

    if "error" in result:
        error_desc = result.get("error_description", result.get("error"))
        # Sanitize error for logging (may contain sensitive info)
        logger.error(f"Token acquisition failed: {_sanitize_oauth_error(error_desc)}")
        # For user-facing exception, use generic message with error code only
        error_code = result.get("error", "unknown_error")
        raise Exception(f"OAuth error: {error_code}")

    # Extract token data
    access_token = result.get("access_token")
    refresh_token = result.get("refresh_token")
    expires_in = result.get("expires_in", 3600)

    if not access_token:
        raise Exception("No access token in response")

    # Calculate expiration time
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

    # Extract tenant from id_token claims if available
    tenant_id = None
    id_token_claims = result.get("id_token_claims", {})
    if id_token_claims:
        tenant_id = id_token_claims.get("tid")

    # Store tokens in config
    config = get_dynamics_config(processor_id=processor_id, owner_id=owner_id)

    if config:
        # Update existing config
        update_dynamics_config(
            processor_id=processor_id,
            owner_id=owner_id,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=expires_at.isoformat(),
            tenant_id=tenant_id or config.get("tenant_id"),
        )
    else:
        # Create new config
        create_dynamics_config(
            processor_id=processor_id,
            owner_id=owner_id,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=expires_at.isoformat(),
            tenant_id=tenant_id,
        )

    return result


def refresh_access_token(
    processor_id: str,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
) -> Optional[str]:
    """
    Refresh access token using stored refresh token.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID (optional for service role).
        use_service_role: Use service role for DB operations.

    Returns:
        New access token or None if refresh fails.
    """
    from .config import get_dynamics_config_by_processor

    # Get current config
    if use_service_role:
        config = get_dynamics_config_by_processor(
            processor_id, use_service_role=True
        )
    else:
        config = get_dynamics_config(processor_id=processor_id, owner_id=owner_id)

    if not config:
        logger.error(f"No dynamics config found for processor {processor_id}")
        return None

    refresh_token = config.get("refresh_token")
    if not refresh_token:
        logger.error(f"No refresh token for processor {processor_id}")
        return None

    app = _get_msal_app()

    try:
        result = app.acquire_token_by_refresh_token(
            refresh_token=refresh_token,
            scopes=BC_SCOPES,
        )

        if "error" in result:
            error_desc = result.get("error_description", result.get("error"))
            # Sanitize error for logging (may contain sensitive info)
            logger.error(f"Token refresh failed: {_sanitize_oauth_error(error_desc)}")
            return None

        access_token = result.get("access_token")
        new_refresh_token = result.get("refresh_token", refresh_token)
        expires_in = result.get("expires_in", 3600)

        if not access_token:
            return None

        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        # Update stored tokens
        update_dynamics_config(
            processor_id=processor_id,
            owner_id=owner_id,
            use_service_role=use_service_role,
            access_token=access_token,
            refresh_token=new_refresh_token,
            token_expires_at=expires_at.isoformat(),
        )

        logger.info(f"Token refreshed for processor {processor_id}")
        return access_token

    except Exception as e:
        logger.error(f"Token refresh error: {e}")
        return None


def get_valid_access_token(
    processor_id: str,
    owner_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
) -> Optional[str]:
    """
    Get a valid access token, refreshing if necessary.

    This is the main entry point for getting tokens for API calls.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID (optional for service role).
        use_service_role: Use service role for DB operations.

    Returns:
        Valid access token or None if not available.
    """
    from .config import get_dynamics_config_by_processor

    # Get current config
    if use_service_role:
        config = get_dynamics_config_by_processor(
            processor_id, use_service_role=True
        )
    else:
        config = get_dynamics_config(processor_id=processor_id, owner_id=owner_id)

    if not config:
        return None

    access_token = config.get("access_token")
    expires_at_str = config.get("token_expires_at")

    if not access_token:
        return None

    # Check if token needs refresh
    needs_refresh = False
    if expires_at_str:
        try:
            expires_at = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
            if expires_at <= datetime.now(timezone.utc) + TOKEN_REFRESH_MARGIN:
                needs_refresh = True
        except Exception:
            # If we can't parse expiration, try to refresh
            needs_refresh = True
    else:
        # No expiration set, assume it needs refresh
        needs_refresh = True

    if needs_refresh:
        new_token = refresh_access_token(
            processor_id=processor_id,
            owner_id=owner_id,
            use_service_role=use_service_role,
        )
        if new_token:
            return new_token
        # If refresh fails, try the existing token anyway
        logger.warning(f"Token refresh failed, using existing token for {processor_id}")

    return access_token


def revoke_tokens(
    processor_id: str,
    owner_id: Optional[str] = None,
) -> bool:
    """
    Revoke and clear stored tokens for a processor.

    Attempts to revoke tokens in Azure AD before clearing from database.
    Even if Azure AD revocation fails, local tokens are still cleared.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        True if tokens were cleared from database.
    """
    try:
        # Get current config to retrieve refresh token for revocation
        config = get_dynamics_config(processor_id=processor_id, owner_id=owner_id)

        if config and config.get("refresh_token"):
            # Attempt to revoke refresh token in Azure AD
            # Note: Azure AD doesn't have a direct token revocation endpoint,
            # but we can remove the token from MSAL cache and the app will
            # no longer be able to use it. For true revocation, admin must
            # revoke consent in Azure AD portal.
            try:
                app = _get_msal_app()
                # Remove account from cache if possible
                accounts = app.get_accounts()
                for account in accounts:
                    app.remove_account(account)
                logger.info(f"Cleared MSAL cache for processor {processor_id}")
            except Exception as msal_error:
                # Log but don't fail - local cleanup is more important
                logger.warning(f"MSAL cache cleanup failed (non-critical): {msal_error}")

        # Clear tokens from database (this is the critical part)
        result = update_dynamics_config(
            processor_id=processor_id,
            owner_id=owner_id,
            access_token=None,
            refresh_token=None,
            token_expires_at=None,
            enabled=False,
            vendor_sync_enabled=False,
            invoice_export_enabled=False,
            company_id=None,
            company_name=None,
            # Also clear webhook subscription to prevent orphaned subscriptions
            webhook_subscription_id=None,
            webhook_client_state=None,
            webhook_expires_at=None,
        )
        return result is not None
    except Exception as e:
        logger.error(f"Failed to revoke tokens: {e}")
        return False


def is_connected(
    processor_id: str,
    owner_id: Optional[str] = None,
) -> bool:
    """
    Check if a processor has a valid Dynamics connection.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        True if connected with valid tokens.
    """
    config = get_dynamics_config(processor_id=processor_id, owner_id=owner_id)
    if not config:
        return False

    has_token = bool(config.get("access_token"))
    has_refresh = bool(config.get("refresh_token"))

    return has_token and has_refresh


def get_connection_status(
    processor_id: str,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Get detailed connection status for a processor.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        Status dict with connection details.
    """
    config = get_dynamics_config(
        processor_id=processor_id,
        owner_id=owner_id,
        decrypt_tokens=False,  # Don't need actual tokens
    )

    if not config:
        return {
            "connected": False,
            "enabled": False,
            "company_name": None,
            "vendor_sync_enabled": False,
            "invoice_export_enabled": False,
            "last_vendor_sync_at": None,
            "total_vendors_synced": 0,
            "total_invoices_exported": 0,
        }

    has_tokens = bool(config.get("access_token")) and bool(config.get("refresh_token"))

    return {
        "connected": has_tokens,
        "enabled": config.get("enabled", False),
        "company_id": config.get("company_id"),
        "company_name": config.get("company_name"),
        "environment_name": config.get("environment_name", "Production"),
        "vendor_sync_enabled": config.get("vendor_sync_enabled", False),
        "invoice_export_enabled": config.get("invoice_export_enabled", False),
        "last_vendor_sync_at": config.get("last_vendor_sync_at"),
        "total_vendors_synced": config.get("total_vendors_synced", 0),
        "total_invoices_exported": config.get("total_invoices_exported", 0),
        "webhook_expires_at": config.get("webhook_expires_at"),
    }
