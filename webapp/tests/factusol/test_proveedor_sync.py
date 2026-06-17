"""
Tests for proveedor synchronization from Factusol to local contacts.

Tests cover:
- Field mapping from Factusol proveedor to contact
- Single proveedor sync
- Batch sync of all proveedores
- Proveedor mapping CRUD operations
- Sync history tracking
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call


class TestProveedorToContactData:
    """Tests for converting Factusol proveedor data to contact data."""

    def test_convert_all_fields(self, sample_factusol_proveedor):
        """Test all proveedor fields are converted correctly."""
        from app.services.factusol.proveedor_sync import _proveedor_to_contact_data

        contact_data = _proveedor_to_contact_data(sample_factusol_proveedor)

        assert contact_data["name"] == "Proveedor Ejemplo S.L."
        assert contact_data["tax_id"] == "B12345678"
        assert contact_data["address"] == "Calle Mayor 123, Piso 4"
        assert contact_data["city"] == "Madrid"
        assert contact_data["province"] == "Madrid"
        assert contact_data["postal_code"] == 28001  # Parsed to int
        assert contact_data["country"] == "Espana"
        assert contact_data["email"] == "contacto@proveedor.com"
        assert contact_data["contact_number"] == 912345678  # Parsed to int
        assert contact_data["verified"] is True

    def test_convert_with_commercial_name_fallback(self):
        """Test fallback to commercial name when fiscal name is empty."""
        from app.services.factusol.proveedor_sync import _proveedor_to_contact_data

        proveedor = {
            "CODPRO": "PROV001",
            "NOFPRO": "",  # Empty fiscal name
            "NOCPRO": "Nombre Comercial",
            "CIFPRO": "B12345678",
        }

        contact_data = _proveedor_to_contact_data(proveedor)

        # Should use commercial name as fallback
        assert contact_data["name"] == "Nombre Comercial"

    def test_convert_minimal_data(self):
        """Test conversion with minimal data (only required fields)."""
        from app.services.factusol.proveedor_sync import _proveedor_to_contact_data

        proveedor = {
            "CODPRO": "PROV001",
            "NOFPRO": "Proveedor Minimo",
        }

        contact_data = _proveedor_to_contact_data(proveedor)

        assert contact_data["name"] == "Proveedor Minimo"
        assert contact_data["verified"] is True

    def test_convert_postal_code_to_int(self):
        """Test postal code is converted to integer correctly."""
        from app.services.factusol.proveedor_sync import _proveedor_to_contact_data

        proveedor = {
            "CODPRO": "PROV001",
            "NOFPRO": "Test",
            "CPOPRO": "28001",  # String
        }

        contact_data = _proveedor_to_contact_data(proveedor)

        assert contact_data["postal_code"] == 28001
        assert isinstance(contact_data["postal_code"], int)

    def test_convert_phone_number_to_int(self):
        """Test phone number is converted to integer correctly."""
        from app.services.factusol.proveedor_sync import _proveedor_to_contact_data

        proveedor = {
            "CODPRO": "PROV001",
            "NOFPRO": "Test",
            "TELPRO": "+34 912 345 678",  # With spaces and prefix
        }

        contact_data = _proveedor_to_contact_data(proveedor)

        # Should extract only digits
        assert contact_data["contact_number"] == 34912345678


class TestParsePostalCode:
    """Tests for postal code parsing utility."""

    def test_parse_valid_postal_code(self):
        """Test parsing valid postal codes."""
        from app.services.factusol.proveedor_sync import _parse_postal_code

        assert _parse_postal_code("28001") == 28001
        assert _parse_postal_code("08001") == 8001

    def test_parse_postal_code_with_spaces(self):
        """Test parsing postal codes with spaces."""
        from app.services.factusol.proveedor_sync import _parse_postal_code

        assert _parse_postal_code("28 001") == 28001

    def test_parse_empty_postal_code(self):
        """Test parsing empty postal codes."""
        from app.services.factusol.proveedor_sync import _parse_postal_code

        assert _parse_postal_code("") is None
        assert _parse_postal_code(None) is None


class TestProveedorMappingCRUD:
    """Tests for proveedor mapping CRUD operations."""

    def test_get_proveedor_mapping(self, sample_proveedor_mapping):
        """Test getting mapping by proveedor codigo."""
        from app.services.factusol.proveedor_sync import get_proveedor_mapping

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_proveedor_mapping]

            result = get_proveedor_mapping(
                processor_id="proc-uuid-456",
                proveedor_codigo="PROV001",
            )

            assert result is not None
            assert result["factusol_proveedor_codigo"] == "PROV001"

    def test_get_proveedor_mapping_by_contact(self, sample_proveedor_mapping):
        """Test getting mapping by contact ID."""
        from app.services.factusol.proveedor_sync import get_proveedor_mapping_by_contact

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_proveedor_mapping]

            result = get_proveedor_mapping_by_contact(
                processor_id="proc-uuid-456",
                contact_id=100,
            )

            assert result is not None
            assert result["contact_id"] == 100

    def test_get_proveedor_mapping_not_found(self):
        """Test getting mapping that doesn't exist."""
        from app.services.factusol.proveedor_sync import get_proveedor_mapping

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

            result = get_proveedor_mapping(
                processor_id="proc-uuid-456",
                proveedor_codigo="UNKNOWN",
            )

            assert result is None

    def test_create_proveedor_mapping(self, sample_proveedor_mapping):
        """Test creating a new proveedor mapping."""
        from app.services.factusol.proveedor_sync import create_proveedor_mapping

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.insert.return_value.execute.return_value.data = [sample_proveedor_mapping]

            result = create_proveedor_mapping(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                proveedor_codigo="PROV001",
                proveedor_nombre="Proveedor Ejemplo S.L.",
                contact_id=100,
            )

            assert result is not None
            assert result["factusol_proveedor_codigo"] == "PROV001"

            # Verify insert was called with correct data
            call_args = mock_sb.table.return_value.insert.call_args
            insert_data = call_args[0][0]
            assert insert_data["processor_id"] == "proc-uuid-456"
            assert insert_data["factusol_proveedor_codigo"] == "PROV001"
            assert insert_data["contact_id"] == 100

    def test_update_proveedor_mapping(self, sample_proveedor_mapping):
        """Test updating a proveedor mapping."""
        from app.services.factusol.proveedor_sync import update_proveedor_mapping

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            updated = sample_proveedor_mapping.copy()
            updated["factusol_proveedor_nombre"] = "Updated Name"
            mock_sb.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [updated]

            result = update_proveedor_mapping(
                mapping_id="mapping-uuid-123",
                factusol_proveedor_nombre="Updated Name",
            )

            assert result is not None
            assert result["factusol_proveedor_nombre"] == "Updated Name"


