"""
Tests for invoice export to Factusol Cloud ERP.

Tests cover:
- Export invoice to Factusol as Factura Recibida (F_FAR)
- Line items export (F_LFR)
- Payload construction and field mapping
- Date format handling (ISO and dd/mm/yyyy)
- Error handling (proveedor not mapped, API errors, no contact)
- Export status tracking and idempotency
- Retry logic for failed exports
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call


class TestFormatDate:
    """Tests for date formatting utility."""

    def test_format_date_iso_string(self):
        """Test ISO date format is handled correctly."""
        from app.services.factusol.factura_export import _format_date

        assert _format_date("2026-01-15") == "2026-01-15"
        assert _format_date("2026-12-31") == "2026-12-31"

    def test_format_date_iso_with_time(self):
        """Test ISO datetime string."""
        from app.services.factusol.factura_export import _format_date

        assert _format_date("2026-01-15T10:30:00") == "2026-01-15"
        assert _format_date("2026-01-15T10:30:00Z") == "2026-01-15"

    def test_format_date_dd_mm_yyyy(self):
        """Test dd/mm/yyyy format is converted correctly."""
        from app.services.factusol.factura_export import _format_date

        assert _format_date("15/01/2026") == "2026-01-15"
        assert _format_date("31/12/2025") == "2025-12-31"

    def test_format_date_datetime_object(self):
        """Test datetime object is formatted correctly."""
        from app.services.factusol.factura_export import _format_date

        dt = datetime(2026, 1, 15, 10, 30, 0)
        assert _format_date(dt) == "2026-01-15"

    def test_format_date_empty_values(self):
        """Test empty/None values return None."""
        from app.services.factusol.factura_export import _format_date

        assert _format_date(None) is None
        assert _format_date("") is None

    def test_format_date_invalid_string(self):
        """Test invalid date string returns as-is."""
        from app.services.factusol.factura_export import _format_date

        assert _format_date("not-a-date") == "not-a-date"


class TestFormatDecimal:
    """Tests for decimal formatting utility."""

    def test_format_decimal_float(self):
        """Test float values are rounded correctly."""
        from app.services.factusol.factura_export import _format_decimal

        assert _format_decimal(100.00) == 100.00
        assert _format_decimal(100.555) == 100.56
        assert _format_decimal(100.554) == 100.55

    def test_format_decimal_int(self):
        """Test integer values are converted."""
        from app.services.factusol.factura_export import _format_decimal

        assert _format_decimal(100) == 100.00

    def test_format_decimal_string(self):
        """Test string values are parsed."""
        from app.services.factusol.factura_export import _format_decimal

        assert _format_decimal("100.50") == 100.50
        assert _format_decimal("1000") == 1000.00

    def test_format_decimal_none(self):
        """Test None returns None."""
        from app.services.factusol.factura_export import _format_decimal

        assert _format_decimal(None) is None

    def test_format_decimal_invalid(self):
        """Test invalid value returns None."""
        from app.services.factusol.factura_export import _format_decimal

        assert _format_decimal("not-a-number") is None
        assert _format_decimal({}) is None


class TestBuildFacturaPayload:
    """Tests for building the Factusol F_FAR payload."""

    def test_build_payload_basic_fields(self, sample_invoice):
        """Test basic invoice fields are mapped correctly."""
        from app.services.factusol.factura_export import build_factura_payload

        payload = build_factura_payload(
            invoice=sample_invoice,
            proveedor_codigo="PROV001",
        )

        assert payload["CODPRO"] == "PROV001"
        assert payload["NUMFAR"] == "FAC-2026-0001"
        assert payload["FECFAR"] == "2026-01-15"
        assert payload["FVCFAR"] == "2026-02-15"
        assert payload["BASFAR"] == 1000.00
        assert payload["IVAFAR"] == 210.00
        assert payload["TOTFAR"] == 1210.00

    def test_build_payload_date_format_dd_mm_yyyy(self, sample_invoice_dd_mm_yyyy):
        """Test dd/mm/yyyy date format is converted to yyyy-mm-dd."""
        from app.services.factusol.factura_export import build_factura_payload

        payload = build_factura_payload(
            invoice=sample_invoice_dd_mm_yyyy,
            proveedor_codigo="PROV001",
        )

        # 15/01/2026 -> 2026-01-15
        assert payload["FECFAR"] == "2026-01-15"
        assert payload["FVCFAR"] == "2026-02-15"

    def test_build_payload_missing_optional_fields(self):
        """Test payload with missing optional fields."""
        from app.services.factusol.factura_export import build_factura_payload

        invoice = {
            "invoice_number": "FAC-2026-0003",
            "issue_date": "2026-01-15",
            # Missing: due_date, net_total, tax_total, total
        }

        payload = build_factura_payload(
            invoice=invoice,
            proveedor_codigo="PROV001",
        )

        assert payload["CODPRO"] == "PROV001"
        assert payload["NUMFAR"] == "FAC-2026-0003"
        assert payload["FECFAR"] == "2026-01-15"
        assert "FVCFAR" not in payload  # Missing due_date
        assert "BASFAR" not in payload  # Missing net_total

    def test_build_payload_decimal_precision(self):
        """Test decimal values are properly formatted."""
        from app.services.factusol.factura_export import build_factura_payload

        invoice = {
            "invoice_number": "FAC-2026-0004",
            "issue_date": "2026-01-15",
            "net_total": 1000.50,
            "tax_total": 210.25,
            "total": 1210.75,
        }

        payload = build_factura_payload(
            invoice=invoice,
            proveedor_codigo="PROV001",
        )

        assert payload["BASFAR"] == 1000.50
        assert payload["IVAFAR"] == 210.25
        assert payload["TOTFAR"] == 1210.75


class TestBuildLineaPayload:
    """Tests for building the Factusol F_LFR payload."""

    def test_build_linea_basic_fields(self, sample_invoice_items):
        """Test line item fields are mapped correctly."""
        from app.services.factusol.factura_export import build_linea_payload

        item = sample_invoice_items[0]
        payload = build_linea_payload(
            item=item,
            numero_factura="FAC-2026-0001",
            line_number=1,
        )

        assert payload["NUMFAR"] == "FAC-2026-0001"
        assert payload["LINLFR"] == 1
        assert payload["DESLFR"] == "Servicio de consultoria"
        assert payload["CANLFR"] == 10.0
        assert payload["PRELFR"] == 100.00
        assert payload["TOTLFR"] == 1000.00

    def test_build_linea_description_truncation(self):
        """Test long descriptions are truncated to 200 chars."""
        from app.services.factusol.factura_export import build_linea_payload

        long_description = "A" * 250
        item = {
            "description": long_description,
            "quantity": 1,
            "net_price": 100.00,
            "net_total": 100.00,
        }

        payload = build_linea_payload(
            item=item,
            numero_factura="FAC-2026-0001",
            line_number=1,
        )

        assert len(payload["DESLFR"]) == 200
        assert payload["DESLFR"] == "A" * 200

    def test_build_linea_zero_quantity(self):
        """Test line with zero quantity."""
        from app.services.factusol.factura_export import build_linea_payload

        item = {
            "description": "Descuento",
            "quantity": 0,
            "net_price": 0.00,
            "net_total": 0.00,
        }

        payload = build_linea_payload(
            item=item,
            numero_factura="FAC-2026-0001",
            line_number=1,
        )

        assert payload["CANLFR"] == 0.0
        assert payload["TOTLFR"] == 0.0

    def test_build_linea_multiple_lines(self, sample_invoice_multiple_items):
        """Test multiple line items maintain correct line numbers."""
        from app.services.factusol.factura_export import build_linea_payload

        payloads = []
        for i, item in enumerate(sample_invoice_multiple_items, start=1):
            payload = build_linea_payload(
                item=item,
                numero_factura="FAC-2026-0001",
                line_number=i,
            )
            payloads.append(payload)

        assert len(payloads) == 3
        assert payloads[0]["LINLFR"] == 1
        assert payloads[1]["LINLFR"] == 2
        assert payloads[2]["LINLFR"] == 3
        assert payloads[0]["DESLFR"] == "Producto A"
        assert len(payloads[1]["DESLFR"]) <= 200  # Truncated


class TestExportRecordManagement:
    """Tests for export record CRUD operations."""

    def test_get_export_record_found(self, sample_export_record):
        """Test getting existing export record."""
        from app.services.factusol.factura_export import get_export_record

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_export_record]

            result = get_export_record(
                invoice_id=1001,
                processor_id="proc-uuid-456",
            )

            assert result is not None
            assert result["id"] == "export-uuid-123"
            assert result["status"] == "pending"

    def test_get_export_record_not_found(self):
        """Test getting non-existent export record."""
        from app.services.factusol.factura_export import get_export_record

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

            result = get_export_record(
                invoice_id=9999,
                processor_id="proc-uuid-456",
            )

            assert result is None

    def test_create_export_record(self, sample_export_record):
        """Test creating a new export record."""
        from app.services.factusol.factura_export import create_export_record

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.insert.return_value.execute.return_value.data = [sample_export_record]

            result = create_export_record(
                invoice_id=1001,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result is not None
            assert result["invoice_id"] == 1001
            assert result["status"] == "pending"

            # Verify insert was called with correct data
            call_args = mock_sb.table.return_value.insert.call_args
            insert_data = call_args[0][0]
            assert insert_data["invoice_id"] == 1001
            assert insert_data["processor_id"] == "proc-uuid-456"
            assert insert_data["owner_id"] == "owner-uuid-789"
            assert insert_data["status"] == "pending"
            assert insert_data["export_attempts"] == 0

    def test_update_export_record(self):
        """Test updating an export record."""
        from app.services.factusol.factura_export import update_export_record

        updated_record = {
            "id": "export-uuid-123",
            "status": "completed",
            "factusol_factura_id": "FAC-2026-0001",
        }

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [updated_record]

            result = update_export_record(
                record_id="export-uuid-123",
                status="completed",
                factusol_factura_id="FAC-2026-0001",
            )

            assert result is not None
            assert result["status"] == "completed"


class TestExportInvoice:
    """Tests for the main export_invoice function."""

    def test_export_invoice_success(
        self,
        sample_invoice,
        sample_invoice_items,
        sample_factusol_config,
        sample_proveedor_mapping,
        sample_export_record,
    ):
        """Test successful invoice export."""
        from app.services.factusol.factura_export import export_invoice

        with patch("app.services.factusol.factura_export._client") as mock_client, \
             patch("app.services.factusol.factura_export.supabase_client_service_role") as mock_service, \
             patch("app.services.factusol.factura_export.get_proveedor_mapping_by_contact") as mock_mapping, \
             patch("app.services.factusol.factura_export.FactusolAPIClient") as mock_api_class, \
             patch("app.services.factusol.factura_export.increment_sync_stats") as mock_stats, \
             patch("app.services.factusol.factura_export.update_last_sync_time") as mock_time:

            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_service.return_value = mock_sb

            # Mock export record creation
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
            mock_sb.table.return_value.insert.return_value.execute.return_value.data = [sample_export_record]
            mock_sb.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [sample_export_record]

            # Mock invoice retrieval
            invoice_with_items = sample_invoice.copy()
            invoice_with_items["items"] = sample_invoice_items

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_invoice]
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_invoice_items
                elif name == "factusol_factura_export":
                    result.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                    result.insert.return_value.execute.return_value.data = [sample_export_record]
                    result.update.return_value.eq.return_value.execute.return_value.data = [sample_export_record]
                return result

            mock_sb.table.side_effect = table_side_effect

            # Mock proveedor mapping
            mock_mapping.return_value = sample_proveedor_mapping

            # Mock API client
            mock_api = MagicMock()
            mock_api.create_factura_recibida.return_value = {"resultado": "", "respuesta": "OK"}
            mock_api.create_linea_factura.return_value = {"resultado": "", "respuesta": "OK"}
            mock_api_class.return_value.__enter__ = MagicMock(return_value=mock_api)
            mock_api_class.return_value.__exit__ = MagicMock(return_value=False)

            result = export_invoice(
                invoice_id=1001,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result.success is True
            assert result.numero_documento == "FAC-2026-0001"
            assert result.error_code is None

            # Verify API calls
            mock_api.create_factura_recibida.assert_called_once()
            mock_api.create_linea_factura.assert_called()

    def test_export_invoice_already_exported(self, sample_export_record_completed):
        """Test export skips already exported invoices (idempotency)."""
        from app.services.factusol.factura_export import export_invoice

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            # Return completed export record
            mock_sb.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_export_record_completed]

            result = export_invoice(
                invoice_id=1001,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result.success is True
            assert result.factusol_id == "FAC-2026-0001"
            assert result.numero_documento == "FAC-2026-0001"

    def test_export_invoice_no_contact(self, sample_export_record):
        """Test export fails when invoice has no contact."""
        from app.services.factusol.factura_export import export_invoice

        invoice_no_contact = {
            "id": 1001,
            "invoice_number": "FAC-2026-0001",
            "contact_id": None,  # No contact
            "items": [],
        }

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [invoice_no_contact]
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = []
                elif name == "factusol_factura_export":
                    result.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                    result.insert.return_value.execute.return_value.data = [sample_export_record]
                    result.update.return_value.eq.return_value.execute.return_value.data = [sample_export_record]
                return result

            mock_sb.table.side_effect = table_side_effect

            result = export_invoice(
                invoice_id=1001,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result.success is False
            assert result.error_code == "no_contact"

    def test_export_invoice_proveedor_not_mapped(
        self,
        sample_invoice,
        sample_invoice_items,
        sample_export_record,
    ):
        """Test export fails when proveedor is not mapped."""
        from app.services.factusol.factura_export import export_invoice

        with patch("app.services.factusol.factura_export._client") as mock_client, \
             patch("app.services.factusol.factura_export.get_proveedor_mapping_by_contact") as mock_mapping:

            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_invoice]
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_invoice_items
                elif name == "factusol_factura_export":
                    result.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                    result.insert.return_value.execute.return_value.data = [sample_export_record]
                    result.update.return_value.eq.return_value.execute.return_value.data = [sample_export_record]
                return result

            mock_sb.table.side_effect = table_side_effect

            # No proveedor mapping
            mock_mapping.return_value = None

            result = export_invoice(
                invoice_id=1001,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result.success is False
            assert result.error_code == "proveedor_not_mapped"
            assert "not mapped" in result.error_message.lower()

    def test_export_invoice_not_found(self, sample_export_record):
        """Test export fails when invoice doesn't exist."""
        from app.services.factusol.factura_export import export_invoice

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = []
                elif name == "factusol_factura_export":
                    result.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                    result.insert.return_value.execute.return_value.data = [sample_export_record]
                    result.update.return_value.eq.return_value.execute.return_value.data = [sample_export_record]
                return result

            mock_sb.table.side_effect = table_side_effect

            result = export_invoice(
                invoice_id=9999,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result.success is False
            assert result.error_code == "invoice_not_found"

    def test_export_invoice_api_error(
        self,
        sample_invoice,
        sample_invoice_items,
        sample_proveedor_mapping,
        sample_export_record,
    ):
        """Test export handles API errors."""
        from app.services.factusol.factura_export import export_invoice
        from app.services.factusol.api_client import FactusolAPIError

        with patch("app.services.factusol.factura_export._client") as mock_client, \
             patch("app.services.factusol.factura_export.get_proveedor_mapping_by_contact") as mock_mapping, \
             patch("app.services.factusol.factura_export.FactusolAPIClient") as mock_api_class:

            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_invoice]
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_invoice_items
                elif name == "factusol_factura_export":
                    result.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                    result.insert.return_value.execute.return_value.data = [sample_export_record]
                    result.update.return_value.eq.return_value.execute.return_value.data = [sample_export_record]
                return result

            mock_sb.table.side_effect = table_side_effect
            mock_mapping.return_value = sample_proveedor_mapping

            # Mock API error
            mock_api = MagicMock()
            mock_api.create_factura_recibida.side_effect = FactusolAPIError("Connection timeout")
            mock_api_class.return_value.__enter__ = MagicMock(return_value=mock_api)
            mock_api_class.return_value.__exit__ = MagicMock(return_value=False)

            result = export_invoice(
                invoice_id=1001,
                processor_id="proc-uuid-456",
                owner_id="owner-uuid-789",
            )

            assert result.success is False
            assert result.error_code == "api_error"
            assert "timeout" in result.error_message.lower()


