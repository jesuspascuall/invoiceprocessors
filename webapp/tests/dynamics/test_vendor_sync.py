"""
Tests for vendor synchronization from Dynamics 365 Business Central.

Tests cover:
- Single vendor sync (webhook-triggered)
- Full vendor sync (manual)
- Vendor reconciliation (daily cron)
- Vendor to contact mapping
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call


class TestVendorToContactMapping:
    """Tests for mapping BC vendor fields to contact fields."""

    def test_vendor_to_contact_data_basic_fields(self, sample_bc_vendor):
        """Test basic field mapping from vendor to contact."""
        from app.services.dynamics.vendor_sync import _vendor_to_contact_data

        contact_data = _vendor_to_contact_data(sample_bc_vendor)

        assert contact_data["name"] == "Proveedor Ejemplo S.L."
        assert contact_data["tax_id"] == "B12345678"
        assert contact_data["city"] == "Madrid"
        assert contact_data["province"] == "Madrid"
        assert contact_data["country"] == "ES"
        assert contact_data["email"] == "contacto@proveedor.com"

    def test_vendor_to_contact_address_concatenation(self, sample_bc_vendor):
        """Test that addressLine1 and addressLine2 are concatenated."""
        from app.services.dynamics.vendor_sync import _vendor_to_contact_data

        contact_data = _vendor_to_contact_data(sample_bc_vendor)

        # Should combine "Calle Mayor 123" + "Piso 4"
        assert "Calle Mayor 123" in contact_data["address"]
        assert "Piso 4" in contact_data["address"]

    def test_vendor_to_contact_address_single_line(self, sample_bc_vendor):
        """Test address with only line 1."""
        from app.services.dynamics.vendor_sync import _vendor_to_contact_data

        vendor = sample_bc_vendor.copy()
        vendor["addressLine2"] = ""

        contact_data = _vendor_to_contact_data(vendor)

        assert contact_data["address"] == "Calle Mayor 123"

    def test_vendor_to_contact_postal_code_parsing(self, sample_bc_vendor):
        """Test postal code is parsed to integer."""
        from app.services.dynamics.vendor_sync import _parse_postal_code

        assert _parse_postal_code("28001") == 28001
        assert _parse_postal_code("08001") == 8001
        assert _parse_postal_code("E1 6AN") == 16  # UK postcode
        assert _parse_postal_code(None) is None
        assert _parse_postal_code("") is None

    def test_vendor_to_contact_empty_fields(self):
        """Test handling of empty vendor fields."""
        from app.services.dynamics.vendor_sync import _vendor_to_contact_data

        vendor = {
            "id": "test-id",
            "displayName": "Test Vendor",
        }

        contact_data = _vendor_to_contact_data(vendor)

        assert contact_data["name"] == "Test Vendor"
        assert "email" not in contact_data
        assert "tax_id" not in contact_data


class TestGetVendorMapping:
    """Tests for vendor mapping retrieval."""

    def test_get_vendor_mapping_found(self, mock_supabase, sample_vendor_mapping):
        """Test getting existing vendor mapping."""
        from app.services.dynamics.vendor_sync import get_vendor_mapping

        # Setup mock
        mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_vendor_mapping]

        result = get_vendor_mapping(
            processor_id="proc-uuid-456",
            bc_vendor_id="b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
        )

        assert result is not None
        assert result["bc_vendor_id"] == "b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c"
        assert result["contact_id"] == 100

    def test_get_vendor_mapping_not_found(self, mock_supabase):
        """Test getting non-existent vendor mapping."""
        from app.services.dynamics.vendor_sync import get_vendor_mapping

        mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

        result = get_vendor_mapping(
            processor_id="proc-uuid-456",
            bc_vendor_id="nonexistent-id",
        )

        assert result is None

    def test_get_vendor_mapping_by_contact(self, mock_supabase, sample_vendor_mapping):
        """Test getting vendor mapping by contact ID."""
        from app.services.dynamics.vendor_sync import get_vendor_mapping_by_contact

        mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_vendor_mapping]

        result = get_vendor_mapping_by_contact(
            processor_id="proc-uuid-456",
            contact_id=100,
        )

        assert result is not None
        assert result["contact_id"] == 100


class TestSyncSingleVendor:
    """Tests for single vendor synchronization (webhook-triggered)."""

    def test_sync_single_vendor_create_new(
        self,
        sample_bc_vendor,
        sample_dynamics_config,
    ):
        """Test syncing a new vendor creates contact and mapping."""
        from app.services.dynamics.vendor_sync import sync_single_vendor

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_vendor_mapping") as mock_get_mapping, \
             patch("app.services.dynamics.vendor_sync.create_contact_from_vendor") as mock_create_contact, \
             patch("app.services.dynamics.vendor_sync.create_vendor_mapping") as mock_create_mapping, \
             patch("app.services.dynamics.vendor_sync.increment_sync_stats"):

            mock_config.return_value = sample_dynamics_config
            mock_get_mapping.return_value = None  # No existing mapping

            # Setup API client mock
            mock_client = MagicMock()
            mock_client.get_vendor.return_value = sample_bc_vendor
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            mock_create_contact.return_value = (100, True)  # (contact_id, is_new)

            result = sync_single_vendor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                bc_vendor_id="b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
                change_type="created",
                use_service_role=True,
            )

            assert result["status"] == "created"
            assert result["contact_id"] == 100
            mock_create_contact.assert_called_once()
            mock_create_mapping.assert_called_once()

    def test_sync_single_vendor_update_existing(
        self,
        sample_bc_vendor,
        sample_dynamics_config,
        sample_vendor_mapping,
    ):
        """Test syncing an existing vendor updates contact."""
        from app.services.dynamics.vendor_sync import sync_single_vendor

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_vendor_mapping") as mock_get_mapping, \
             patch("app.services.dynamics.vendor_sync.update_contact_from_vendor") as mock_update_contact, \
             patch("app.services.dynamics.vendor_sync.update_vendor_mapping") as mock_update_mapping, \
             patch("app.services.dynamics.vendor_sync.increment_sync_stats"):

            mock_config.return_value = sample_dynamics_config
            mock_get_mapping.return_value = sample_vendor_mapping

            mock_client = MagicMock()
            mock_client.get_vendor.return_value = sample_bc_vendor
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            result = sync_single_vendor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                bc_vendor_id="b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
                change_type="updated",
                use_service_role=True,
            )

            assert result["status"] == "updated"
            assert result["contact_id"] == 100
            mock_update_contact.assert_called_once()
            mock_update_mapping.assert_called_once()

    def test_sync_single_vendor_deleted(
        self,
        sample_dynamics_config,
    ):
        """Test handling deleted vendor."""
        from app.services.dynamics.vendor_sync import sync_single_vendor

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.mark_vendor_deleted") as mock_mark_deleted:

            mock_config.return_value = sample_dynamics_config
            mock_mark_deleted.return_value = True

            result = sync_single_vendor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                bc_vendor_id="b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
                change_type="deleted",
                use_service_role=True,
            )

            assert result["status"] == "deleted"
            mock_mark_deleted.assert_called_once()

    def test_sync_single_vendor_no_config(self):
        """Test sync fails gracefully when no config exists."""
        from app.services.dynamics.vendor_sync import sync_single_vendor

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config:
            mock_config.return_value = None

            result = sync_single_vendor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                bc_vendor_id="test-id",
                change_type="created",
            )

            assert result["status"] == "error"
            assert "Configuration not found" in result["error"]

    def test_sync_single_vendor_no_company(self, sample_dynamics_config):
        """Test sync fails when no company is selected."""
        from app.services.dynamics.vendor_sync import sync_single_vendor

        config_no_company = sample_dynamics_config.copy()
        config_no_company["company_id"] = None

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config:
            mock_config.return_value = config_no_company

            result = sync_single_vendor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                bc_vendor_id="test-id",
                change_type="created",
            )

            assert result["status"] == "error"
            assert "Company not selected" in result["error"]


class TestSyncAllVendors:
    """Tests for full vendor synchronization."""

    def test_sync_all_vendors_success(
        self,
        sample_bc_vendor_list,
        sample_dynamics_config,
    ):
        """Test syncing all vendors from BC."""
        from app.services.dynamics.vendor_sync import sync_all_vendors

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_vendor_mapping") as mock_get_mapping, \
             patch("app.services.dynamics.vendor_sync.create_contact_from_vendor") as mock_create, \
             patch("app.services.dynamics.vendor_sync.create_vendor_mapping") as mock_create_mapping, \
             patch("app.services.dynamics.vendor_sync.increment_sync_stats"), \
             patch("app.services.dynamics.vendor_sync.update_last_sync_time"):

            mock_config.return_value = sample_dynamics_config
            mock_get_mapping.return_value = None  # No existing mappings

            mock_client = MagicMock()
            mock_client.get_all_vendors.return_value = iter(sample_bc_vendor_list)
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            mock_create.return_value = (100, True)

            result = sync_all_vendors(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                use_service_role=True,
            )

            assert result["status"] == "completed"
            assert result["total"] == 2
            assert result["created"] == 2
            assert result["errors"] == 0

    def test_sync_all_vendors_partial_failure(
        self,
        sample_bc_vendor_list,
        sample_dynamics_config,
    ):
        """Test sync continues on individual vendor errors."""
        from app.services.dynamics.vendor_sync import sync_all_vendors

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_vendor_mapping") as mock_get_mapping, \
             patch("app.services.dynamics.vendor_sync.create_contact_from_vendor") as mock_create, \
             patch("app.services.dynamics.vendor_sync.create_vendor_mapping"), \
             patch("app.services.dynamics.vendor_sync.increment_sync_stats"), \
             patch("app.services.dynamics.vendor_sync.update_last_sync_time"):

            mock_config.return_value = sample_dynamics_config
            mock_get_mapping.return_value = None

            mock_client = MagicMock()
            mock_client.get_all_vendors.return_value = iter(sample_bc_vendor_list)
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            # First call succeeds, second fails
            mock_create.side_effect = [(100, True), Exception("Contact creation failed")]

            result = sync_all_vendors(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "partial"
            assert result["total"] == 2
            assert result["created"] == 1
            assert result["errors"] == 1
            assert len(result["error_details"]) == 1


class TestReconcileVendors:
    """Tests for vendor reconciliation (daily cron)."""

    def test_reconcile_vendors_finds_new(
        self,
        sample_bc_vendor_list,
        sample_dynamics_config,
    ):
        """Test reconciliation detects new vendors in BC."""
        from app.services.dynamics.vendor_sync import reconcile_vendors

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_all_vendor_mappings") as mock_mappings, \
             patch("app.services.dynamics.vendor_sync.create_contact_from_vendor") as mock_create, \
             patch("app.services.dynamics.vendor_sync.create_vendor_mapping"), \
             patch("app.services.dynamics.vendor_sync.increment_sync_stats"), \
             patch("app.services.dynamics.vendor_sync.update_last_sync_time"):

            mock_config.return_value = sample_dynamics_config
            mock_mappings.return_value = []  # No existing mappings

            mock_client = MagicMock()
            mock_client.get_all_vendors.return_value = iter(sample_bc_vendor_list)
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            mock_create.return_value = (100, True)

            result = reconcile_vendors(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                use_service_role=True,
            )

            assert result["status"] == "completed"
            assert result["new_vendors"] == 2

    def test_reconcile_vendors_detects_deleted(
        self,
        sample_dynamics_config,
        sample_vendor_mapping,
    ):
        """Test reconciliation detects deleted vendors in BC."""
        from app.services.dynamics.vendor_sync import reconcile_vendors

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_all_vendor_mappings") as mock_mappings, \
             patch("app.services.dynamics.vendor_sync.mark_vendor_deleted") as mock_delete, \
             patch("app.services.dynamics.vendor_sync.update_last_sync_time"):

            mock_config.return_value = sample_dynamics_config
            mock_mappings.return_value = [sample_vendor_mapping]  # One existing mapping

            mock_client = MagicMock()
            mock_client.get_all_vendors.return_value = iter([])  # BC has no vendors
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            result = reconcile_vendors(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "completed"
            assert result["deleted_vendors"] == 1
            mock_delete.assert_called_once()

    def test_reconcile_vendors_detects_updates(
        self,
        sample_bc_vendor,
        sample_dynamics_config,
        sample_vendor_mapping,
    ):
        """Test reconciliation detects modified vendors."""
        from app.services.dynamics.vendor_sync import reconcile_vendors

        # Vendor in BC has newer lastModifiedDateTime
        updated_vendor = sample_bc_vendor.copy()
        updated_vendor["lastModifiedDateTime"] = "2026-01-26T12:00:00Z"

        # Mapping has older timestamp
        old_mapping = sample_vendor_mapping.copy()
        old_mapping["bc_last_modified"] = "2026-01-20T10:30:00Z"

        with patch("app.services.dynamics.vendor_sync.get_dynamics_config_by_processor") as mock_config, \
             patch("app.services.dynamics.vendor_sync.DynamicsAPIClient") as mock_client_class, \
             patch("app.services.dynamics.vendor_sync.get_all_vendor_mappings") as mock_mappings, \
             patch("app.services.dynamics.vendor_sync.update_contact_from_vendor") as mock_update, \
             patch("app.services.dynamics.vendor_sync.update_vendor_mapping"), \
             patch("app.services.dynamics.vendor_sync.increment_sync_stats"), \
             patch("app.services.dynamics.vendor_sync.update_last_sync_time"):

            mock_config.return_value = sample_dynamics_config
            mock_mappings.return_value = [old_mapping]

            mock_client = MagicMock()
            mock_client.get_all_vendors.return_value = iter([updated_vendor])
            mock_client_class.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_class.return_value.__exit__ = MagicMock(return_value=False)

            result = reconcile_vendors(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "completed"
            assert result["updated_vendors"] == 1
            mock_update.assert_called_once()


class TestMarkVendorDeleted:
    """Tests for soft-deleting vendor mappings."""

    def test_mark_vendor_deleted_success(self, mock_supabase, sample_vendor_mapping):
        """Test marking vendor as deleted."""
        from app.services.dynamics.vendor_sync import mark_vendor_deleted

        # Mock get_vendor_mapping
        with patch("app.services.dynamics.vendor_sync.get_vendor_mapping") as mock_get, \
             patch("app.services.dynamics.vendor_sync.update_vendor_mapping") as mock_update:

            mock_get.return_value = sample_vendor_mapping
            mock_update.return_value = {"bc_deleted": True}

            result = mark_vendor_deleted(
                processor_id="proc-uuid-456",
                bc_vendor_id="b1a6e8c7-4f3d-4e2b-9a8c-1d2e3f4a5b6c",
            )

            assert result is True
            mock_update.assert_called_once()
            call_args = mock_update.call_args
            assert call_args[0][1] == {"bc_deleted": True}

    def test_mark_vendor_deleted_not_found(self, mock_supabase):
        """Test marking non-existent vendor."""
        from app.services.dynamics.vendor_sync import mark_vendor_deleted

        with patch("app.services.dynamics.vendor_sync.get_vendor_mapping") as mock_get:
            mock_get.return_value = None

            result = mark_vendor_deleted(
                processor_id="proc-uuid-456",
                bc_vendor_id="nonexistent-id",
            )

            assert result is False
