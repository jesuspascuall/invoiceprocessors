"""
Tests for Dynamics 365 Business Central webhook endpoint.

These tests cover the /api/webhooks/dynamics/vendor endpoint that receives
vendor change notifications from Business Central.
"""

import json
from unittest.mock import MagicMock, patch

import pytest


class TestDynamicsVendorWebhook:
    """Tests for the vendor change webhook endpoint."""

    def test_validation_handshake_returns_token(self, client):
        """BC validation request should echo back the validation token."""
        validation_token = "test-validation-token-12345"

        response = client.post(
            f"/api/webhooks/dynamics/vendor?validationToken={validation_token}"
        )

        assert response.status_code == 200
        assert "text/plain" in response.content_type
        assert response.data.decode() == validation_token

    def test_validation_handshake_with_complex_token(self, client):
        """Validation should handle complex tokens with special characters."""
        # Note: URL-encoded chars are decoded by Flask before reaching the handler
        validation_token = "abc123-xyz_789"

        response = client.post(
            f"/api/webhooks/dynamics/vendor?validationToken={validation_token}"
        )

        assert response.status_code == 200
        assert validation_token in response.data.decode()

    def test_empty_payload_returns_400(self, client):
        """Request without payload should return 400."""
        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps({}),
            content_type="application/json"
        )

        assert response.status_code == 400
        data = response.get_json()
        assert "error" in data

    def test_missing_value_key_returns_400(self, client):
        """Payload without 'value' key should return 400."""
        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps({"notifications": []}),
            content_type="application/json"
        )

        assert response.status_code == 400

    @patch("app.services.dynamics.get_config_by_subscription_id")
    @patch("app.services.dynamics.tasks.process_vendor_webhook")
    def test_valid_notification_queues_task(
        self, mock_task, mock_get_config, client, sample_dynamics_config
    ):
        """Valid notification should queue Celery task and return 202."""
        mock_get_config.return_value = {
            "processor_id": sample_dynamics_config["processor_id"],
            "owner_id": sample_dynamics_config["owner_id"],
            "webhook_client_state": "secret-state-123",
        }
        mock_task.delay = MagicMock()

        payload = {
            "value": [
                {
                    "subscriptionId": "sub-123",
                    "clientState": "secret-state-123",
                    "changeType": "updated",
                    "resource": "vendors",
                    "resourceUrl": "/companies(comp-id)/vendors(vendor-uuid-123)"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        assert response.status_code == 202
        mock_task.delay.assert_called_once_with(
            processor_id=sample_dynamics_config["processor_id"],
            owner_id=sample_dynamics_config["owner_id"],
            vendor_id="vendor-uuid-123",
            change_type="updated",
        )

    @patch("app.services.dynamics.get_config_by_subscription_id")
    @patch("app.services.dynamics.tasks.process_vendor_webhook")
    def test_multiple_notifications_processed(
        self, mock_task, mock_get_config, client, sample_dynamics_config
    ):
        """Multiple notifications in single request should all be processed."""
        mock_get_config.return_value = {
            "processor_id": sample_dynamics_config["processor_id"],
            "owner_id": sample_dynamics_config["owner_id"],
            "webhook_client_state": "secret-state-123",
        }
        mock_task.delay = MagicMock()

        payload = {
            "value": [
                {
                    "subscriptionId": "sub-123",
                    "clientState": "secret-state-123",
                    "changeType": "created",
                    "resourceUrl": "/companies(c)/vendors(vendor-1)"
                },
                {
                    "subscriptionId": "sub-123",
                    "clientState": "secret-state-123",
                    "changeType": "updated",
                    "resourceUrl": "/companies(c)/vendors(vendor-2)"
                },
                {
                    "subscriptionId": "sub-123",
                    "clientState": "secret-state-123",
                    "changeType": "deleted",
                    "resourceUrl": "/companies(c)/vendors(vendor-3)"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        assert response.status_code == 202
        assert mock_task.delay.call_count == 3

    @patch("app.services.dynamics.get_config_by_subscription_id")
    def test_unknown_subscription_skipped(self, mock_get_config, client):
        """Notification with unknown subscription should be skipped."""
        mock_get_config.return_value = None

        payload = {
            "value": [
                {
                    "subscriptionId": "unknown-sub",
                    "clientState": "some-state",
                    "changeType": "updated",
                    "resourceUrl": "/companies(c)/vendors(v)"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        # Still returns 202 (accepted) even if processing failed
        assert response.status_code == 202

    @patch("app.services.dynamics.get_config_by_subscription_id")
    def test_invalid_client_state_rejected(self, mock_get_config, client):
        """Notification with wrong clientState should be rejected."""
        mock_get_config.return_value = {
            "processor_id": "proc-123",
            "owner_id": "owner-123",
            "webhook_client_state": "correct-secret",
        }

        payload = {
            "value": [
                {
                    "subscriptionId": "sub-123",
                    "clientState": "wrong-secret",
                    "changeType": "updated",
                    "resourceUrl": "/companies(c)/vendors(v)"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        # Returns 202 but notification is not processed
        assert response.status_code == 202

    def test_missing_subscription_id_skipped(self, client):
        """Notification without subscriptionId should be skipped."""
        payload = {
            "value": [
                {
                    "clientState": "some-state",
                    "changeType": "updated",
                    "resourceUrl": "/companies(c)/vendors(v)"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        assert response.status_code == 202

    def test_missing_client_state_skipped(self, client):
        """Notification without clientState should be skipped."""
        payload = {
            "value": [
                {
                    "subscriptionId": "sub-123",
                    "changeType": "updated",
                    "resourceUrl": "/companies(c)/vendors(v)"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        assert response.status_code == 202

    @patch("app.services.dynamics.get_config_by_subscription_id")
    def test_invalid_resource_url_skipped(self, mock_get_config, client):
        """Notification with invalid resource URL should be skipped."""
        mock_get_config.return_value = {
            "processor_id": "proc-123",
            "owner_id": "owner-123",
            "webhook_client_state": "secret",
        }

        payload = {
            "value": [
                {
                    "subscriptionId": "sub-123",
                    "clientState": "secret",
                    "changeType": "updated",
                    "resourceUrl": "/invalid/url/format"
                }
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        assert response.status_code == 202


class TestExtractVendorId:
    """Tests for the _extract_vendor_id helper function."""

    def test_extract_from_standard_url(self):
        """Should extract vendor ID from standard BC resource URL."""
        from app.blueprints.mailbox.integrations import _extract_vendor_id

        url = "/companies(12345)/vendors(abc-def-123)"
        result = _extract_vendor_id(url)
        assert result == "abc-def-123"

    def test_extract_from_guid_format(self):
        """Should extract GUID-formatted vendor ID."""
        from app.blueprints.mailbox.integrations import _extract_vendor_id

        url = "/companies(00000000-0000-0000-0000-000000000001)/vendors(11111111-2222-3333-4444-555555555555)"
        result = _extract_vendor_id(url)
        assert result == "11111111-2222-3333-4444-555555555555"

    def test_returns_none_for_invalid_url(self):
        """Should return None for URL without vendor pattern."""
        from app.blueprints.mailbox.integrations import _extract_vendor_id

        result = _extract_vendor_id("/companies(123)/items(456)")
        assert result is None

    def test_returns_none_for_empty_url(self):
        """Should return None for empty URL."""
        from app.blueprints.mailbox.integrations import _extract_vendor_id

        result = _extract_vendor_id("")
        assert result is None

    def test_handles_url_with_query_params(self):
        """Should handle URL with query parameters."""
        from app.blueprints.mailbox.integrations import _extract_vendor_id

        url = "/companies(c)/vendors(vendor-id)?$select=displayName"
        result = _extract_vendor_id(url)
        assert result == "vendor-id"


class TestWebhookChangeTypes:
    """Tests for different change types (created, updated, deleted)."""

    @patch("app.services.dynamics.get_config_by_subscription_id")
    @patch("app.services.dynamics.tasks.process_vendor_webhook")
    def test_created_change_type(
        self, mock_task, mock_get_config, client, sample_dynamics_config
    ):
        """Created change type should be passed to task."""
        mock_get_config.return_value = {
            "processor_id": sample_dynamics_config["processor_id"],
            "owner_id": sample_dynamics_config["owner_id"],
            "webhook_client_state": "secret",
        }
        mock_task.delay = MagicMock()

        payload = {
            "value": [{
                "subscriptionId": "sub",
                "clientState": "secret",
                "changeType": "created",
                "resourceUrl": "/companies(c)/vendors(v)"
            }]
        }

        client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        mock_task.delay.assert_called_once()
        call_kwargs = mock_task.delay.call_args[1]
        assert call_kwargs["change_type"] == "created"

    @patch("app.services.dynamics.get_config_by_subscription_id")
    @patch("app.services.dynamics.tasks.process_vendor_webhook")
    def test_deleted_change_type(
        self, mock_task, mock_get_config, client, sample_dynamics_config
    ):
        """Deleted change type should be passed to task."""
        mock_get_config.return_value = {
            "processor_id": sample_dynamics_config["processor_id"],
            "owner_id": sample_dynamics_config["owner_id"],
            "webhook_client_state": "secret",
        }
        mock_task.delay = MagicMock()

        payload = {
            "value": [{
                "subscriptionId": "sub",
                "clientState": "secret",
                "changeType": "deleted",
                "resourceUrl": "/companies(c)/vendors(v)"
            }]
        }

        client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        mock_task.delay.assert_called_once()
        call_kwargs = mock_task.delay.call_args[1]
        assert call_kwargs["change_type"] == "deleted"


class TestWebhookErrorHandling:
    """Tests for webhook error handling and resilience."""

    @patch("app.services.dynamics.get_config_by_subscription_id")
    @patch("app.services.dynamics.tasks.process_vendor_webhook")
    def test_continues_processing_after_error(
        self, mock_task, mock_get_config, client, sample_dynamics_config
    ):
        """Processing should continue even if one notification fails."""
        # First call succeeds, second raises exception, third succeeds
        mock_get_config.side_effect = [
            {"processor_id": "p", "owner_id": "o", "webhook_client_state": "s"},
            Exception("Database error"),
            {"processor_id": "p", "owner_id": "o", "webhook_client_state": "s"},
        ]
        mock_task.delay = MagicMock()

        payload = {
            "value": [
                {"subscriptionId": "sub1", "clientState": "s", "changeType": "updated", "resourceUrl": "/companies(c)/vendors(v1)"},
                {"subscriptionId": "sub2", "clientState": "s", "changeType": "updated", "resourceUrl": "/companies(c)/vendors(v2)"},
                {"subscriptionId": "sub3", "clientState": "s", "changeType": "updated", "resourceUrl": "/companies(c)/vendors(v3)"},
            ]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        # Should still return 202
        assert response.status_code == 202
        # Should have processed 2 out of 3 (first and third)
        assert mock_task.delay.call_count == 2

    @patch("app.services.dynamics.get_config_by_subscription_id")
    @patch("app.services.dynamics.tasks.process_vendor_webhook")
    def test_task_delay_exception_handled(
        self, mock_task, mock_get_config, client
    ):
        """Exception during task.delay should be caught and logged."""
        mock_get_config.return_value = {
            "processor_id": "p",
            "owner_id": "o",
            "webhook_client_state": "secret",
        }
        mock_task.delay = MagicMock(side_effect=Exception("Celery error"))

        payload = {
            "value": [{
                "subscriptionId": "sub",
                "clientState": "secret",
                "changeType": "updated",
                "resourceUrl": "/companies(c)/vendors(v)"
            }]
        }

        response = client.post(
            "/api/webhooks/dynamics/vendor",
            data=json.dumps(payload),
            content_type="application/json"
        )

        # Should still return 202 (BC expects quick response)
        assert response.status_code == 202