class TestGetFailedExports:
    """Tests for getting failed exports for retry."""

    def test_get_failed_exports(self, sample_export_record_failed):
        """Test getting failed exports."""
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
            assert result[0]["export_attempts"] == 2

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

    def test_get_failed_exports_max_attempts_exceeded(self, sample_export_record_failed):
        """Test exports with max attempts exceeded are not returned."""
        from app.services.factusol.factura_export import get_failed_exports

        # Record has 2 attempts, max is 2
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

            result = get_failed_exports(max_attempts=2)

            # Should not return records with attempts >= max
            assert result == []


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


class TestExportResultDataclass:
    """Tests for ExportResult dataclass."""

    def test_export_result_defaults(self):
        """Test ExportResult default values."""
        from app.services.factusol.factura_export import ExportResult

        result = ExportResult()

        assert result.success is False
        assert result.factusol_id is None
        assert result.numero_documento is None
        assert result.error_code is None
        assert result.error_message is None

    def test_export_result_to_dict(self):
        """Test ExportResult to_dict method."""
        from app.services.factusol.factura_export import ExportResult

        result = ExportResult(
            success=True,
            factusol_id="FAC-001",
            numero_documento="FAC-2026-0001",
        )

        d = result.to_dict()

        assert d["success"] is True
        assert d["factusol_id"] == "FAC-001"
        assert d["numero_documento"] == "FAC-2026-0001"
        assert d["error_code"] is None
        assert d["error_message"] is None

    def test_export_result_error(self):
        """Test ExportResult with error."""
        from app.services.factusol.factura_export import ExportResult

        result = ExportResult(
            success=False,
            error_code="api_error",
            error_message="Connection refused",
        )

        assert result.success is False
        assert result.error_code == "api_error"
        assert result.error_message == "Connection refused"


