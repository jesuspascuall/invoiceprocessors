import pytest
from unittest.mock import MagicMock, patch
from flask import url_for, current_app
from app import create_app

# --- App Fixture ---

@pytest.fixture
def app():
    # Mock Redis/Celery checks inside create_app if needed, or just let it fail gracefully?
    # Better to patch things that might break in test env.
    
    # We set ENV to testing
    with patch.dict("os.environ", {
        "FLASK_ENV": "testing", 
        "APP_SECRET_KEY": "test_key_123",
        "SUPABASE_URL": "https://example.supabase.co", 
        "SUPABASE_ANON_KEY": "test_anon_key"
    }):
        # Prevent Celery init from trying real connection if possible,
        # or accepted that it might just configure config.
        # But create_app calls celery_init_app.
        with patch("app.celery_utils.celery_init_app") as mock_celery_init:
            app = create_app()
            app.config.update({
                "TESTING": True,
                "WTF_CSRF_ENABLED": False,  # Disable CSRF for easier testing
                "SERVER_NAME": "localhost.localdomain" # Required for url_for in tests sometimes
            })
            
            # Push context
            with app.app_context():
                yield app

# --- Mocks for dependencies ---

@pytest.fixture
def mock_current_user():
    # Patch where it is authenticating in the blueprint
    with patch("app.blueprints.mailbox.current_supabase_user") as m:
        m.return_value = {"id": "user_123", "email": "test@example.com"}
        yield m

@pytest.fixture
def mock_db_service():
    with patch("app.blueprints.mailbox.imports.db_service") as m:
        yield m

@pytest.fixture
def mock_processing_tracker():
    with patch("app.blueprints.mailbox.imports.processing_tracker") as m:
        # Mock the tracker instance and its snapshot method
        tracker_instance = MagicMock()
        tracker_instance.snapshot.return_value = {
            "processing_count": 5,
            "error_count": 2,
            "processing": [],
            "errors": []
        }
        m.return_value = tracker_instance
        yield m

@pytest.fixture
def mock_invoices_service():
    with patch("app.blueprints.mailbox.imports.process_invoice") as m:
        m.return_value = {"estado": "ok", "archivo": "test.pdf"}
        yield m

@pytest.fixture
def mock_celery_task():
    with patch("app.services.invoices.process_invoice_job") as m:
         m.delay.return_value = MagicMock(id="123")
         yield m

@pytest.fixture
def mock_storage_upload():
    with patch("app.blueprints.mailbox.imports.db_service.storage_upload_temp_file") as m:
        m.return_value = "path/to/temp/file"
        yield m

@pytest.fixture
def mock_auth_ctx():
    with patch("app.blueprints.mailbox.imports._ctx") as m:
        # Default to authorized user
        m.return_value = ("owner_123", "processor_456") 
        yield m

@pytest.fixture
def mock_can_process():
     with patch("app.services.usage_tracker.can_process_invoice") as m:
        m.return_value = True
        yield m

@pytest.fixture
def mock_allowed_file():
     with patch("app.blueprints.mailbox.imports.allowed_file") as m:
        m.return_value = True
        yield m


# --- Tests ---

def test_mailbox_redirect(client, mock_auth_ctx, mock_current_user):
    """Test redirection from root mailbox route to import tab"""
    response = client.get("/mailbox/mbx_123")
    assert response.status_code == 302
    assert "/mailbox/mbx_123/importar" in response.location

def test_mailbox_import_pending_json(client, mock_auth_ctx, mock_current_user, mock_db_service):
    """Test the pending JSON endpoint"""
    # Mock return value for fetch_last_invoices used in _load_unreviewed
    mock_db_service.fetch_last_invoices.return_value = [
        {"id": "inv_1", "created_at": "2023-01-01T12:00:00Z", "verified": False}
    ]
    
    response = client.get("/mailbox/mbx_123/importar/pending.json")
    assert response.status_code == 200
    data = response.get_json()
    assert "pending" in data
    assert len(data["pending"]) == 1
    assert data["pending"][0]["id"] == "inv_1"

def test_mailbox_import_tracker_json(client, mock_auth_ctx, mock_current_user, mock_processing_tracker):
    """Test the tracker JSON endpoint"""
    response = client.get("/mailbox/mbx_123/importar/tracker.json")
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert "tracker" in data
    assert data["tracker"]["processing_count"] == 5

