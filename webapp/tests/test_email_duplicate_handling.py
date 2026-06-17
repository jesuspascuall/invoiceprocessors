"""
Test that email import marks status correctly for business vs technical errors.
"""
import unittest
from unittest.mock import patch, MagicMock


class TestEmailDuplicateHandling(unittest.TestCase):
    """Test email import status for duplicate invoices."""

    @patch('app.services.email_processor.invoices.process_invoice')
    @patch('app.services.email_processor.email_import.update_email_history_status')
    @patch('app.services.email_processor.tracker')
    def test_duplicate_invoice_marks_completed(
        self,
        mock_tracker,
        mock_update_status,
        mock_process
    ):
        """Test that duplicate invoices mark email import as 'completed' not 'failed'."""
        from app.services.email_processor import process_email_file

        # Mock tracker
        mock_tracker_instance = MagicMock()
        mock_tracker.return_value = mock_tracker_instance
        mock_tracker_instance.start.return_value = "token-123"

        # Mock process_invoice to return duplicate error
        mock_process.return_value = {
            "estado": "error",
            "codigo": "duplicada",
            "detalle": "Duplicate invoice: INV-001",
            "archivo": "invoice.pdf"
        }

        # Call the processor
        process_email_file(
            processor_id="proc-1",
            owner_id="user-1",
            history_id="hist-1",
            filename="invoice.pdf",
            file_content="UERGLTEuNApmYWtlIHBkZiBjb250ZW50"  # base64 encoded
        )

        # Verify status was marked as 'completed' (business error)
        calls = mock_update_status.call_args_list

        # First call: "processing"
        self.assertEqual(calls[0][0][1], "processing")

        # Second call: should be "completed" for duplicate
        self.assertEqual(calls[1][0][1], "completed")

        # Verify results indicate error but processed
        results = calls[1][1].get("results", {})
        self.assertEqual(results["valid_attachments"], 1)
        self.assertEqual(results["invoices_created"], 0)
        self.assertEqual(results["error_code"], "duplicada")

        # Verify error was recorded in tracking
        mock_tracker_instance.record_error.assert_called_once_with(
            "token-123",
            "invoice.pdf",
            "duplicada",
            "Duplicate invoice: INV-001"
        )

    @patch('app.services.email_processor.invoices.process_invoice')
    @patch('app.services.email_processor.email_import.update_email_history_status')
    @patch('app.services.email_processor.tracker')
    def test_usage_limit_marks_completed(
        self,
        mock_tracker,
        mock_update_status,
        mock_process
    ):
        """Test that usage limit errors mark email as 'completed'."""
        from app.services.email_processor import process_email_file

        mock_tracker_instance = MagicMock()
        mock_tracker.return_value = mock_tracker_instance
        mock_tracker_instance.start.return_value = "token-456"

        # Mock process_invoice to return usage limit error
        mock_process.return_value = {
            "estado": "error",
            "codigo": "usage_limit",
            "detalle": "Monthly limit reached",
            "archivo": "invoice.pdf"
        }

        process_email_file(
            processor_id="proc-1",
            owner_id="user-1",
            history_id="hist-2",
            filename="invoice.pdf",
            file_content="UERGLTEuNApmYWtlIHBkZiBjb250ZW50"
        )

        calls = mock_update_status.call_args_list

        # Should be marked as completed (business error)
        self.assertEqual(calls[1][0][1], "completed")
        results = calls[1][1].get("results", {})
        self.assertEqual(results["error_code"], "usage_limit")

    @patch('app.services.email_processor.invoices.process_invoice')
    @patch('app.services.email_processor.email_import.update_email_history_status')
    @patch('app.services.email_processor.tracker')
    def test_technical_error_marks_failed(
        self,
        mock_tracker,
        mock_update_status,
        mock_process
    ):
        """Test that technical errors mark email as 'failed'."""
        from app.services.email_processor import process_email_file

        mock_tracker_instance = MagicMock()
        mock_tracker.return_value = mock_tracker_instance
        mock_tracker_instance.start.return_value = "token-789"

        # Mock process_invoice to return technical error
        mock_process.return_value = {
            "estado": "error",
            "codigo": "ai_error",
            "detalle": "AI extraction failed",
            "archivo": "corrupt.pdf"
        }

        process_email_file(
            processor_id="proc-1",
            owner_id="user-1",
            history_id="hist-3",
            filename="corrupt.pdf",
            file_content="UERGLTEuNApmYWtlIHBkZiBjb250ZW50"
        )

        calls = mock_update_status.call_args_list

        # Should be marked as failed (technical error)
        self.assertEqual(calls[1][0][1], "failed")
        self.assertEqual(calls[1][1].get("error"), "AI extraction failed")

    @patch('app.services.email_processor.invoices.process_invoice')
    @patch('app.services.email_processor.email_import.update_email_history_status')
    @patch('app.services.email_processor.tracker')
    def test_eml_with_duplicates_marks_completed(
        self,
        mock_tracker,
        mock_update_status,
        mock_process
    ):
        """Test that EML with duplicate attachments marks as 'completed'."""
        from app.services.email_processor import process_email_file
        from email.mime.multipart import MIMEMultipart
        from email.mime.application import MIMEApplication
        import base64

        mock_tracker_instance = MagicMock()
        mock_tracker.return_value = mock_tracker_instance
        mock_tracker_instance.start.return_value = "token-eml"

        # Mock process_invoice to return duplicate for both attachments
        mock_process.side_effect = [
            {
                "estado": "error",
                "codigo": "duplicada",
                "detalle": "Duplicate invoice: INV-001",
                "archivo": "invoice1.pdf"
            },
            {
                "estado": "error",
                "codigo": "duplicada",
                "detalle": "Duplicate invoice: INV-002",
                "archivo": "invoice2.pdf"
            }
        ]

        # Create EML with 2 PDF attachments
        msg = MIMEMultipart()
        for i in [1, 2]:
            part = MIMEApplication(b"%PDF-1.4\nfake", _subtype="pdf")
            part.add_header('Content-Disposition', 'attachment', filename=f"invoice{i}.pdf")
            msg.attach(part)

        eml_bytes = msg.as_bytes()
        eml_b64 = base64.b64encode(eml_bytes).decode('ascii')

        process_email_file(
            processor_id="proc-1",
            owner_id="user-1",
            history_id="hist-eml",
            filename="message.eml",
            file_content=eml_b64
        )

        calls = mock_update_status.call_args_list

        # Should be marked as completed (both are business errors)
        final_call = calls[-1]
        self.assertEqual(final_call[0][1], "completed")

        results = final_call[1].get("results", {})
        self.assertEqual(results["total_files"], 2)
        self.assertEqual(results["business_error_count"], 2)
        self.assertEqual(results["success_count"], 0)
        self.assertEqual(results["invoices_created"], 0)


if __name__ == '__main__':
    unittest.main()
