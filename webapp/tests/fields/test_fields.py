
from unittest.mock import patch, MagicMock
from flask import Flask

import pytest
from app.blueprints.mailbox.fields import bp

@pytest.fixture
def app():
    app = Flask(__name__)
    app.register_blueprint(bp)
    app.config["ALLOWED_EXTENSIONS"] = {"pdf", "png"}
    return app

@pytest.fixture
def client(app):
    return app.test_client()

@pytest.fixture
def mock_ctx():
    with patch("app.blueprints.mailbox.fields._ctx") as mock:
        mock.return_value = ("test_owner", "test_mailbox")
        yield mock

@pytest.fixture
def mock_auth():
    with patch("app.blueprints.mailbox.current_supabase_user") as mock:
        mock.return_value = {"id": "test_user"}
        yield mock

@pytest.fixture
def mock_db_service():
    with patch("app.blueprints.mailbox.fields.db_service") as mock:
        yield mock

@pytest.fixture
def mock_get_mailbox():
    with patch("app.blueprints.mailbox.fields.get_mailbox") as mock:
        mock.return_value = {"name": "Test Mailbox"}
        yield mock

def test_mailbox_campos_render(client, mock_auth, mock_ctx, mock_db_service, mock_get_mailbox):
    mock_db_service.get_available_and_selected_fields.return_value = {
        "available": {"group1": ["field1"]},
        "selected": {"group1": ["field1"]},
        "states": {"group1": {"field1": True}},
    }
    mock_db_service.get_custom_fields_by_group.return_value = {}

    with patch("app.blueprints.mailbox.fields.render_template") as mock_render:
        mock_render.return_value = "Test Mailbox"

        response = client.get("/mailbox/test_mailbox/campos")

        assert response.status_code == 200
        assert b"Test Mailbox" in response.data

        mock_ctx.assert_called_with("test_mailbox")
        mock_db_service.get_available_and_selected_fields.assert_called_with(
            owner_id="test_owner", processor_id="test_mailbox"
        )

        mock_render.assert_called_once()
        call_args = mock_render.call_args
        assert call_args[0][0] == "mailbox.html"
        assert call_args[1]["mailbox_id"] == "test_mailbox"
        assert call_args[1]["active_tab"] == "campos"
        assert call_args[1]["field_prefs"] == {"group1": ["field1"]}

def test_mailbox_campos_json(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.get_available_and_selected_fields.return_value = {
        "available": {"group1": ["field1", "field2"]},
        "selected": {"group1": ["field1"]},
        "states": {"group1": {"field1": True, "field2": False}},
    }

    response = client.get("/mailbox/test_mailbox/campos/json")

    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data["available"] == {"group1": ["field1", "field2"]}
    assert json_data["selected"] == {"group1": ["field1"]}
    assert json_data["states"] == {"group1": {"field1": True, "field2": False}}

def test_mailbox_campos_json_error(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.get_available_and_selected_fields.side_effect = Exception("DB Error")

    response = client.get("/mailbox/test_mailbox/campos/json")

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "DB Error"}

def test_mailbox_campos_toggle(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.toggle_field_active.return_value = True
    mock_db_service.get_available_and_selected_fields.return_value = {
        "available": {"group1": ["field1"]},
        "selected": {"group1": ["field1"]},
        "states": {"group1": {"field1": True}},
    }

    payload = {"group": "group1", "field": "field1", "enabled": True}
    response = client.post("/mailbox/test_mailbox/campos/toggle", json=payload)

    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data["ok"] is True
    assert json_data["enabled"] is True

    mock_db_service.toggle_field_active.assert_called_with(
        "group1", "field1", True, owner_id="test_owner", processor_id="test_mailbox"
    )

def test_mailbox_campos_toggle_items_discount_alias(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.toggle_field_active.return_value = True
    mock_db_service.get_available_and_selected_fields.return_value = {
        "available": {"items": ["discount_rate"]},
        "selected": {"items": ["discount_rate"]},
        "states": {"items": {"discount_rate": True}},
    }

    # Passing 'discount' for 'Items' group should be aliased to 'discount_rate'
    payload = {"group": "items", "field": "discount", "enabled": True}
    response = client.post("/mailbox/test_mailbox/campos/toggle", json=payload)

    assert response.status_code == 200
    assert response.get_json()["field"] == "discount_rate"

    mock_db_service.toggle_field_active.assert_called_with(
        "items", "discount_rate", True, owner_id="test_owner", processor_id="test_mailbox"
    )

def test_mailbox_campos_toggle_error(client, mock_auth, mock_ctx, mock_db_service):
    mock_db_service.toggle_field_active.side_effect = ValueError("Invalid field")

    response = client.post("/mailbox/test_mailbox/campos/toggle", json={})

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "Invalid field"}
