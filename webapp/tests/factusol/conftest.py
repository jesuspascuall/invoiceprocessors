"""
Shared fixtures for Factusol Cloud integration tests.

Provides sample data and mocks for testing:
- Factura export to Factusol ERP
- Proveedor synchronization
- API client interactions
- Celery tasks
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
from flask import Flask


# =============================================================================
# Sample Data Fixtures - Factusol API Responses
# =============================================================================

@pytest.fixture
def sample_factusol_proveedor():
    """Sample proveedor data as returned by Factusol API (dict format after parsing)."""
    return {
        "CODPRO": "PROV001",
        "NOFPRO": "Proveedor Ejemplo S.L.",
        "NOCPRO": "Proveedor Ejemplo",
        "CIFPRO": "B12345678",
        "DOMPRO": "Calle Mayor 123, Piso 4",
        "POBPRO": "Madrid",
        "PROPRO": "Madrid",
        "CPOPRO": "28001",
        "PAIPRO": "Espana",
        "EMAPRO": "contacto@proveedor.com",
        "TELPRO": "912345678",
    }


@pytest.fixture
def sample_factusol_proveedor_list(sample_factusol_proveedor):
    """List of sample proveedores from Factusol API."""
    proveedor2 = {
        "CODPRO": "PROV002",
        "NOFPRO": "Otro Proveedor S.A.",
        "NOCPRO": "Otro Proveedor",
        "CIFPRO": "A87654321",
        "DOMPRO": "Avenida Principal 456",
        "POBPRO": "Barcelona",
        "PROPRO": "Barcelona",
        "CPOPRO": "08001",
        "PAIPRO": "Espana",
        "EMAPRO": "info@otro-proveedor.com",
        "TELPRO": "932345678",
    }
    return [sample_factusol_proveedor, proveedor2]


@pytest.fixture
def sample_factusol_empresa():
    """Sample empresa data from Factusol API."""
    return [
        {"columna": "CODEMP", "dato": "EMP01"},
        {"columna": "NOMEMP", "dato": "Mi Empresa S.L."},
        {"columna": "CIFEMP", "dato": "B99887766"},
    ]


@pytest.fixture
def sample_factusol_api_ok_response():
    """Successful Factusol API response."""
    return {
        "resultado": "",
        "respuesta": "OK",
    }


@pytest.fixture
def sample_factusol_api_unauthorized_response():
    """Unauthorized Factusol API response."""
    return {
        "resultado": "",
        "respuesta": "Unauthorized",
    }


@pytest.fixture
def sample_factusol_api_token_response():
    """Successful authentication response with token."""
    return {
        "resultado": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.test-token",
        "respuesta": "OK",
    }


# =============================================================================
# Sample Data Fixtures - Database Records
# =============================================================================

@pytest.fixture
def sample_factusol_config():
    """Sample Factusol configuration from database."""
    return {
        "id": "config-uuid-123",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "codigo_fabricante": "FAB001",
        "api_email": "api@empresa.com",
        "api_password": "encrypted-password",
        "access_token": "encrypted-token",
        "token_obtained_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        "token_expires_at": None,  # Factusol doesn't provide expiry
        "empresa_id": "EMP01",
        "empresa_nombre": "Mi Empresa S.L.",
        "enabled": True,
        "proveedor_sync_enabled": True,
        "factura_export_enabled": True,
        "last_proveedor_sync_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
        "last_factura_export_at": None,
        "total_proveedores_synced": 5,
        "total_facturas_exported": 0,
    }


@pytest.fixture
def sample_proveedor_mapping():
    """Sample proveedor mapping from database."""
    return {
        "id": "mapping-uuid-123",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "factusol_proveedor_codigo": "PROV001",
        "factusol_proveedor_nombre": "Proveedor Ejemplo S.L.",
        "contact_id": 100,
        "last_synced_at": "2026-01-25T14:00:00Z",
        "factusol_deleted": False,
    }


@pytest.fixture
def sample_invoice():
    """Sample invoice from database."""
    return {
        "id": 1001,
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "invoice_number": "FAC-2026-0001",
        "issue_date": "2026-01-15",
        "due_date": "2026-02-15",
        "currency": "EUR",
        "total": 1210.00,
        "net_total": 1000.00,
        "tax_total": 210.00,
        "contact_id": 100,
        "verified": True,
    }


@pytest.fixture
def sample_invoice_dd_mm_yyyy():
    """Sample invoice with dd/mm/yyyy date format."""
    return {
        "id": 1002,
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "invoice_number": "FAC-2026-0002",
        "issue_date": "15/01/2026",
        "due_date": "15/02/2026",
        "currency": "EUR",
        "total": 605.00,
        "net_total": 500.00,
        "tax_total": 105.00,
        "contact_id": 100,
        "verified": True,
    }


@pytest.fixture
def sample_invoice_items():
    """Sample invoice items from database."""
    return [
        {
            "id": 1,
            "invoice_id": 1001,
            "line_number": 1,
            "description": "Servicio de consultoria",
            "quantity": 10,
            "net_price": 100.00,
            "net_total": 1000.00,
            "tax_rate": 21,
            "tax_amount": 210.00,
            "gross_total": 1210.00,
        },
    ]


@pytest.fixture
def sample_invoice_multiple_items():
    """Sample invoice with multiple line items."""
    return [
        {
            "id": 1,
            "invoice_id": 1001,
            "line_number": 1,
            "description": "Producto A",
            "quantity": 5,
            "net_price": 100.00,
            "net_total": 500.00,
        },
        {
            "id": 2,
            "invoice_id": 1001,
            "line_number": 2,
            "description": "Producto B con descripcion muy larga que deberia ser truncada si supera el limite",
            "quantity": 2,
            "net_price": 250.00,
            "net_total": 500.00,
        },
        {
            "id": 3,
            "invoice_id": 1001,
            "line_number": 3,
            "description": "Servicio C",
            "quantity": 1,
            "net_price": 0.00,
            "net_total": 0.00,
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
        "factusol_factura_id": None,
        "factusol_numero_documento": None,
        "status": "pending",
        "error_message": None,
        "error_code": None,
        "export_attempts": 0,
        "last_attempt_at": None,
        "next_retry_at": None,
        "exported_at": None,
    }


@pytest.fixture
def sample_export_record_completed():
    """Sample completed export record."""
    return {
        "id": "export-uuid-456",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "invoice_id": 1001,
        "factusol_factura_id": "FAC-2026-0001",
        "factusol_numero_documento": "FAC-2026-0001",
        "status": "completed",
        "error_message": None,
        "error_code": None,
        "export_attempts": 1,
        "last_attempt_at": "2026-01-25T10:00:00Z",
        "exported_at": "2026-01-25T10:00:00Z",
    }


@pytest.fixture
def sample_export_record_failed():
    """Sample failed export record."""
    return {
        "id": "export-uuid-789",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "invoice_id": 1003,
        "factusol_factura_id": None,
        "factusol_numero_documento": None,
        "status": "failed",
        "error_code": "api_error",
        "error_message": "Connection timeout",
        "export_attempts": 2,
        "last_attempt_at": "2026-01-25T09:00:00Z",
        "exported_at": None,
    }


@pytest.fixture
def sample_sync_history():
    """Sample sync history record."""
    return {
        "id": "history-uuid-123",
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "sync_type": "manual",
        "status": "completed",
        "items_processed": 5,
        "items_succeeded": 5,
        "items_failed": 0,
        "error_message": None,
        "error_details": None,
        "started_at": "2026-01-25T14:00:00Z",
        "completed_at": "2026-01-25T14:00:05Z",
        "duration_ms": 5000,
    }


@pytest.fixture
def sample_contact():
    """Sample contact from database."""
    return {
        "id": 100,
        "processor_id": "proc-uuid-456",
        "owner_id": "owner-uuid-789",
        "name": "Proveedor Ejemplo S.L.",
        "tax_id": "B12345678",
        "address": "Calle Mayor 123, Piso 4",
        "city": "Madrid",
        "province": "Madrid",
        "postal_code": "28001",
        "country": "Espana",
        "email": "contacto@proveedor.com",
        "contact_number": "912345678",
        "verified": True,
    }


# =============================================================================
# Mock Fixtures
# =============================================================================

@pytest.fixture
def mock_supabase():
    """Mock Supabase client for database operations."""
    with patch("app.services.factusol.factura_export._client") as mock_client, \
         patch("app.services.factusol.factura_export.supabase_client_service_role") as mock_service, \
         patch("app.services.factusol.config._client") as mock_config_client, \
         patch("app.services.factusol.config.supabase_client_service_role") as mock_config_service, \
         patch("app.services.factusol.proveedor_sync._client") as mock_sync_client, \
         patch("app.services.factusol.proveedor_sync.supabase_client_service_role") as mock_sync_service:
        mock_instance = MagicMock()
        mock_client.return_value = mock_instance
        mock_service.return_value = mock_instance
        mock_config_client.return_value = mock_instance
        mock_config_service.return_value = mock_instance
        mock_sync_client.return_value = mock_instance
        mock_sync_service.return_value = mock_instance
        yield mock_instance


@pytest.fixture
def mock_factusol_api_client():
    """Mock the Factusol API client."""
    with patch("app.services.factusol.factura_export.FactusolAPIClient") as mock_class:
        mock_client = MagicMock()
        mock_class.return_value.__enter__ = MagicMock(return_value=mock_client)
        mock_class.return_value.__exit__ = MagicMock(return_value=False)
        yield mock_client


@pytest.fixture
def mock_factusol_config(sample_factusol_config):
    """Mock get_factusol_config."""
    with patch("app.services.factusol.factura_export.get_factusol_config") as mock1, \
         patch("app.services.factusol.factura_export.get_factusol_config_by_processor") as mock2, \
         patch("app.services.factusol.tasks.get_factusol_config") as mock3, \
         patch("app.services.factusol.tasks.get_all_enabled_configs") as mock4:
        mock1.return_value = sample_factusol_config
        mock2.return_value = sample_factusol_config
        mock3.return_value = sample_factusol_config
        mock4.return_value = [sample_factusol_config]
        yield {
            "get_factusol_config": mock1,
            "get_factusol_config_by_processor": mock2,
            "get_all_enabled_configs": mock4,
        }


@pytest.fixture
def mock_proveedor_mapping(sample_proveedor_mapping):
    """Mock proveedor mapping retrieval."""
    with patch("app.services.factusol.factura_export.get_proveedor_mapping_by_contact") as mock:
        mock.return_value = sample_proveedor_mapping
        yield mock


@pytest.fixture
def mock_crypto():
    """Mock encryption/decryption functions."""
    with patch("app.services.factusol.crypto.encrypt_token") as mock_encrypt, \
         patch("app.services.factusol.crypto.decrypt_token") as mock_decrypt:
        mock_encrypt.side_effect = lambda x: f"encrypted:{x}"
        mock_decrypt.side_effect = lambda x: x.replace("encrypted:", "") if x.startswith("encrypted:") else x
        yield {
            "encrypt": mock_encrypt,
            "decrypt": mock_decrypt,
        }


@pytest.fixture
def mock_httpx():
    """Mock httpx for API calls."""
    with patch("app.services.factusol.api_client.httpx.Client") as mock_class:
        mock_client = MagicMock()
        mock_class.return_value.__enter__ = MagicMock(return_value=mock_client)
        mock_class.return_value.__exit__ = MagicMock(return_value=False)
        yield mock_client


# =============================================================================
# Flask App Fixture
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
