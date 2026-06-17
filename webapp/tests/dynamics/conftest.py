"""
Shared fixtures for Dynamics 365 Business Central integration tests.
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
from flask import Flask


# =============================================================================
# Sample Data Fixtures
# =============================================================================

@pytest.fixture
def sample_bc_vendor():
    """Sample vendor data as returned by BC API."""
    return {
        "id": "b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
        "number": "V00010",
        "displayName": "Proveedor Ejemplo S.L.",
        "taxRegistrationNumber": "B12345678",
        "addressLine1": "Calle Mayor 123",
        "addressLine2": "Piso 4",
        "city": "Madrid",
        "postalCode": "28001",
        "state": "Madrid",
        "country": "ES",
        "email": "contacto@proveedor.com",
        "phoneNumber": "+34 912345678",
        "lastModifiedDateTime": "2026-01-20T10:30:00Z",
    }


@pytest.fixture
def sample_bc_vendor_list(sample_bc_vendor):
    """List of sample vendors."""
    vendor2 = sample_bc_vendor.copy()
    vendor2["id"] = "c2b7f9d8-5e4a-4f3c-8b7d-2e3f4a5b6c7d"
    vendor2["number"] = "V00020"
    vendor2["displayName"] = "Otro Proveedor S.A."
    vendor2["taxRegistrationNumber"] = "A87654321"
    return [sample_bc_vendor, vendor2]


@pytest.fixture
def sample_dynamics_config():
    """Sample Dynamics configuration from database."""
    return {
        "id": "config-uuid-123",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9...",
        "refresh_token": "0.ARwA6WgJJ9X2qk...",
        "token_expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "tenant_id": "tenant-uuid-abc",
        "environment_name": "Production",
        "company_id": "company-uuid-def",
        "company_name": "Mi Empresa S.L.",
        "enabled": True,
        "vendor_sync_enabled": True,
        "invoice_export_enabled": True,
        "webhook_subscription_id": "sub-uuid-ghi",
        "webhook_client_state": "secret-state-xyz",
        "webhook_expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        "total_vendors_synced": 15,
        "total_invoices_exported": 42,
    }


@pytest.fixture
def sample_vendor_mapping():
    """Sample vendor mapping from database."""
    return {
        "id": "mapping-uuid-123",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "bc_vendor_id": "b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
        "bc_vendor_number": "V00010",
        "bc_vendor_name": "Proveedor Ejemplo S.L.",
        "bc_last_modified": "2026-01-20T10:30:00Z",
        "bc_deleted": False,
        "contact_id": 100,
        "last_synced_at": "2026-01-25T14:00:00Z",
        "sync_source": "webhook",
    }


@pytest.fixture
def sample_invoice():
    """Sample invoice from database."""
    return {
        "id": 1001,
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "invoice_number": "FAC-2026-0001",
        "issue_date": "15/01/2026",
        "due_date": "15/02/2026",
        "currency": "EUR",
        "total_amount": 1210.00,
        "net_amount": 1000.00,
        "tax_amount": 210.00,
        "contact_id": 100,
        "verified": True,
        "custom_fields": {
            "project_code": "PROJ-2026-001",
            "cost_center": "CC-MARKETING",
        },
    }


@pytest.fixture
def sample_invoice_items():
    """Sample invoice items from database."""
    return [
        {
            "id": 1,
            "invoice_id": 1001,
            "line_number": 1,
            "description": "Servicio de consultoría",
            "quantity": 10,
            "net_price": 100.00,
            "net_total": 1000.00,
            "tax_rate": 21,
            "tax_amount": 210.00,
            "gross_total": 1210.00,
        },
    ]


@pytest.fixture
def sample_export_record():
    """Sample export record from database."""
    return {
        "id": "export-uuid-123",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "invoice_id": 1001,
        "bc_purchase_invoice_id": None,
        "bc_document_number": None,
        "status": "pending",
        "error_message": None,
        "export_attempts": 0,
        "exported_at": None,
    }


@pytest.fixture
def sample_bc_purchase_invoice_response():
    """Sample response from BC after creating a purchase invoice."""
    return {
        "id": "pi-uuid-abc123",
        "number": "PI-00042",
        "vendorId": "b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
        "vendorNumber": "V00010",
        "vendorName": "Proveedor Ejemplo S.L.",
        "vendorInvoiceNumber": "FAC-2026-0001",
        "invoiceDate": "2026-01-15",
        "dueDate": "2026-02-15",
        "currencyCode": "EUR",
        "totalAmountIncludingTax": 1210.00,
        "status": "Draft",
    }


# =============================================================================
# Mock Fixtures
# =============================================================================

@pytest.fixture
def mock_supabase():
    """Mock Supabase client for database operations."""
    # Note: config.py uses _client from db_shared, not supabase_client directly
    with patch("app.services.dynamics.vendor_sync._client") as mock_client, \
         patch("app.services.dynamics.vendor_sync.supabase_client_service_role") as mock_service, \
         patch("app.services.dynamics.invoice_export.supabase_client") as mock_export, \
         patch("app.services.db_shared._client") as mock_db_client, \
         patch("app.services.dynamics.field_discovery.supabase_client") as mock_field:
        # Create a shared mock instance
        mock_instance = MagicMock()
        mock_client.return_value = mock_instance
        mock_service.return_value = mock_instance
        mock_export.return_value = mock_instance
        mock_db_client.return_value = mock_instance
        mock_field.return_value = mock_instance
        yield mock_instance


@pytest.fixture
def mock_dynamics_api_client():
    """Mock the Dynamics API client."""
    with patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_vendor, \
         patch("app.services.dynamics.invoice_export.DynamicsAPIClient") as mock_export:
        mock_client = MagicMock()
        mock_vendor.return_value.__enter__ = MagicMock(return_value=mock_client)
        mock_vendor.return_value.__exit__ = MagicMock(return_value=False)
        mock_export.return_value = mock_client
        yield mock_client


@pytest.fixture
def mock_dynamics_config(sample_dynamics_config):
    """Mock get_dynamics_config."""
    with patch("app.services.dynamics.vendor_sync.get_dynamics_config") as mock1, \
         patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock2, \
         patch("app.services.dynamics.invoice_export.get_dynamics_config") as mock3:
        mock1.return_value = sample_dynamics_config
        mock2.return_value = sample_dynamics_config
        mock3.return_value = sample_dynamics_config
        yield {
            "get_dynamics_config": mock1,
            "get_dynamics_config_by_processor": mock2,
        }


@pytest.fixture
def mock_contact_services():
    """Mock contact creation/update services."""
    with patch("app.services.dynamics.vendor_sync.create_contact_from_vendor") as mock_create, \
         patch("app.services.dynamics.vendor_sync.update_contact_from_vendor") as mock_update:
        # Return (contact_id, is_new) tuple
        mock_create.return_value = (100, True)
        mock_update.return_value = True
        yield {
            "create": mock_create,
            "update": mock_update,
        }


# =============================================================================
# Flask App Fixture for Webhook Tests
# =============================================================================

@pytest.fixture
def app():
    """Create Flask application for testing."""
    from app import create_app

    app = create_app()
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    return app


@pytest.fixture
def client(app):
    """Test client for Flask app."""
    return app.test_client()


@pytest.fixture
def mock_webhook_auth():
    """Mock authentication for webhook tests."""
    with patch("app.blueprints.mailbox.integrations.get_config_by_subscription_id") as mock:
        mock.return_value = {
            "processor_id": "proc-uuid-456",
            "owner_id": "owner-uuid-789",
            "webhook_client_state": "valid-secret-state",
            "company_id": "company-uuid-def",
        }
        yield mock
