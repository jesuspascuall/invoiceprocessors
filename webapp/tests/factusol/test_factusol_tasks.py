"""
Tests for Factusol Celery task helper functions.

Note: Testing Celery tasks directly is complex. These tests focus on the
underlying logic that can be unit tested without the Celery infrastructure.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch


class TestIsRetryableError:
    """Tests for error retryability check."""

    def test_retryable_errors(self):
        """Test retryable error codes."""
        from app.services.factusol.factura_export import is_retryable_error

        assert is_retryable_error("api_error") is True
        assert is_retryable_error("unexpected_error") is True
        assert is_retryable_error("connection_timeout") is True
        assert is_retryable_error(None) is True

    def test_non_retryable_errors(self):
        """Test non-retryable error codes."""
        from app.services.factusol.factura_export import is_retryable_error

        assert is_retryable_error("proveedor_not_mapped") is False
        assert is_retryable_error("no_contact") is False
        assert is_retryable_error("invoice_not_found") is False


class TestGetAllEnabledConfigs:
    """Tests for getting enabled configs for cron jobs."""

    def test_get_all_enabled_configs(self, sample_factusol_config):
        """Test getting all enabled Factusol configs."""
        from app.services.factusol.config import get_all_enabled_configs

        with patch("app.services.factusol.config.supabase_client_service_role") as mock_sb:
            mock_instance = MagicMock()
            mock_sb.return_value = mock_instance

            # Setup mock chain - query.eq("enabled", True).execute()
            mock_query = MagicMock()
            mock_instance.table.return_value.select.return_value = mock_query
            mock_query.eq.return_value = mock_query
            mock_query.execute.return_value.data = [sample_factusol_config]

            result = get_all_enabled_configs()

            assert len(result) == 1
            assert result[0]["processor_id"] == "proc-uuid-456"

    def test_get_all_enabled_configs_empty(self):
        """Test getting configs when none are enabled."""
        from app.services.factusol.config import get_all_enabled_configs

        with patch("app.services.factusol.config.supabase_client_service_role") as mock_sb:
            mock_instance = MagicMock()
            mock_sb.return_value = mock_instance

            mock_query = MagicMock()
            mock_instance.table.return_value.select.return_value = mock_query
            mock_query.eq.return_value = mock_query
            mock_query.execute.return_value.data = []

            result = get_all_enabled_configs()

            assert result == []


class TestGetFailedExportsForRetry:
    """Tests for getting failed exports that can be retried."""

    def test_get_failed_exports(self, sample_export_record_failed):
        """Test getting failed exports for retry."""
        from app.services.factusol.factura_export import get_failed_exports

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            # Setup mock chain
            mock_query = MagicMock()
            mock_sb.table.return_value.select.return_value = mock_query
            mock_query.eq.return_value = mock_query
            mock_query.lt.return_value = mock_query
            mock_query.order.return_value = mock_query
            mock_query.limit.return_value = mock_query
            mock_query.execute.return_value.data = [sample_export_record_failed]

            result = get_failed_exports(
                processor_id="proc-uuid-456",
                max_attempts=3,
                limit=10,
            )

            assert len(result) == 1
            assert result[0]["status"] == "failed"

    def test_get_failed_exports_empty(self):
        """Test getting failed exports when none exist."""
        from app.services.factusol.factura_export import get_failed_exports

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            mock_query = MagicMock()
            mock_sb.table.return_value.select.return_value = mock_query
            mock_query.eq.return_value = mock_query
            mock_query.lt.return_value = mock_query
            mock_query.order.return_value = mock_query
            mock_query.limit.return_value = mock_query
            mock_query.execute.return_value.data = []

            result = get_failed_exports()

            assert result == []


class TestIncrementSyncStats:
    """Tests for incrementing sync statistics."""

    def test_increment_proveedores_synced(self, sample_factusol_config):
        """Test incrementing proveedor sync count."""
        from app.services.factusol.config import increment_sync_stats

        with patch("app.services.factusol.config.supabase_client_service_role") as mock_sb:
            mock_instance = MagicMock()
            mock_sb.return_value = mock_instance

            # Mock RPC call
            mock_instance.rpc.return_value.execute.return_value.data = None

            result = increment_sync_stats(
                processor_id="proc-uuid-456",
                proveedores_synced=5,
            )

            # Should call RPC or update
            assert result is True

    def test_increment_facturas_exported(self, sample_factusol_config):
        """Test incrementing factura export count."""
        from app.services.factusol.config import increment_sync_stats

        with patch("app.services.factusol.config.supabase_client_service_role") as mock_sb:
            mock_instance = MagicMock()
            mock_sb.return_value = mock_instance

            mock_instance.rpc.return_value.execute.return_value.data = None

            result = increment_sync_stats(
                processor_id="proc-uuid-456",
                facturas_exported=1,
            )

            assert result is True


class TestUpdateLastSyncTime:
    """Tests for updating last sync timestamps."""

    def test_update_proveedor_sync_time(self):
        """Test updating last proveedor sync time."""
        from app.services.factusol.config import update_last_sync_time

        with patch("app.services.factusol.config.supabase_client_service_role") as mock_sb:
            mock_instance = MagicMock()
            mock_sb.return_value = mock_instance

            mock_instance.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [{}]

            result = update_last_sync_time(
                processor_id="proc-uuid-456",
                sync_type="proveedor",
            )

            assert result is True

    def test_update_factura_export_time(self):
        """Test updating last factura export time."""
        from app.services.factusol.config import update_last_sync_time

        with patch("app.services.factusol.config.supabase_client_service_role") as mock_sb:
            mock_instance = MagicMock()
            mock_sb.return_value = mock_instance

            mock_instance.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [{}]

            result = update_last_sync_time(
                processor_id="proc-uuid-456",
                sync_type="factura",
            )

            assert result is True