class TestSyncSingleProveedor:
    """Tests for syncing a single proveedor."""

    def test_sync_single_proveedor_new(
        self,
        sample_factusol_proveedor,
        sample_contact,
    ):
        """Test syncing a new proveedor creates contact and mapping."""
        from app.services.factusol.proveedor_sync import sync_single_proveedor

        with patch("app.services.factusol.proveedor_sync.get_proveedor_mapping") as mock_get_mapping, \
             patch("app.services.factusol.proveedor_sync.ensure_contact") as mock_ensure_contact, \
             patch("app.services.factusol.proveedor_sync.create_proveedor_mapping") as mock_create_mapping:

            # No existing mapping
            mock_get_mapping.return_value = None

            # Mock contact creation - returns (contact_dict, is_new)
            mock_ensure_contact.return_value = (sample_contact, True)

            # Mock mapping creation
            mock_create_mapping.return_value = {
                "id": "new-mapping-id",
                "factusol_proveedor_codigo": "PROV001",
                "contact_id": 100,
            }

            success, is_new = sync_single_proveedor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                proveedor=sample_factusol_proveedor,
            )

            assert success is True
            assert is_new is True

            # Verify contact was created
            mock_ensure_contact.assert_called_once()

    def test_sync_single_proveedor_existing(
        self,
        sample_factusol_proveedor,
        sample_proveedor_mapping,
        sample_contact,
    ):
        """Test syncing an existing proveedor updates contact."""
        from app.services.factusol.proveedor_sync import sync_single_proveedor

        with patch("app.services.factusol.proveedor_sync.get_proveedor_mapping") as mock_get_mapping, \
             patch("app.services.factusol.proveedor_sync.ensure_contact") as mock_ensure_contact, \
             patch("app.services.factusol.proveedor_sync.update_proveedor_mapping") as mock_update_mapping:

            # Existing mapping
            mock_get_mapping.return_value = sample_proveedor_mapping

            # Mock contact update (not new) - returns (contact_dict, is_new)
            mock_ensure_contact.return_value = (sample_contact, False)

            # Mock mapping update
            mock_update_mapping.return_value = sample_proveedor_mapping

            success, is_new = sync_single_proveedor(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                proveedor=sample_factusol_proveedor,
            )

            assert success is True
            assert is_new is False

    def test_sync_single_proveedor_no_code(self):
        """Test syncing proveedor without CODPRO fails."""
        from app.services.factusol.proveedor_sync import sync_single_proveedor

        proveedor = {
            "NOFPRO": "Proveedor Sin Codigo",
        }

        success, is_new = sync_single_proveedor(
            processor_id="proc-uuid-456",
            owner_id="owner-uuid-789",
            proveedor=proveedor,
        )

        assert success is False
        assert is_new is False


