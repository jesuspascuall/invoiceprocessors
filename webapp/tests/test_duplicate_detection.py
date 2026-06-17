"""
Test duplicate invoice detection in both manual and email import flows.
"""
import unittest
from unittest.mock import patch, MagicMock
from app.services import invoices


class TestDuplicateDetection(unittest.TestCase):
    """Test that duplicate detection works correctly for both import flows."""

    @patch('app.services.invoices.db_service')
    @patch('app.services.invoices.can_process_invoice')
    @patch('app.services.invoices.increment_invoice_count')
    @patch('app.services.invoices.check_and_send_usage_notifications')
    def test_duplicate_detection_with_contact_id(
        self,
        mock_notifications,
        mock_increment,
        mock_can_process,
        mock_db
    ):
        """Test that duplicates are detected when contact_id is resolved."""

        # Setup mocks
        mock_can_process.return_value = (True, None)

        # Mock invoice_exists to return True (duplicate found)
        mock_db.invoice_exists.return_value = True

        # Mock file bytes
        file_bytes = b"%PDF-1.4\nfake pdf content"

        # Mock extract_invoice_data_gemini
        with patch('app.services.invoices.extract_invoice_data_gemini') as mock_extract:
            mock_extract.return_value = {
                "invoice_number": "INV-001",
                "issue_date": "15/01/2024",
                "seller": {"name": "Test Seller", "tax_id": "12345"},
                "buyer": {"name": "Test Buyer", "tax_id": "67890"},
                "items": [],
                "totals": {"net_worth": 100, "vat": 21, "gross_worth": 121, "currency": "EUR"},
                "language": "es",
                "payment_method": "transfer"
            }

            # Mock _resolve_contact_for_invoice to return a contact_id
            with patch('app.services.invoices._resolve_contact_for_invoice') as mock_resolve:
                mock_resolve.return_value = {
                    "contact_id": 123,
                    "contact_similarity": 0.95
                }

                # Call process_invoice
                result = invoices.process_invoice(
                    file_source=file_bytes,
                    original_name="test_invoice.pdf",
                    owner_id="test-owner",
                    processor_id="test-processor"
                )

                # Verify duplicate was detected
                self.assertEqual(result["estado"], "error")
                self.assertEqual(result["codigo"], "duplicada")
                self.assertIn("Duplicate", result["detalle"])

                # Verify invoice_exists was called with correct params
                mock_db.invoice_exists.assert_called_once_with(
                    "INV-001",
                    123,
                    owner_id="test-owner",
                    processor_id="test-processor"
                )

                # Verify usage was still incremented (legacy behavior)
                mock_increment.assert_called_once_with("test-owner")

    @patch('app.services.invoices.db_service')
    @patch('app.services.invoices.can_process_invoice')
    def test_no_duplicate_when_different_contact(
        self,
        mock_can_process,
        mock_db
    ):
        """Test that no duplicate is detected when contact_id is different."""

        # Setup mocks
        mock_can_process.return_value = (True, None)

        # Mock invoice_exists to return False (no duplicate)
        mock_db.invoice_exists.return_value = False

        # Mock insert_invoice to return success
        mock_db.insert_invoice.return_value = 999
        mock_db.storage_upload_invoice_pdf.return_value = "path/to/pdf"
        mock_db.insert_invoice_items.return_value = None

        file_bytes = b"%PDF-1.4\nfake pdf content"

        with patch('app.services.invoices.extract_invoice_data_gemini') as mock_extract:
            mock_extract.return_value = {
                "invoice_number": "INV-002",
                "issue_date": "15/01/2024",
                "seller": {"name": "Different Seller", "tax_id": "99999"},
                "buyer": {"name": "Test Buyer", "tax_id": "67890"},
                "items": [{"description": "Item", "quantity": 1, "net_price": 100}],
                "totals": {"net_worth": 100, "vat": 21, "gross_worth": 121, "currency": "EUR"},
                "language": "es",
                "payment_method": "transfer"
            }

            with patch('app.services.invoices._resolve_contact_for_invoice') as mock_resolve:
                mock_resolve.return_value = {
                    "contact_id": 456,  # Different contact
                    "contact_similarity": 0.95
                }

                with patch('app.services.invoices.increment_invoice_count'):
                    with patch('app.services.invoices.check_and_send_usage_notifications'):
                        # Call process_invoice
                        result = invoices.process_invoice(
                            file_source=file_bytes,
                            original_name="test_invoice2.pdf",
                            owner_id="test-owner",
                            processor_id="test-processor"
                        )

                        # Verify success
                        self.assertEqual(result["estado"], "ok")
                        self.assertIsNotNone(result.get("invoice_id"))

                        # Verify invoice_exists was called
                        mock_db.invoice_exists.assert_called_once()


if __name__ == '__main__':
    unittest.main()
