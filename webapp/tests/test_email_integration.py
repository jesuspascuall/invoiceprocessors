import pytest
from unittest.mock import MagicMock, patch
import json
import base64

from app.services import email_import, email_processor

@pytest.fixture
def mock_supabase():
    with patch("app.services.email_import.supabase_client") as mock:
        yield mock

@pytest.fixture
def mock_invoices():
    with patch("app.services.invoices.process_invoice") as mock:
        yield mock

def test_get_email_config_creates_default(mock_supabase):
    # Mock empty response for select
    mock_supabase.return_value.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
    
    # Mock response for insert/upsert
    mock_supabase.return_value.table.return_value.upsert.return_value.execute.return_value.data = [{
        "processor_id": "proc-123",
        "owner_id": "user-123",
        "email_address": "invoices-proc-123@import.invoiceprocessors.com",
        "enabled": True,
        "id": "config-1"
    }]

    config = email_import.get_email_config("proc-123", owner_id="user-123", ensure_exists=True)
    
    assert config is not None
    assert config["processor_id"] == "proc-123"
    assert config["email_address"].startswith("invoices-proc-123")
    
    # Verify upsert called
    mock_supabase.return_value.table.return_value.upsert.assert_called()

def test_toggle_email_config(mock_supabase):
    # Mock existing config
    mock_supabase.return_value.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{
        "id": "config-1", "processor_id": "proc-1", "enabled": True
    }]
    
    # Mock update response
    mock_supabase.return_value.table.return_value.update.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
        "id": "config-1", "enabled": False
    }]
    
    result = email_import.toggle_email_config("proc-1", False, owner_id="user-1")
    assert result["enabled"] is False

def test_get_processor_by_email(mock_supabase):
    email = "invoices-proc-1@import.invoiceprocessors.com"
    mock_supabase.return_value.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{
        "id": "c1", "processor_id": "proc-1", "email_address": email
    }]
    
    config = email_import.get_processor_by_email_address(email)
    assert config["processor_id"] == "proc-1"

# --- Celery Task Tests ---

def test_process_email_file_success(mock_invoices):
    # Setup mocks
    processor_id = "proc-1"
    owner_id = "user-1"
    history_id = "hist-1"
    filename = "invoice.pdf"
    content = b"PDF_CONTENT"
    content_b64 = base64.b64encode(content).decode('ascii')
    
    mock_invoices.return_value = {
        "estado": "ok",
        "invoice_id": "inv-100",
        "rows": [{"id": "item-1"}]
    }
    
    # We need to mock email_import.update_email_history_status separately
    with patch("app.services.email_import.update_email_history_status") as mock_update:
        email_processor.process_email_file(
            processor_id=processor_id,
            owner_id=owner_id,
            history_id=history_id,
            filename=filename,
            file_content=content_b64
        )
        
        # Check update called with processing
        mock_update.assert_any_call(history_id, "processing")
        
        # Check process_invoice called
        mock_invoices.assert_called_with(
            file_source=content, # Should be decoded bytes
            original_name=filename,
            owner_id=owner_id,
            processor_id=processor_id
        )
        
        # Check success update
        # We assert the second call args
        assert mock_update.call_count >= 2
        last_call = mock_update.call_args_list[-1]
        assert last_call[0][1] == "completed"
        assert "invoice_ids" in last_call[1]["results"]
        assert last_call[1]["results"]["invoice_ids"] == ["inv-100"]

def test_process_email_file_failure(mock_invoices):
    # Setup mocks
    mock_invoices.return_value = {
        "estado": "error",
        "detalle": "Corrupt file"
    }
    
    with patch("app.services.email_import.update_email_history_status") as mock_update:
        email_processor.process_email_file(
            processor_id="p1", owner_id="u1", history_id="h1",
            filename="bad.pdf", file_content=""
        )
        
        # Check failure
        last_call = mock_update.call_args_list[-1]
        assert last_call[0][1] == "failed"
        assert last_call[1]["error"] == "Corrupt file"

# --- EML Parsing Tests ---

def test_process_eml_file(mock_invoices):
    # Construct a simple multipart EML
    from email.mime.multipart import MIMEMultipart
    from email.mime.application import MIMEApplication
    from email.mime.text import MIMEText
    
    msg = MIMEMultipart()
    msg['Subject'] = "Invoice"
    msg.attach(MIMEText("Here is the invoice", 'plain'))
    
    # Attachment 1: PDF
    part = MIMEApplication(b"%PDF-1.4...", _subtype="pdf")
    part.add_header('Content-Disposition', 'attachment', filename="invoice.pdf")
    msg.attach(part)
    
    # Attachment 2: Ignored (txt)
    part2 = MIMEText("Ignore me", 'plain')
    part2.add_header('Content-Disposition', 'attachment', filename="readme.txt")
    msg.attach(part2)
    
    eml_bytes = msg.as_bytes()
    eml_b64 = base64.b64encode(eml_bytes).decode('ascii')
    
    # Mock success for PDF
    mock_invoices.return_value = {"estado": "ok", "invoice_id": "inv-eml-1"}
    
    with patch("app.services.email_import.update_email_history_status") as mock_update:
        email_processor.process_email_file(
            processor_id="p1", owner_id="u1", history_id="h1",
            filename="message.eml", file_content=eml_b64
        )
        
        # Check that we processed 1 file (the PDF)
        assert mock_invoices.call_count == 1
        args, kwargs = mock_invoices.call_args
        assert kwargs['original_name'] == "invoice.pdf"
        
        # Check status update
        mock_update.assert_called_with(
            "h1", 
            "completed", 
            error=None, 
            results={'valid_attachments': 1, 'invoices_created': 1, 'invoice_ids': ['inv-eml-1']}
        )

