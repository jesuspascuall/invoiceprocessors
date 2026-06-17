"""
Tests for invoice export to Dynamics 365 Business Central.

Tests cover:
- Export invoice to BC as Purchase Invoice
- Payload construction and field mapping
- Error handling (vendor not mapped, API errors)
- Export status tracking
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call


class TestBuildPurchaseInvoicePayload:
    """Tests for building the BC Purchase Invoice payload."""

    def test_build_payload_basic_fields(self, sample_invoice, sample_invoice_items):
        """Test basic invoice fields are mapped correctly."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        payload = _build_purchase_invoice_payload(
            invoice=sample_invoice,
            items=sample_invoice_items,
            vendor_id="vendor-uuid-123",
            config={"company_id": "company-uuid"},
        )

        assert payload["vendorId"] == "vendor-uuid-123"
        assert payload["vendorInvoiceNumber"] == "FAC-2026-0001"
        assert payload["currencyCode"] == "EUR"

    def test_build_payload_date_format_dd_mm_yyyy(self, sample_invoice, sample_invoice_items):
        """Test dd/mm/yyyy date format is converted to yyyy-mm-dd."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        payload = _build_purchase_invoice_payload(
            invoice=sample_invoice,
            items=sample_invoice_items,
            vendor_id="vendor-uuid-123",
            config={},
        )

        # 15/01/2026 -> 2026-01-15
        assert payload["invoiceDate"] == "2026-01-15"
        assert payload["dueDate"] == "2026-02-15"

    def test_build_payload_date_format_iso(self, sample_invoice, sample_invoice_items):
        """Test ISO date format is handled correctly."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        invoice = sample_invoice.copy()
        invoice["issue_date"] = "2026-01-15"
        invoice["due_date"] = "2026-02-15"

        payload = _build_purchase_invoice_payload(
            invoice=invoice,
            items=sample_invoice_items,
            vendor_id="vendor-uuid-123",
            config={},
        )

        assert payload["invoiceDate"] == "2026-01-15"
        assert payload["dueDate"] == "2026-02-15"

    def test_build_payload_invoice_lines(self, sample_invoice, sample_invoice_items):
        """Test invoice items are converted to purchase invoice lines."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        payload = _build_purchase_invoice_payload(
            invoice=sample_invoice,
            items=sample_invoice_items,
            vendor_id="vendor-uuid-123",
            config={},
        )

        assert "purchaseInvoiceLines" in payload
        lines = payload["purchaseInvoiceLines"]
        assert len(lines) == 1

        line = lines[0]
        assert line["sequence"] == 1
        assert line["description"] == "Servicio de consultoría"
        assert line["quantity"] == 10.0
        assert line["directUnitCost"] == 100.00
        assert line["lineAmount"] == 1000.00

    def test_build_payload_multiple_lines(self, sample_invoice):
        """Test multiple invoice lines."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        items = [
            {
                "line_number": 1,
                "description": "Item 1",
                "quantity": 5,
                "net_price": 100.00,
                "net_total": 500.00,
            },
            {
                "line_number": 2,
                "description": "Item 2",
                "quantity": 2,
                "net_price": 250.00,
                "net_total": 500.00,
            },
        ]

        payload = _build_purchase_invoice_payload(
            invoice=sample_invoice,
            items=items,
            vendor_id="vendor-uuid-123",
            config={},
        )

        lines = payload["purchaseInvoiceLines"]
        assert len(lines) == 2
        assert lines[0]["sequence"] == 1
        assert lines[1]["sequence"] == 2
        assert lines[0]["description"] == "Item 1"
        assert lines[1]["description"] == "Item 2"

    def test_build_payload_no_items(self, sample_invoice):
        """Test invoice without items (header only)."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        payload = _build_purchase_invoice_payload(
            invoice=sample_invoice,
            items=[],
            vendor_id="vendor-uuid-123",
            config={},
        )

        assert "purchaseInvoiceLines" not in payload

    def test_build_payload_with_custom_field_mappings(self, sample_invoice, sample_invoice_items):
        """Test custom field mappings are applied."""
        from app.services.dynamics.invoice_export import _build_purchase_invoice_payload

        # Patch at the source module since it's a lazy import from .field_mapping
        with patch("app.services.dynamics.field_mapping.get_mapped_fields_for_export") as mock_mapping:
            mock_mapping.return_value = {
                "header_fields": {
                    "x_ProjectCode": "PROJ-2026-001",
                    "x_CostCenter": "CC-MARKETING",
                },
                "line_fields": [],
            }

            payload = _build_purchase_invoice_payload(
                invoice=sample_invoice,
                items=sample_invoice_items,
                vendor_id="vendor-uuid-123",
                config={},
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert payload["x_ProjectCode"] == "PROJ-2026-001"
            assert payload["x_CostCenter"] == "CC-MARKETING"


class TestFormatDateForBC:
    """Tests for date formatting utility."""

    def test_format_date_dd_mm_yyyy(self):
        """Test dd/mm/yyyy format."""
        from app.services.dynamics.invoice_export import _format_date_for_bc

        assert _format_date_for_bc("15/01/2026") == "2026-01-15"
        assert _format_date_for_bc("01/12/2025") == "2025-12-01"

    def test_format_date_iso_string(self):
        """Test ISO format string."""
        from app.services.dynamics.invoice_export import _format_date_for_bc

        assert _format_date_for_bc("2026-01-15") == "2026-01-15"
        assert _format_date_for_bc("2026-01-15T10:30:00Z") == "2026-01-15"

    def test_format_date_datetime_object(self):
        """Test datetime object."""
        from app.services.dynamics.invoice_export import _format_date_for_bc

        dt = datetime(2026, 1, 15, 10, 30, 0)
        assert _format_date_for_bc(dt) == "2026-01-15"

    def test_format_date_empty(self):
        """Test empty/None values."""
        from app.services.dynamics.invoice_export import _format_date_for_bc

        assert _format_date_for_bc(None) == ""
        assert _format_date_for_bc("") == ""

    def test_format_date_two_digit_year(self):
        """Test two-digit year handling."""
        from app.services.dynamics.invoice_export import _format_date_for_bc

        assert _format_date_for_bc("15/01/26") == "2026-01-15"
        assert _format_date_for_bc("15/01/99") == "1999-01-15"


class TestExportInvoiceToDynamics:
    """Tests for the main export function."""

    def test_export_invoice_success(
        self,
        sample_invoice,
        sample_invoice_items,
        sample_dynamics_config,
        sample_vendor_mapping,
        sample_bc_purchase_invoice_response,
    ):
        """Test successful invoice export."""
        from app.services.dynamics.invoice_export import export_invoice_to_dynamics

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb, \
             patch("app.services.dynamics.invoice_export.get_dynamics_config") as mock_config, \
             patch("app.services.dynamics.invoice_export.DynamicsAPIClient") as mock_client_class:

            # Setup Supabase mocks
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            # Mock export record retrieval/creation
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
            mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "export-uuid-123",
                "status": "pending",
                "export_attempts": 0,
            }]

            # Mock invoice retrieval
            mock_supabase.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = sample_invoice

            # Mock invoice items retrieval
            mock_supabase.table.return_value.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_invoice_items

            # Mock vendor mapping retrieval
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [sample_vendor_mapping]

            mock_config.return_value = sample_dynamics_config

            # Mock BC API client
            mock_client = MagicMock()
            mock_client.create_purchase_invoice.return_value = sample_bc_purchase_invoice_response
            mock_client_class.return_value = mock_client

            result = export_invoice_to_dynamics(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "exported"
            assert result["bc_purchase_invoice_id"] == "pi-uuid-abc123"
            assert result["bc_document_number"] == "PI-00042"

    def test_export_invoice_already_exported(
        self,
        sample_dynamics_config,
    ):
        """Test export skips already exported invoices."""
        from app.services.dynamics.invoice_export import export_invoice_to_dynamics

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            # Mock existing export record with status "exported"
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
                "id": "export-uuid-123",
                "status": "exported",
                "bc_purchase_invoice_id": "existing-pi-id",
                "bc_document_number": "PI-00001",
            }]

            result = export_invoice_to_dynamics(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "exported"
            assert result["bc_purchase_invoice_id"] == "existing-pi-id"

    def test_export_invoice_vendor_not_mapped(
        self,
        sample_invoice,
        sample_dynamics_config,
    ):
        """Test export fails when vendor is not mapped."""
        from app.services.dynamics.invoice_export import export_invoice_to_dynamics

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb, \
             patch("app.services.dynamics.invoice_export.get_dynamics_config") as mock_config:

            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            # Mock export record creation
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
            mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "export-uuid-123",
                "status": "pending",
                "export_attempts": 0,
            }]

            # Mock invoice retrieval
            mock_supabase.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = sample_invoice

            # Mock empty vendor mapping
            def side_effect_select(*args, **kwargs):
                result = MagicMock()
                if "dynamics_vendor_mapping" in str(args) or mock_supabase.table.call_args and "dynamics_vendor_mapping" in str(mock_supabase.table.call_args):
                    result.eq.return_value.eq.return_value.execute.return_value.data = []
                return result

            mock_config.return_value = sample_dynamics_config

            # Setup complex mock chain for vendor mapping
            vendor_mock = MagicMock()
            vendor_mock.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []

            call_count = [0]
            original_table = mock_supabase.table

            def table_side_effect(name):
                if name == "dynamics_vendor_mapping":
                    return vendor_mock
                return original_table.return_value

            mock_supabase.table.side_effect = table_side_effect

            result = export_invoice_to_dynamics(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "error"
            assert "vendor_not_mapped" in result["error"]

    def test_export_invoice_export_disabled(
        self,
        sample_dynamics_config,
    ):
        """Test export skips when export is disabled."""
        from app.services.dynamics.invoice_export import export_invoice_to_dynamics

        disabled_config = sample_dynamics_config.copy()
        disabled_config["invoice_export_enabled"] = False

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb, \
             patch("app.services.dynamics.invoice_export.get_dynamics_config") as mock_config:

            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
            mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "export-uuid-123",
                "status": "pending",
            }]

            mock_config.return_value = disabled_config

            result = export_invoice_to_dynamics(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "skipped"
            assert result["reason"] == "export_disabled"

    def test_export_invoice_no_contact(
        self,
        sample_dynamics_config,
    ):
        """Test export fails when invoice has no contact."""
        from app.services.dynamics.invoice_export import export_invoice_to_dynamics

        invoice_no_contact = {
            "id": 1001,
            "invoice_number": "FAC-2026-0001",
            "contact_id": None,  # No contact
        }

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb, \
             patch("app.services.dynamics.invoice_export.get_dynamics_config") as mock_config:

            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
            mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "export-uuid-123",
                "status": "pending",
            }]
            mock_supabase.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = invoice_no_contact

            mock_config.return_value = sample_dynamics_config

            result = export_invoice_to_dynamics(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["status"] == "error"
            assert result["error"] == "no_contact"


class TestGetExportStatus:
    """Tests for export status retrieval."""

    def test_get_export_status_found(self, sample_export_record):
        """Test getting export status."""
        from app.services.dynamics.invoice_export import get_export_status

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [sample_export_record]

            result = get_export_status(invoice_id="1001")

            assert result is not None
            assert result["status"] == "pending"
            assert result["invoice_id"] == 1001

    def test_get_export_status_not_found(self):
        """Test getting status for non-exported invoice."""
        from app.services.dynamics.invoice_export import get_export_status

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []

            result = get_export_status(invoice_id="9999")

            assert result is None


class TestGetPendingExports:
    """Tests for getting pending exports for retry."""

    def test_get_pending_exports(self, sample_export_record):
        """Test getting failed exports for retry."""
        from app.services.dynamics.invoice_export import get_pending_exports

        failed_record = sample_export_record.copy()
        failed_record["status"] = "failed"
        failed_record["export_attempts"] = 1
        failed_record["error_message"] = "Network error"

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.lt.return_value.execute.return_value.data = [failed_record]

            result = get_pending_exports(status="failed", max_attempts=3)

            assert len(result) == 1
            assert result[0]["status"] == "failed"
            assert result[0]["export_attempts"] == 1

    def test_get_pending_exports_empty(self):
        """Test getting pending exports when none exist."""
        from app.services.dynamics.invoice_export import get_pending_exports

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.select.return_value.eq.return_value.lt.return_value.execute.return_value.data = []

            result = get_pending_exports()

            assert result == []


class TestCreateExportRecord:
    """Tests for creating export records."""

    def test_create_export_record(self):
        """Test creating a new export record."""
        from app.services.dynamics.invoice_export import create_export_record

        with patch("app.services.dynamics.invoice_export.supabase_client") as mock_sb:
            mock_supabase = MagicMock()
            mock_sb.return_value = mock_supabase

            mock_supabase.table.return_value.insert.return_value.execute.return_value.data = [{
                "id": "new-export-uuid",
                "invoice_id": "1001",
                "processor_id": "proc-uuid-456",
                "owner_id": "owner-uuid-789",
                "status": "pending",
                "export_attempts": 0,
            }]

            result = create_export_record(
                invoice_id="1001",
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result["id"] == "new-export-uuid"
            assert result["status"] == "pending"
            assert result["export_attempts"] == 0

            # Verify insert was called
            mock_supabase.table.assert_called_with("dynamics_invoice_export")