class TestGetInvoiceWithItems:
    """Tests for getting invoice with items."""

    def test_get_invoice_with_items_success(self, sample_invoice, sample_invoice_items):
        """Test successful retrieval of invoice with items."""
        from app.services.factusol.factura_export import get_invoice_with_items

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_invoice]
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_invoice_items
                return result

            mock_sb.table.side_effect = table_side_effect

            result = get_invoice_with_items(invoice_id=1001)

            assert result is not None
            assert result["id"] == 1001
            assert "items" in result
            assert len(result["items"]) == 1

    def test_get_invoice_with_items_not_found(self):
        """Test invoice not found."""
        from app.services.factusol.factura_export import get_invoice_with_items

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb
            mock_sb.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

            result = get_invoice_with_items(invoice_id=9999)

            assert result is None

    def test_get_invoice_with_no_items(self, sample_invoice):
        """Test invoice with no items."""
        from app.services.factusol.factura_export import get_invoice_with_items

        with patch("app.services.factusol.factura_export._client") as mock_client:
            mock_sb = MagicMock()
            mock_client.return_value = mock_sb

            def table_side_effect(name):
                result = MagicMock()
                if name == "invoices":
                    result.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [sample_invoice]
                elif name == "invoice_items":
                    result.select.return_value.eq.return_value.order.return_value.execute.return_value.data = []
                return result

            mock_sb.table.side_effect = table_side_effect

            result = get_invoice_with_items(invoice_id=1001)

            assert result is not None
            assert result["id"] == 1001
            assert result["items"] == []
