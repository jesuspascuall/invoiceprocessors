"""
Encryption utilities for Factusol API credentials and tokens.

Uses Fernet symmetric encryption for secure storage of access tokens and passwords.
Requires FACTUSOL_TOKEN_ENCRYPTION_KEY environment variable (32-byte base64 key).
"""

from __future__ import annotations

import base64
import logging
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

_fernet: Optional[Fernet] = None


def _get_encryption_key() -> Optional[str]:
    """Get encryption key from environment."""
    return os.getenv("FACTUSOL_TOKEN_ENCRYPTION_KEY")


def _is_production() -> bool:
    """Check if running in production mode."""
    flask_env = os.getenv("FLASK_ENV", "production").lower()
    return flask_env not in ("development", "dev", "testing", "test")


def _get_fernet() -> Optional[Fernet]:
    """
    Get or create Fernet instance for encryption/decryption.

    In production, raises RuntimeError if FACTUSOL_TOKEN_ENCRYPTION_KEY is not configured.
    In development, allows fallback to plaintext storage with a warning.
    """
    global _fernet

    if _fernet is not None:
        return _fernet

    key = _get_encryption_key()
    if not key:
        if _is_production():
            raise RuntimeError(
                "FACTUSOL_TOKEN_ENCRYPTION_KEY is required in production. "
                "Generate a key with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
            )
        logger.warning(
            "FACTUSOL_TOKEN_ENCRYPTION_KEY not configured. "
            "Credentials and tokens will be stored in plaintext. "
            "This is only acceptable in development mode."
        )
        return None

    try:
        # Key should be 32 url-safe base64-encoded bytes
        key_bytes = key.encode("utf-8")

        # Validate key format
        if len(key_bytes) == 32:
            # Raw 32 bytes - encode to base64 for Fernet
            key_bytes = base64.urlsafe_b64encode(key_bytes)
        elif len(key_bytes) == 44:
            # Already base64 encoded (44 chars = 32 bytes base64)
            pass
        else:
            raise ValueError(
                f"Invalid key length: {len(key_bytes)}. "
                "Key must be 32 bytes (raw) or 44 bytes (base64)."
            )

        _fernet = Fernet(key_bytes)
        return _fernet

    except Exception as e:
        logger.error(f"Failed to initialize Fernet encryption: {e}")
        raise RuntimeError(
            "Failed to initialize token encryption. "
            "Check FACTUSOL_TOKEN_ENCRYPTION_KEY format."
        ) from e


def encrypt_token(token: str) -> str:
    """
    Encrypt a token or password for secure storage.

    Args:
        token: The plaintext value to encrypt.

    Returns:
        Base64-encoded encrypted value, or plaintext if encryption not configured.
    """
    if not token:
        return token

    fernet = _get_fernet()
    if fernet is None:
        # Fallback to plaintext (development only)
        return token

    try:
        encrypted = fernet.encrypt(token.encode("utf-8"))
        return encrypted.decode("utf-8")
    except Exception as e:
        logger.error(f"Failed to encrypt token: {e}")
        raise


def decrypt_token(encrypted_token: str) -> str:
    """
    Decrypt a token or password from storage.

    Args:
        encrypted_token: The encrypted value to decrypt.

    Returns:
        Decrypted plaintext value.

    Raises:
        InvalidToken: If decryption fails (wrong key, corrupted data, etc.)
    """
    if not encrypted_token:
        return encrypted_token

    fernet = _get_fernet()
    if fernet is None:
        # Assume plaintext if encryption not configured
        return encrypted_token

    try:
        decrypted = fernet.decrypt(encrypted_token.encode("utf-8"))
        return decrypted.decode("utf-8")
    except InvalidToken:
        # Token might be plaintext from before encryption was enabled
        logger.warning("Failed to decrypt token - may be plaintext")
        return encrypted_token
    except Exception as e:
        logger.error(f"Failed to decrypt token: {e}")
        raise


def generate_encryption_key() -> str:
    """
    Generate a new encryption key for FACTUSOL_TOKEN_ENCRYPTION_KEY.

    Returns:
        A 32-byte url-safe base64-encoded key suitable for Fernet.
    """
    return Fernet.generate_key().decode("utf-8")


def is_encryption_configured() -> bool:
    """Check if token encryption is properly configured."""
    key = _get_encryption_key()
    if not key:
        return False

    try:
        _get_fernet()
        return True
    except Exception:
        return False
