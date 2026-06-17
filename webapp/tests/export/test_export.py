
import io
from unittest.mock import patch, MagicMock
from datetime import datetime

def test_mailbox_exportar_render(client, mock_auth, mock_ctx, mock_get_mailbox):
    with patch("app.blueprints.mailbox.export.render_template") as mock_render:
        mock_render.return_value = "Export Page"
        
        response = client.get("/mailbox/test_mailbox/exportar")
        
        assert response.status_code == 200
        assert b"Export Page" in response.data
        
        mock_ctx.assert_not_called() # _ctx is not called in render route based on the code provided?
        # Checking logic: @bp.get("/<mailbox_id>/exportar") receives mailbox_id directly.
        # It calls get_mailbox(mailbox_id).
        # It does NOT call _ctx(mailbox_id).
        
        mock_get_mailbox.assert_called_with("test_mailbox")
        mock_render.assert_called_once()
        args, kwargs = mock_render.call_args
        assert args[0] == "mailbox.html"
        assert kwargs["mailbox_id"] == "test_mailbox"
        assert kwargs["active_tab"] == "exportar"

def test_mailbox_exportar_preferences_get(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.get_export_distribution.return_value = {
        "order": ["field1", "field2"],
        "updated_at": "2023-01-01"
    }
    mock_db_service.get_export_preferences.return_value = {
        "show_invoice_items_group": True,
        "repeat_invoice_data": False
    }
    
    response = client.get("/mailbox/test_mailbox/exportar/preferences")
    
    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data["order"] == ["field1", "field2"]
    assert json_data["updated_at"] == "2023-01-01"
    assert json_data["show_invoice_items_group"] is True
    assert json_data["repeat_invoice_data"] is False
    
    mock_ctx.assert_called_with("test_mailbox")
    mock_db_service.get_export_distribution.assert_called_with(
        owner_id="test_owner", processor_id="test_mailbox"
    )
    mock_db_service.get_export_preferences.assert_called_with(
        owner_id="test_owner", processor_id="test_mailbox"
    )

def test_mailbox_exportar_preferences_save(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.set_export_distribution.return_value = ["field1"]
    mock_db_service.set_export_preferences.return_value = {
        "show_invoice_items_group": False,
        "repeat_invoice_data": True
    }
    
    payload = {
        "order": ["field1"],
        "show_invoice_items_group": False,
        "repeat_invoice_data": True
    }
    response = client.post("/mailbox/test_mailbox/exportar/preferences", json=payload)
    
    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data["ok"] is True
    assert json_data["order"] == ["field1"]
    assert json_data["show_invoice_items_group"] is False
    assert json_data["repeat_invoice_data"] is True
    
    mock_db_service.set_export_distribution.assert_called_with(
        ["field1"], owner_id="test_owner", processor_id="test_mailbox"
    )
    mock_db_service.set_export_preferences.assert_called_with(
        show_invoice_items_group=False,
        repeat_invoice_data=True,
        owner_id="test_owner",
        processor_id="test_mailbox"
    )

def test_mailbox_exportar_preferences_save_error(client, mock_auth, mock_ctx, mock_db_service):
    # Test invalid order (not a list)
    payload = {"order": "not-a-list"}
    response = client.post("/mailbox/test_mailbox/exportar/preferences", json=payload)
    assert response.status_code == 400
    assert response.get_json()["error"] == "order_invalid"

def test_mailbox_exportar_preview(client, mock_auth, mock_ctx, mock_db_service):
    # Mock return values for field groups
    mock_db_service.get_available_fields_grouped.return_value = {
        "invoice": ["invoice_number", "issue_date"],
        "items": ["item_description", "item_unit_price"]
    }
    mock_db_service.get_export_distribution.return_value = {"order": []}
    mock_db_service.get_export_preferences.return_value = {}
    
    # Mock data fetch
    mock_db_service.fetch_last_invoices.return_value = [
        {"id": "inv1", "invoice_number": "IVO-001", "issue_date": datetime(2023, 1, 1)}
    ]
    mock_db_service.fetch_invoice_items_for_invoices.return_value = {
        "inv1": [{"description": "Item 1", "net_price": 10.0}]
    }

    response = client.get("/mailbox/test_mailbox/exportar/preview?limit=5")
    
    assert response.status_code == 200
    json_data = response.get_json()
    assert "columns" in json_data
    assert "rows" in json_data
    assert "groups" in json_data
    
    rows = json_data["rows"]
    assert len(rows) > 0
    assert rows[0]["invoice_number"] == "IVO-001"
    # Check item data integration
    # Since existing logic repeats invoice data for the first item row by default logic (if no prefs say otherwise? Let's check logic:
    # 573: repeat_invoice_data = bool(prefs.get("repeat_invoice_data", True)) -> True default
    # 449: if repeat_invoice_data or idx == 0: inv_payload = invoice_section
    # So idx 0 always has invoice data.
    assert rows[0]["item_description"] == "Item 1"

def test_mailbox_exportar_xlsx(client, mock_auth, mock_ctx, mock_db_service):
    # Setup mocks similar to preview to ensure data processing part works
    mock_db_service.get_available_fields_grouped.return_value = {
        "invoice": ["invoice_number"],
        "items": []
    }
    mock_db_service.get_export_distribution.return_value = {"order": ["invoice_number"]}
    mock_db_service.get_export_preferences.return_value = {}
    
    mock_db_service.fetch_last_invoices.return_value = [
        {"id": "inv1", "invoice_number": "IVO-001"}
    ]
    
    response = client.get("/mailbox/test_mailbox/exportar/xlsx")
    
    assert response.status_code == 200
    # content-type for xlsx
    assert response.headers["Content-Type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    # check disposition
    assert "attachment; filename=invoices_last_" in response.headers["Content-Disposition"]
