import pytest
from unittest.mock import MagicMock, patch, ANY
from flask import url_for, current_app
import json
from app import create_app

# --- App Fixture ---

@pytest.fixture
def app():
    # Use testing config
    with patch.dict("os.environ", {
        "FLASK_ENV": "testing", 
        "APP_SECRET_KEY": "test_key_123",
        "SUPABASE_URL": "https://example.supabase.co", 
        "SUPABASE_ANON_KEY": "test_anon_key"
    }):
        with patch("app.celery_utils.celery_init_app"):
            app = create_app()
            app.config.update({
                "TESTING": True,
                "WTF_CSRF_ENABLED": False,
                "SERVER_NAME": "localhost.localdomain"
            })
            
            with app.app_context():
                yield app

# --- Mocks ---

@pytest.fixture
def mock_auth_ctx():
    with patch("app.blueprints.mailbox.documents._ctx") as m:
        m.return_value = ("owner_123", "processor_456")
        yield m

@pytest.fixture
def mock_db_service():
    with patch("app.blueprints.mailbox.documents.db_service") as m:
        yield m

@pytest.fixture
def mock_compute_validation():
    with patch("app.blueprints.mailbox.documents.compute_validation") as m:
        m.return_value = {"header": {"buyer_name": "ok"}, "items": []}
        yield m

@pytest.fixture
def mock_processing_tracker():
    with patch("app.blueprints.mailbox.documents.processing_tracker") as m:
        tracker = MagicMock()
        tracker.start.return_value = "token_123"
        tracker.snapshot.return_value = {}
        m.return_value = tracker
        yield m

@pytest.fixture
def mock_process_invoice():
    with patch("app.blueprints.mailbox.documents.process_invoice") as m:
        m.return_value = {
            "estado": "ok", 
            "codigo": "ok", 
            "invoice_id": 999, 
            "invoice_number": "INV-NEW"
        }
        yield m

@pytest.fixture
def mock_find_pdf():
    with patch("app.blueprints.mailbox.documents._find_pdf_for_invoice") as m:
        m.return_value = None
        yield m

@pytest.fixture
def mock_current_user():
    # Patching where it might be used in the blueprint or before_request
    # Assuming it's used in the generic mailbox blueprint before_request
    with patch("app.blueprints.mailbox.current_supabase_user") as m:
        m.return_value = {"id": "user_123", "email": "test@example.com"}
        yield m

# --- Tests ---

