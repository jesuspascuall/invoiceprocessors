"""
Factusol Cloud integration services.

API DELSOL: https://api.sdelsol.com
"""

from .auth import authenticate, ensure_valid_token, get_connection_status
from .config import (
    create_factusol_config,
    delete_factusol_config,
    get_all_enabled_configs,
    get_factusol_config,
    get_factusol_config_by_processor,
    increment_sync_stats,
    update_factusol_config,
    update_last_sync_time,
)
from .crypto import decrypt_token, encrypt_token, generate_encryption_key

__all__ = [
    # Auth
    "authenticate",
    "ensure_valid_token",
    "get_connection_status",
    # Config CRUD
    "get_factusol_config",
    "get_factusol_config_by_processor",
    "create_factusol_config",
    "update_factusol_config",
    "delete_factusol_config",
    "get_all_enabled_configs",
    "increment_sync_stats",
    "update_last_sync_time",
    # Crypto
    "encrypt_token",
    "decrypt_token",
    "generate_encryption_key",
]
