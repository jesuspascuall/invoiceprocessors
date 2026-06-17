"""
Microsoft Dynamics 365 Business Central Integration.

This package provides:
- OAuth authentication with Azure AD (MSAL)
- Vendor synchronization (BC -> App contacts)
- Invoice export (App invoices -> BC Purchase Invoices)
- Custom field mapping between systems
"""

from .config import (
    create_dynamics_config,
    delete_dynamics_config,
    get_all_enabled_configs,
    get_config_by_subscription_id,
    get_dynamics_config,
    get_dynamics_config_by_processor,
    get_expiring_webhook_subscriptions,
    update_dynamics_config,
    update_last_sync_time,
    update_webhook_subscription,
)
from .crypto import (
    decrypt_token,
    encrypt_token,
    generate_encryption_key,
    is_encryption_configured,
)
from .oauth import (
    acquire_token_by_code,
    build_auth_url,
    get_connection_status,
    get_valid_access_token,
    is_connected,
    refresh_access_token,
    revoke_tokens,
    validate_oauth_state,
)
from .api_client import (
    DynamicsAPIClient,
    DynamicsAPIError,
    DynamicsAuthError,
    DynamicsNotFoundError,
    DynamicsRateLimitError,
)
from .vendor_sync import (
    create_contact_from_vendor,
    get_all_vendor_mappings,
    get_vendor_mapping,
    get_vendor_mapping_by_contact,
    mark_vendor_deleted,
    reconcile_vendors,
    sync_all_vendors,
    sync_single_vendor,
    update_contact_from_vendor,
)
from .invoice_export import (
    create_export_record,
    export_invoice_to_dynamics,
    get_export_status,
    get_pending_exports,
)
from .field_discovery import (
    fetch_available_fields,
    get_available_fields,
    get_custom_fields_only,
    get_field_stats,
)
from .field_mapping import (
    create_field_mapping,
    delete_field_mapping,
    get_field_mapping,
    get_field_mappings,
    get_mapped_fields_for_export,
    get_source_fields,
    update_field_mapping,
    validate_mapping,
)

__all__ = [
    # Config
    "create_dynamics_config",
    "delete_dynamics_config",
    "get_all_enabled_configs",
    "get_config_by_subscription_id",
    "get_dynamics_config",
    "get_dynamics_config_by_processor",
    "get_expiring_webhook_subscriptions",
    "update_dynamics_config",
    "update_last_sync_time",
    "update_webhook_subscription",
    # Crypto
    "decrypt_token",
    "encrypt_token",
    "generate_encryption_key",
    "is_encryption_configured",
    # OAuth
    "acquire_token_by_code",
    "build_auth_url",
    "get_connection_status",
    "get_valid_access_token",
    "is_connected",
    "refresh_access_token",
    "revoke_tokens",
    "validate_oauth_state",
    # API Client
    "DynamicsAPIClient",
    "DynamicsAPIError",
    "DynamicsAuthError",
    "DynamicsNotFoundError",
    "DynamicsRateLimitError",
    # Vendor Sync
    "create_contact_from_vendor",
    "get_all_vendor_mappings",
    "get_vendor_mapping",
    "get_vendor_mapping_by_contact",
    "mark_vendor_deleted",
    "reconcile_vendors",
    "sync_all_vendors",
    "sync_single_vendor",
    "update_contact_from_vendor",
    # Invoice Export
    "create_export_record",
    "export_invoice_to_dynamics",
    "get_export_status",
    "get_pending_exports",
    # Field Discovery
    "fetch_available_fields",
    "get_available_fields",
    "get_custom_fields_only",
    "get_field_stats",
    # Field Mapping
    "create_field_mapping",
    "delete_field_mapping",
    "get_field_mapping",
    "get_field_mappings",
    "get_mapped_fields_for_export",
    "get_source_fields",
    "update_field_mapping",
    "validate_mapping",
]
