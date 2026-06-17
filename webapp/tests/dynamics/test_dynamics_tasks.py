"""
Tests for Dynamics 365 Business Central Celery tasks.

Tests cover:
- process_vendor_sync (manual sync task)
- process_vendor_webhook (webhook notification handler)
- reconcile_all_vendors (daily cron task)
- renew_webhook_subscriptions (subscription renewal)
- retry_failed_exports (export retry task)
- export_invoice_to_dynamics_task (invoice export task)
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch, call


class TestProcessVendorSync:
    """Tests for manual vendor sync task."""

    def test_process_vendor_sync_success(self, sample_dynamics_config):
        """Test successful manual vendor sync."""
        from app.services.dynamics.tasks import process_vendor_sync

        # Patch at the package level since task uses lazy imports
        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.sync_all_vendors") as mock_sync, \
             patch("app.services.dynamics.tasks._create_sync_history") as mock_create_history, \
             patch("app.services.dynamics.tasks._update_sync_history") as mock_update_history:

            mock_config.return_value = sample_dynamics_config
            mock_sync.return_value = {
                "status": "completed",
                "total": 10,
                "created": 5,
                "updated": 5,
                "errors": 0,
                "error_details": [],
            }
            mock_create_history.return_value = "history-uuid-123"

            result = process_vendor_sync(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "ok"
            mock_sync.assert_called_once_with(
                "proc-uuid-456",
                "owner-uuid-789",
                use_service_role=True,
            )
            mock_update_history.assert_called_once()

    def test_process_vendor_sync_no_config(self):
        """Test sync fails gracefully when no config exists."""
        from app.services.dynamics.tasks import process_vendor_sync

        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.tasks._create_sync_history") as mock_create_history, \
             patch("app.services.dynamics.tasks._update_sync_history") as mock_update_history:

            mock_config.return_value = None
            mock_create_history.return_value = "history-uuid-123"

            result = process_vendor_sync(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "error"
            assert result["reason"] == "no_config"

    def test_process_vendor_sync_disabled(self, sample_dynamics_config):
        """Test sync skips when integration is disabled."""
        from app.services.dynamics.tasks import process_vendor_sync

        disabled_config = sample_dynamics_config.copy()
        disabled_config["enabled"] = False

        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.tasks._create_sync_history") as mock_create_history, \
             patch("app.services.dynamics.tasks._update_sync_history"):

            mock_config.return_value = disabled_config
            mock_create_history.return_value = "history-uuid-123"

            result = process_vendor_sync(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "skipped"
            assert result["reason"] == "disabled"

    def test_process_vendor_sync_vendor_sync_disabled(self, sample_dynamics_config):
        """Test sync skips when vendor sync specifically is disabled."""
        from app.services.dynamics.tasks import process_vendor_sync

        config = sample_dynamics_config.copy()
        config["vendor_sync_enabled"] = False

        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.tasks._create_sync_history") as mock_create_history, \
             patch("app.services.dynamics.tasks._update_sync_history"):

            mock_config.return_value = config
            mock_create_history.return_value = "history-uuid-123"

            result = process_vendor_sync(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "skipped"
            assert result["reason"] == "vendor_sync_disabled"


class TestProcessVendorWebhook:
    """Tests for webhook notification handler task."""

    def test_process_vendor_webhook_created(self, sample_dynamics_config):
        """Test handling vendor created notification."""
        from app.services.dynamics.tasks import process_vendor_webhook

        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.sync_single_vendor") as mock_sync:

            mock_config.return_value = sample_dynamics_config
            mock_sync.return_value = {
                "status": "created",
                "contact_id": 100,
            }

            result = process_vendor_webhook(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                vendor_id="vendor-uuid-abc",
                change_type="created",
            )

            assert result["status"] == "ok"
            assert result["action"] == "created"
            mock_sync.assert_called_once()

    def test_process_vendor_webhook_updated(self, sample_dynamics_config):
        """Test handling vendor updated notification."""
        from app.services.dynamics.tasks import process_vendor_webhook

        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.sync_single_vendor") as mock_sync:

            mock_config.return_value = sample_dynamics_config
            mock_sync.return_value = {
                "status": "updated",
                "contact_id": 100,
            }

            result = process_vendor_webhook(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                vendor_id="vendor-uuid-abc",
                change_type="updated",
            )

            assert result["status"] == "ok"
            assert result["action"] == "updated"

    def test_process_vendor_webhook_deleted(self, sample_dynamics_config):
        """Test handling vendor deleted notification."""
        from app.services.dynamics.tasks import process_vendor_webhook

        with patch("app.services.dynamics.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.mark_vendor_deleted") as mock_delete:

            mock_config.return_value = sample_dynamics_config
            mock_delete.return_value = True

            result = process_vendor_webhook(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                vendor_id="vendor-uuid-abc",
                change_type="deleted",
            )

            assert result["status"] == "ok"
            assert result["action"] == "deleted"
            mock_delete.assert_called_once()

    def test_process_vendor_webhook_no_config(self):
        """Test webhook handling skips when no config."""
        from app.services.dynamics.tasks import process_vendor_webhook

        with patch("app.services.dynamics.get_dynamics_config") as mock_config:
            mock_config.return_value = None

            result = process_vendor_webhook(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                vendor_id="vendor-uuid-abc",
                change_type="created",
            )

            assert result["status"] == "skipped"
            assert result["reason"] == "no_config"

    def test_process_vendor_webhook_disabled(self, sample_dynamics_config):
        """Test webhook handling skips when disabled."""
        from app.services.dynamics.tasks import process_vendor_webhook

        disabled_config = sample_dynamics_config.copy()
        disabled_config["enabled"] = False

        with patch("app.services.dynamics.get_dynamics_config") as mock_config:
            mock_config.return_value = disabled_config

            result = process_vendor_webhook(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                vendor_id="vendor-uuid-abc",
                change_type="created",
            )

            assert result["status"] == "skipped"
            assert result["reason"] == "disabled"


class TestReconcileAllVendors:
    """Tests for daily vendor reconciliation task."""

    def test_reconcile_all_vendors_success(self, sample_dynamics_config):
        """Test successful daily reconciliation."""
        from app.services.dynamics.tasks import reconcile_all_vendors

        with patch("app.services.dynamics.get_all_enabled_configs") as mock_configs, \
             patch("app.services.dynamics.reconcile_vendors") as mock_reconcile:

            mock_configs.return_value = [sample_dynamics_config]
            mock_reconcile.return_value = {
                "status": "completed",
                "new_vendors": 2,
                "updated_vendors": 3,
                "deleted_vendors": 1,
            }

            result = reconcile_all_vendors()

            assert result["status"] == "ok"
            assert result["processed"] == 1
            mock_reconcile.assert_called_once()

    def test_reconcile_all_vendors_no_configs(self):
        """Test reconciliation with no enabled integrations."""
        from app.services.dynamics.tasks import reconcile_all_vendors

        with patch("app.services.dynamics.get_all_enabled_configs") as mock_configs:
            mock_configs.return_value = []

            result = reconcile_all_vendors()

            assert result["status"] == "ok"
            assert result["processed"] == 0

    def test_reconcile_all_vendors_multiple_processors(self, sample_dynamics_config):
        """Test reconciliation across multiple processors."""
        from app.services.dynamics.tasks import reconcile_all_vendors

        config2 = sample_dynamics_config.copy()
        config2["processor_id"] = "proc-uuid-999"

        with patch("app.services.dynamics.get_all_enabled_configs") as mock_configs, \
             patch("app.services.dynamics.reconcile_vendors") as mock_reconcile:

            mock_configs.return_value = [sample_dynamics_config, config2]
            mock_reconcile.return_value = {"status": "completed"}

            result = reconcile_all_vendors()

            assert result["status"] == "ok"
            assert result["processed"] == 2
            assert mock_reconcile.call_count == 2

    def test_reconcile_all_vendors_skips_no_company(self, sample_dynamics_config):
        """Test reconciliation skips processors without company."""
        from app.services.dynamics.tasks import reconcile_all_vendors

        config_no_company = sample_dynamics_config.copy()
        config_no_company["company_id"] = None

        with patch("app.services.dynamics.get_all_enabled_configs") as mock_configs, \
             patch("app.services.dynamics.reconcile_vendors") as mock_reconcile:

            mock_configs.return_value = [config_no_company]

            result = reconcile_all_vendors()

            assert result["status"] == "ok"
            assert result["processed"] == 0
            mock_reconcile.assert_not_called()


class TestRenewWebhookSubscriptions:
    """Tests for webhook subscription renewal task."""

    def test_renew_subscriptions_success(self, sample_dynamics_config):
        """Test successful subscription renewal."""
        from app.services.dynamics.tasks import renew_webhook_subscriptions

        expiring_config = sample_dynamics_config.copy()
        expiring_config["webhook_expires_at"] = (
            datetime.now(timezone.utc) + timedelta(hours=12)
        ).isoformat()

        # Patch at the correct locations - task uses lazy imports
        with patch("app.services.dynamics.get_expiring_webhook_subscriptions") as mock_expiring, \
             patch("app.services.dynamics.api_client.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.update_webhook_subscription") as mock_update:

            mock_expiring.return_value = [expiring_config]

            mock_client = MagicMock()
            mock_client.renew_subscription.return_value = {
                "expirationDateTime": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            }
            mock_client_class.return_value = mock_client

            result = renew_webhook_subscriptions()

            assert result["status"] == "ok"
            assert result["renewed"] == 1
            assert result["errors"] == 0
            mock_update.assert_called_once()

    def test_renew_subscriptions_none_expiring(self):
        """Test no action when no subscriptions expiring."""
        from app.services.dynamics.tasks import renew_webhook_subscriptions

        with patch("app.services.dynamics.get_expiring_webhook_subscriptions") as mock_expiring:
            mock_expiring.return_value = []

            result = renew_webhook_subscriptions()

            assert result["status"] == "ok"
            assert result["renewed"] == 0

    def test_renew_subscriptions_partial_failure(self, sample_dynamics_config):
        """Test renewal continues on individual failures."""
        from app.services.dynamics.tasks import renew_webhook_subscriptions

        config1 = sample_dynamics_config.copy()
        config2 = sample_dynamics_config.copy()
        config2["processor_id"] = "proc-uuid-999"
        config2["webhook_subscription_id"] = "sub-uuid-999"

        with patch("app.services.dynamics.get_expiring_webhook_subscriptions") as mock_expiring, \
             patch("app.services.dynamics.api_client.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.update_webhook_subscription"):

            mock_expiring.return_value = [config1, config2]

            mock_client = MagicMock()
            # First call succeeds, second fails
            mock_client.renew_subscription.side_effect = [
                {"expirationDateTime": datetime.now(timezone.utc).isoformat()},
                Exception("API error"),
            ]
            mock_client_class.return_value = mock_client

            result = renew_webhook_subscriptions()

            assert result["status"] == "ok"
            assert result["renewed"] == 1
            assert result["errors"] == 1


class TestRetryFailedExports:
    """Tests for export retry task."""

    def test_retry_failed_exports_success(self, sample_export_record):
        """Test retrying failed exports."""
        from app.services.dynamics.tasks import retry_failed_exports

        failed_record = sample_export_record.copy()
        failed_record["status"] = "failed"
        failed_record["export_attempts"] = 1
        failed_record["error_message"] = "Network timeout"

        with patch("app.services.dynamics.tasks.supabase_client") as mock_sb, \
             patch("app.services.dynamics.tasks.export_invoice_to_dynamics_task") as mock_export_task:

            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.lt.return_value.execute.return_value.data = [failed_record]

            mock_export_task.delay = MagicMock()

            result = retry_failed_exports()

            assert result["status"] == "ok"
            assert result["retried"] == 1
            mock_export_task.delay.assert_called_once()

    def test_retry_failed_exports_skips_non_retryable(self, sample_export_record):
        """Test retry skips non-retryable errors."""
        from app.services.dynamics.tasks import retry_failed_exports

        failed_record = sample_export_record.copy()
        failed_record["status"] = "failed"
        failed_record["export_attempts"] = 1
        failed_record["error_message"] = "vendor_not_found: Contact is not mapped"

        with patch("app.services.dynamics.tasks.supabase_client") as mock_sb, \
             patch("app.services.dynamics.tasks.export_invoice_to_dynamics_task") as mock_export_task:

            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.lt.return_value.execute.return_value.data = [failed_record]

            result = retry_failed_exports()

            assert result["status"] == "ok"
            assert result["retried"] == 0
            assert result["skipped"] == 1
            mock_export_task.delay.assert_not_called()

    def test_retry_failed_exports_none_pending(self):
        """Test no action when no failed exports."""
        from app.services.dynamics.tasks import retry_failed_exports

        with patch("app.services.dynamics.tasks.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.lt.return_value.execute.return_value.data = []

            result = retry_failed_exports()

            assert result["status"] == "ok"
            assert result["retried"] == 0


class TestExportInvoiceToDynamicsTask:
    """Tests for invoice export Celery task."""

    def test_export_task_success(self):
        """Test successful invoice export task."""
        from app.services.dynamics.tasks import export_invoice_to_dynamics_task

        # Task imports from invoice_export module
        with patch("app.services.dynamics.invoice_export.export_invoice_to_dynamics") as mock_export:
            mock_export.return_value = {
                "status": "exported",
                "bc_purchase_invoice_id": "pi-uuid-123",
                "bc_document_number": "PI-00042",
            }

            result = export_invoice_to_dynamics_task(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "ok"
            assert result["bc_invoice_id"] == "pi-uuid-123"
            assert result["bc_invoice_number"] == "PI-00042"

    def test_export_task_skipped(self):
        """Test export task handles skipped status."""
        from app.services.dynamics.tasks import export_invoice_to_dynamics_task

        with patch("app.services.dynamics.invoice_export.export_invoice_to_dynamics") as mock_export:
            mock_export.return_value = {
                "status": "skipped",
                "reason": "export_disabled",
            }

            result = export_invoice_to_dynamics_task(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "skipped"
            assert result["reason"] == "export_disabled"

    def test_export_task_error(self):
        """Test export task handles error status."""
        from app.services.dynamics.tasks import export_invoice_to_dynamics_task

        with patch("app.services.dynamics.invoice_export.export_invoice_to_dynamics") as mock_export:
            mock_export.return_value = {
                "status": "error",
                "error": "vendor_not_mapped",
            }

            result = export_invoice_to_dynamics_task(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "error"
            assert result["reason"] == "vendor_not_mapped"


class TestSyncHistoryHelpers:
    """Tests for sync history helper functions."""

    def test_create_sync_history(self):
        """Test creating sync history record."""
        from app.services.dynamics.tasks import _create_sync_history

        with patch("app.services.dynamics.tasks.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "history-uuid-123",
            }]

            result = _create_sync_history(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                sync_type="manual",
            )

            assert result == "history-uuid-123"
            mock_supabase.table.assert_called_with("dynamics_sync_history")

    def test_update_sync_history(self):
        """Test updating sync history record."""
        from app.services.dynamics.tasks import _update_sync_history

        with patch("app.services.dynamics.tasks.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            _update_sync_history(
                sync_id="history-uuid-123",
                status="completed",
                items_processed=10,
                items_succeeded=9,
                items_failed=1,
                error="One vendor failed",
            )

            mock_supabase.table.assert_called_with("dynamics_sync_history")
            mock_supabase.table.return_value.update.assert_called_once()

            # Check the update data
            update_call = mock_supabase.table.return_value.update.call_args
            update_data = update_call[0][0]
            assert update_data["status"] == "completed"
            assert update_data["items_processed"] == 10
            assert update_data["items_succeeded"] == 9
            assert update_data["items_failed"] == 1
