import pytest
from unittest.mock import MagicMock, patch
from flask import json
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
    with patch("app.blueprints.mailbox.contacts._ctx") as m:
        m.return_value = ("owner_123", "processor_456")
        yield m

@pytest.fixture
def mock_db_service():
    with patch("app.blueprints.mailbox.contacts.db_service") as m:
        yield m

@pytest.fixture
def mock_get_mailbox():
    with patch("app.blueprints.mailbox.contacts.get_mailbox") as m:
        m.return_value = {"name": "Test Mailbox"}
        yield m

@pytest.fixture
def mock_current_user():
    # Patching where it might be used in the blueprint or before_request
    with patch("app.blueprints.mailbox.current_supabase_user") as m:
        m.return_value = {"id": "user_123", "email": "test@example.com"}
        yield m

# --- Tests ---

def test_mailbox_contactos_html(client, mock_auth_ctx, mock_db_service, mock_get_mailbox, mock_current_user):
    """Test the main contacts page."""
    mock_db_service.fetch_contacts_paginated.return_value = ([], 0)
    
    response = client.get("/mailbox/mbx_123/contactos")
    
    assert response.status_code == 200
    assert b"Contacts" in response.data or b"contactos" in response.data
    mock_db_service.fetch_contacts_paginated.assert_called_once()


def test_mailbox_contactos_list_json(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test the JSON list endpoint for contacts."""
    mock_db_service.fetch_contacts_paginated.return_value = (
        [{"id": 1, "name": "Contact 1"}], 
        10
    )
    
    response = client.get("/mailbox/mbx_123/contactos/list.json?limit=10&offset=0")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert len(data["records"]) == 1
    assert data["total"] == 10
    assert data["next_offset"] == 1


def test_mailbox_contact_manual_create(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test creating a contact."""
    payload = {
        "name": "New Contact",
        "tax_id": "TAX123",
        "email": "test@example.com"
    }
    mock_db_service.insert_contact.return_value = 101
    mock_db_service.fetch_contact_by_id.return_value = {"id": 101, "name": "New Contact", "tax_id": "TAX123"}
    
    response = client.post("/mailbox/mbx_123/contactos/crear", json=payload)
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["contact"]["id"] == 101
    mock_db_service.insert_contact.assert_called_once()
    
def test_mailbox_contact_manual_create_no_name(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test creating a contact without a name checks validation."""
    payload = {
        "tax_id": "TAX123"
    }
    response = client.post("/mailbox/mbx_123/contactos/crear", json=payload)
    
    assert response.status_code == 400
    data = response.get_json()
    assert data["error"] == "name_required"

def test_mailbox_contact_update(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test updating a contact."""
    mock_db_service.update_contact.return_value = {"id": 101, "name": "Updated Name"}
    
    response = client.post("/mailbox/mbx_123/contactos/101/actualizar", json={"name": "Updated Name"})
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["contact"]["name"] == "Updated Name"
    mock_db_service.update_contact.assert_called_once()

def test_mailbox_contact_delete(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test deleting a contact."""
    mock_db_service.delete_contact.return_value = True
    
    response = client.delete("/mailbox/mbx_123/contactos/101")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["removed"] is True
    mock_db_service.delete_contact.assert_called_once()

def test_mailbox_contact_archive(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test archiving a contact."""
    mock_db_service.archive_contact.return_value = True
    
    response = client.post("/mailbox/mbx_123/contactos/101/archivar")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["archived"] is True
    mock_db_service.archive_contact.assert_called_once()

def test_mailbox_contact_unarchive(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test restoring a contact."""
    mock_db_service.unarchive_contact.return_value = True
    
    response = client.post("/mailbox/mbx_123/contactos/101/restaurar")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["restored"] is True
    mock_db_service.unarchive_contact.assert_called_once()

def test_mailbox_contact_suggestions(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test suggestions endpoint."""
    mock_db_service.search_contacts.return_value = [
        {"id": 1, "name": "Foo"},
        {"id": 2, "name": "Bar"}
    ]
    
    response = client.get("/mailbox/mbx_123/contactos/sugerencias?q=test")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert len(data["results"]) == 2
    mock_db_service.search_contacts.assert_called_with("test", limit=20, owner_id="owner_123", processor_id="processor_456")


def test_mailbox_contactos_archivados_list_json(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test list of archived contacts."""
    # Mock return list of 5 contacts
    mock_db_service.fetch_archived_contacts.return_value = [{"id": i} for i in range(5)]
    
    response = client.get("/mailbox/mbx_123/contactos/archivados/list.json?limit=5")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert len(data["records"]) == 5
    # Since we got limit items, has_more should be True
    assert data["has_more"] is True

def test_mailbox_contact_detail_json(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test contact details json."""
    mock_db_service.fetch_contact_by_id.return_value = {"id": 101, "name": "Detail Name"}
    
    response = client.get("/mailbox/mbx_123/contactos/101/detalle.json")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["contact"]["name"] == "Detail Name"

def test_mailbox_contact_detail_json_invalid_id(client, mock_auth_ctx, mock_db_service, mock_current_user):
    """Test contact details with invalid ID."""
    response = client.get("/mailbox/mbx_123/contactos/abc/detalle.json")
    
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["contact"] is None