class TestSyncHistory:
    """Tests for sync history management."""

    def test_create_sync_history(self):
        """Test creating a sync history record."""
        from app.services.factusol.proveedor_sync import create_sync_history

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "history-uuid-123",
                "sync_type": "manual",
                "status": "started",
            }]

            result = create_sync_history(
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
                sync_type="manual",
            )

            # Returns the ID string
            assert result == "history-uuid-123"

    def test_update_sync_history(self):
        """Test updating a sync history record."""
        from app.services.factusol.proveedor_sync import update_sync_history

        with patch("app.services.factusol.proveedor_sync._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            mock_sb.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [{
                "id": "history-uuid-123",
                "status": "completed",
            }]

            result = update_sync_history(
                sync_id="history-uuid-123",
                status="completed",
                items_processed=10,
                items_succeeded=10,
                items_failed=0,
            )

            assert result is True


class TestSyncResultDataclass:
    """Tests for SyncResult dataclass."""

    def test_sync_result_defaults(self):
        """Test SyncResult default values."""
        from app.services.factusol.proveedor_sync import SyncResult

        result = SyncResult()

        assert result.total == 0
        assert result.synced == 0
        assert result.created == 0
        assert result.updated == 0
        assert result.failed == 0
        assert result.errors == []

    def test_sync_result_to_dict(self):
        """Test SyncResult to_dict method."""
        from app.services.factusol.proveedor_sync import SyncResult

        result = SyncResult(
            total=10,
            synced=8,
            created=5,
            updated=3,
            failed=2,
            errors=["Error 1", "Error 2"],
        )

        d = result.to_dict()

        assert d["total"] == 10
        assert d["synced"] == 8
        assert d["created"] == 5
        assert d["updated"] == 3
        assert d["failed"] == 2
        assert len(d["errors"]) == 2

    def test_sync_result_errors_limited(self):
        """Test SyncResult limits errors in to_dict."""
        from app.services.factusol.proveedor_sync import SyncResult

        # Create 15 errors
        errors = [f"Error {i}" for i in range(15)]
        result = SyncResult(errors=errors)

        d = result.to_dict()

        # Should be limited to 10
        assert len(d["errors"]) == 10
