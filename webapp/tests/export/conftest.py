
from unittest.mock import patch
from flask import Flask
import pytest
from app.blueprints.mailbox.export import bp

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
    with patch("app.blueprints.mailbox.export._ctx") as mock:
        mock.return_value = ("test_owner", "test_mailbox")
        yield mock

@pytest.fixture
def mock_db_service():
    with patch("app.blueprints.mailbox.export.db_service") as mock:
        yield mock

@pytest.fixture
def mock_get_mailbox():
    with patch("app.blueprints.mailbox.export.get_mailbox") as mock:
        mock.return_value = {"name": "Test Mailbox"}
        yield mock

@pytest.fixture
def mock_auth():
    with patch("app.blueprints.mailbox.current_supabase_user") as mock:
        mock.return_value = {"id": "test_user"}
        yield mock