def test_mailbox_documentos_html(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test the main HTML view for documents."""
    mock_db_service.fetch_verified_invoices_paginated.return_value = ([], 0)
    with patch("app.blueprints.mailbox.documents.get_mailbox") as mock_get_mailbox:
        mock_get_mailbox.return_value = {"name": "Test Mailbox"}
        response = client.get("/mailbox/mbx_123/documentos")
        assert response.status_code == 200
        assert b"Documents" in response.data

def test_mailbox_documentos_list_json(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test the JSON list endpoint."""
    mock_db_service.fetch_verified_invoices_paginated.return_value = (
        [{"id": 1, "invoice_number": "INV-001"}], 
        10
    )
    response = client.get("/mailbox/mbx_123/documentos/list.json?limit=10&offset=0")
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert len(data["records"]) == 1
    assert data["total"] == 10
    assert data["next_offset"] == 1

def test_mailbox_document_manual_create(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test manual creation of an invoice."""
    # Setup
    payload = {
        "invoice": {"invoice_number": "INV-MANUAL", "doc_name": "Man"},
        "items": [{"desc": "Item 1", "amount": 100}]
    }
    mock_db_service.locate_invoice_id.return_value = None # No duplicate
    mock_db_service.insert_invoice.return_value = 101

    mock_db_service.fetch_invoice_by_id.return_value = {"id": 101, "invoice_number": "INV-MANUAL"}
    mock_db_service.fetch_invoice_items.return_value = [] # Return empty list, serializable
    
    # Act
    data = {"payload": json.dumps(payload)}
    response = client.post("/mailbox/mbx_123/documentos/manual", data=data)
    
    # Assert
    assert response.status_code == 200
    resp_json = response.get_json()
    assert resp_json["ok"] is True
    assert resp_json["invoice"]["id"] == 101
    mock_db_service.insert_invoice.assert_called_once()
    mock_db_service.insert_invoice_items.assert_called_once()

def test_mailbox_document_manual_create_duplicate(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test duplicate check during manual creation."""
    payload = {
        "invoice": {"invoice_number": "INV-DUP", "contact_id": 5},
    }
    mock_db_service.locate_invoice_id.return_value = 50  # Existing ID
    mock_db_service.fetch_invoice_by_id.return_value = {"id": 50, "invoice_number": "INV-DUP", "contact": {"name": "Dup"}}

    data = {"payload": json.dumps(payload)}
    response = client.post("/mailbox/mbx_123/documentos/manual", data=data)
    
    assert response.status_code == 409
    resp_json = response.get_json()
    assert resp_json["error"] == "invoice_exists"

def test_mailbox_document_detail_json(client, mock_auth_ctx, mock_db_service, mock_compute_validation, mock_current_user):
    """Test fetching invoice details."""
    mock_db_service.fetch_invoice_by_id.return_value = {
        "id": 1, "invoice_number": "INV-001", "vat": 21
    }
    mock_db_service.fetch_invoice_items.return_value = [{"id": 10, "amt": 100}]
    
    # Request with all fields including validation
    response = client.get("/mailbox/mbx_123/documentos/1/json?include=items,validation")
    assert response.status_code == 200
    data = response.get_json()
    assert "invoice" in data
    assert "items" in data
    assert "validation" in data
    assert len(data["items"]) == 1

def test_mailbox_document_detail_not_found(client, mock_auth_ctx, mock_db_service, mock_current_user):
    mock_db_service.fetch_invoice_by_id.return_value = None
    response = client.get("/mailbox/mbx_123/documentos/999/json")
    assert response.status_code == 404

def test_mailbox_document_validation_start(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test starting a validation job."""
    mock_db_service.fetch_invoice_by_id.return_value = {"id": 1, "invoice_number": "INV-001"}
    
    with patch("app.blueprints.mailbox.documents._start_validation_job") as mock_start:
        mock_start.return_value = "job_123"
        response = client.post("/mailbox/mbx_123/documentos/1/validation")
        assert response.status_code == 200
        assert response.get_json()["job_id"] == "job_123"

def test_mailbox_document_update(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test updating invoice fields."""
    mock_db_service.update_invoice.return_value = {"id": 1, "verified": True}
    
    with patch("app.blueprints.mailbox.documents.refresh_contact_embeddings_for_invoice") as mock_refresh:
        response = client.post("/mailbox/mbx_123/documentos/1/actualizar", json={"verified": True})
        assert response.status_code == 200
        assert response.get_json()["ok"] is True
        mock_db_service.update_invoice.assert_called_once()
        mock_refresh.assert_called_once()  # Called when verified is true

def test_mailbox_document_create_contact(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test creating a contact for an invoice."""

    mock_db_service.create_contact_for_invoice.return_value = (
        {"id": 1, "contact_id": 10}, 
        {"id": 10, "name": "New Contact"}
    )
    mock_db_service.fetch_invoice_items.return_value = [] # Serializable items
    mock_db_service.fetch_contact_by_id.return_value = {"id": 10, "name": "New Contact"} # Serializable contact
    
    response = client.post("/mailbox/mbx_123/documentos/1/contacto/crear", json={"name": "New"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["contact"]["id"] == 10

def test_mailbox_document_delete(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test deleting an invoice."""
    mock_db_service.delete_invoice.return_value = True
    response = client.delete("/mailbox/mbx_123/documentos/1")
    assert response.status_code == 200
    assert response.get_json()["ok"] is True

def test_mailbox_document_reprocess_success(client, 
                                          mock_auth_ctx, 
                                          mock_db_service, 
                                          mock_processing_tracker,
                                          mock_process_invoice,
                                          mock_find_pdf,
                                          mock_current_user):
    """Test reprocessing flow."""
    # Original invoice
    mock_db_service.fetch_invoice_by_id.side_effect = [
        {"id": 1, "invoice_number": "OLD", "pdf_path": "path.pdf"}, # Initial fetch
        {"id": 999, "invoice_number": "NEW"} # Refreshed after process
    ]
    mock_db_service.storage_download_invoice_pdf.return_value = b"%PDF..."
    mock_db_service.delete_invoice.return_value = True
    mock_db_service.fetch_invoice_items.return_value = [] # Serializable items
    
    # Patch the function imported in documents.py, not the original source
    with patch("app.blueprints.mailbox.documents.can_process_invoice", return_value=(True, None)):
        response = client.post("/mailbox/mbx_123/documentos/1/reprocesar")
        
        assert response.status_code == 200
        data = response.get_json()
        assert data["ok"] is True
        # Verify it tried to process
        mock_process_invoice.assert_called_once()
        # Verify it tried to delete original
        mock_db_service.delete_invoice.assert_called()

def test_mailbox_document_reprocess_not_found(client, mock_auth_ctx, mock_db_service, mock_current_user):
    mock_db_service.fetch_invoice_by_id.return_value = None
    response = client.post("/mailbox/mbx_123/documentos/1/reprocesar")
    assert response.status_code == 404