def test_mailbox_import_digest_json(client, mock_auth_ctx, mock_current_user, mock_db_service, mock_processing_tracker):
    """Test the digest JSON endpoint combining pending and tracker info"""
    mock_db_service.fetch_last_invoices.return_value = []
    
    response = client.get("/mailbox/mbx_123/importar/digest.json")
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert "stats" in data
    assert data["stats"]["processing"] == 5  # from mock_processing_tracker

def test_mailbox_import_async_success(client, mock_auth_ctx, mock_current_user, mock_can_process, mock_allowed_file, mock_storage_upload, mock_celery_task):
    """Test successful async import"""
    # Simulate file upload
    data = {
        'files': (getattr(pytest, 'bytes_io', None) or __import__('io').BytesIO(b"content"), 'test.pdf')
    }
    
    # Needs to patch 'import app.services.invoices' inside the function if it's imported there? 
    # The fixture mock_celery_task patches 'app.services.invoices.process_invoice_job' which is what matters.
    # However, the view imports it inside the function: `from app.services.invoices import process_invoice_job`
    # Patching 'app.services.invoices.process_invoice_job' globally should work if `sys.modules` is handled or if we patch where it is used.
    # But since it's a local import, we might need to patch it in the module where it is defined, or ensure the mock is in place before the function runs.
    # The patch 'app.services.invoices.process_invoice_job' edits the source module, so when `from ... import ...` runs, it should get the mock.
    
    response = client.post("/mailbox/mbx_123/importar_async", data=data, content_type='multipart/form-data')
    
    assert response.status_code == 202
    json_resp = response.get_json()
    assert json_resp["ok"] is True
    assert "batch_id" in json_resp
    assert len(json_resp["results"]) == 1
    assert json_resp["results"][0]["status"] == "queued"
    
    mock_storage_upload.assert_called_once()
    mock_celery_task.delay.assert_called_once()


def test_mailbox_import_async_no_files(client, mock_auth_ctx, mock_current_user, mock_can_process):
    """Test async import with no files"""
    response = client.post("/mailbox/mbx_123/importar_async", data={}, content_type='multipart/form-data')
    assert response.status_code == 400
    assert response.get_json()["ok"] is False

def test_mailbox_import_async_limit_reached(client, mock_auth_ctx, mock_current_user, mock_can_process):
    """Test async import when limit is reached"""
    mock_can_process.return_value = False
    response = client.post("/mailbox/mbx_123/importar_async", data={}, content_type='multipart/form-data')
    assert response.status_code == 403
    assert response.get_json()["ok"] is False

def test_mailbox_import_get(client, mock_auth_ctx, mock_current_user, mock_db_service, mock_processing_tracker):
    """Test GET request to import page"""
    mock_db_service.fetch_last_invoices.return_value = []
    
    response = client.get("/mailbox/mbx_123/importar")
    assert response.status_code == 200
    assert b"Import" in response.data # Check for title or content
    # Verify template context variables if possible, or just content

def test_mailbox_import_post_sync_success(client, mock_auth_ctx, mock_current_user, mock_allowed_file, mock_invoices_service, mock_processing_tracker):
    """Test POST request (sync upload) success"""
    # Ensure ASYNC is off
    with patch.dict(current_app.config, {"USE_ASYNC_PIPELINE": False}):
        with patch.dict("os.environ", {"USE_ASYNC_PIPELINE": "False"}):
             data = {
                 'files': (getattr(pytest, 'bytes_io', None) or __import__('io').BytesIO(b"content"), 'test.pdf')
             }
             response = client.post("/mailbox/mbx_123/importar", data=data, content_type='multipart/form-data')
             
             assert response.status_code == 200
             assert b"ok" in response.data or b"success" in response.data # Depends on how results are rendered
             mock_invoices_service.assert_called_once()

def test_mailbox_acknowledge_error(client, mock_auth_ctx, mock_current_user, mock_processing_tracker):
    """Test acknowledging an error"""
    response = client.post("/mailbox/mbx_123/importar/errors/ack", json={"token": "tkn_1"})
    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    
