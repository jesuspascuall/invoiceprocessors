"""
Tests for database exception handling utilities.
"""
import unittest
from app.services.db_exceptions import (
    DatabaseError,
    DuplicateKeyError,
    ForeignKeyViolationError,
    NotNullViolationError,
    is_duplicate_error,
    is_foreign_key_violation,
    is_not_null_violation,
    wrap_database_error,
)


class MockPostgreSQLError(Exception):
    """Mock PostgreSQL error with code attribute."""
    def __init__(self, message: str, code: str = None, pgcode: str = None):
        super().__init__(message)
        if code:
            self.code = code
        if pgcode:
            self.pgcode = pgcode


class TestDuplicateErrorDetection(unittest.TestCase):
    """Test duplicate error detection with various error formats."""

    def test_duplicate_error_with_code_attribute(self):
        """Test detection when error has code='23505' attribute."""
        exc = MockPostgreSQLError("duplicate key violation", code="23505")
        self.assertTrue(is_duplicate_error(exc))

    def test_duplicate_error_with_pgcode_attribute(self):
        """Test detection when error has pgcode='23505' attribute."""
        exc = MockPostgreSQLError("duplicate key violation", pgcode="23505")
        self.assertTrue(is_duplicate_error(exc))

    def test_duplicate_error_with_code_in_string(self):
        """Test detection when error code is in the error message."""
        exc = Exception('{"code":"23505","message":"duplicate key"}')
        self.assertTrue(is_duplicate_error(exc))

    def test_duplicate_error_with_verbose_message(self):
        """Test detection with PostgreSQL-style verbose error message."""
        exc = Exception(
            "duplicate key value violates unique constraint "
            '"invoices_invoice_number_contact_id_key"'
        )
        self.assertTrue(is_duplicate_error(exc))

    def test_duplicate_error_instance(self):
        """Test detection of DuplicateKeyError instance."""
        exc = DuplicateKeyError("Duplicate key")
        self.assertTrue(is_duplicate_error(exc))

    def test_not_duplicate_with_partial_match(self):
        """Test that partial matches don't trigger false positives."""
        # Just the word "duplicate" alone shouldn't be enough
        exc = Exception("Failed to process duplicate invoice")
        self.assertFalse(is_duplicate_error(exc))

    def test_not_duplicate_with_unrelated_error(self):
        """Test that unrelated errors are not detected as duplicates."""
        exc = Exception("Connection timeout")
        self.assertFalse(is_duplicate_error(exc))

    def test_duplicate_with_multiple_indicators(self):
        """Test detection when multiple duplicate indicators are present."""
        exc = Exception(
            "ERROR: duplicate key value violates unique constraint. "
            "Key (invoice_number, contact_id) already exists"
        )
        self.assertTrue(is_duplicate_error(exc))


class TestForeignKeyViolationDetection(unittest.TestCase):
    """Test foreign key violation detection."""

    def test_foreign_key_with_code_attribute(self):
        """Test detection when error has code='23503' attribute."""
        exc = MockPostgreSQLError("foreign key violation", code="23503")
        self.assertTrue(is_foreign_key_violation(exc))

    def test_foreign_key_with_pgcode_attribute(self):
        """Test detection when error has pgcode='23503' attribute."""
        exc = MockPostgreSQLError("foreign key violation", pgcode="23503")
        self.assertTrue(is_foreign_key_violation(exc))

    def test_foreign_key_with_code_in_string(self):
        """Test detection when error code is in the error message."""
        exc = Exception('{"code":"23503","message":"foreign key violation"}')
        self.assertTrue(is_foreign_key_violation(exc))

    def test_foreign_key_instance(self):
        """Test detection of ForeignKeyViolationError instance."""
        exc = ForeignKeyViolationError("FK violation")
        self.assertTrue(is_foreign_key_violation(exc))

    def test_not_foreign_key_with_unrelated_error(self):
        """Test that unrelated errors are not detected as FK violations."""
        exc = Exception("Timeout error")
        self.assertFalse(is_foreign_key_violation(exc))


class TestNotNullViolationDetection(unittest.TestCase):
    """Test NOT NULL violation detection."""

    def test_not_null_with_code_attribute(self):
        """Test detection when error has code='23502' attribute."""
        exc = MockPostgreSQLError("not null violation", code="23502")
        self.assertTrue(is_not_null_violation(exc))

    def test_not_null_with_pgcode_attribute(self):
        """Test detection when error has pgcode='23502' attribute."""
        exc = MockPostgreSQLError("not null violation", pgcode="23502")
        self.assertTrue(is_not_null_violation(exc))

    def test_not_null_with_code_in_string(self):
        """Test detection when error code is in the error message."""
        exc = Exception('{"code":"23502","message":"null value"}')
        self.assertTrue(is_not_null_violation(exc))

    def test_not_null_instance(self):
        """Test detection of NotNullViolationError instance."""
        exc = NotNullViolationError("NOT NULL violation")
        self.assertTrue(is_not_null_violation(exc))

    def test_not_not_null_with_unrelated_error(self):
        """Test that unrelated errors are not detected as NOT NULL violations."""
        exc = Exception("Invalid data")
        self.assertFalse(is_not_null_violation(exc))


class TestWrapDatabaseError(unittest.TestCase):
    """Test wrapping of generic exceptions into specific DatabaseError types."""

    def test_wrap_duplicate_error(self):
        """Test wrapping a duplicate error."""
        exc = MockPostgreSQLError("duplicate key violation", code="23505")
        wrapped = wrap_database_error(exc)
        self.assertIsInstance(wrapped, DuplicateKeyError)
        self.assertEqual(wrapped.error_code, "23505")
        self.assertIs(wrapped.original_error, exc)

    def test_wrap_foreign_key_error(self):
        """Test wrapping a foreign key violation."""
        exc = MockPostgreSQLError("FK violation", code="23503")
        wrapped = wrap_database_error(exc)
        self.assertIsInstance(wrapped, ForeignKeyViolationError)
        self.assertEqual(wrapped.error_code, "23503")

    def test_wrap_not_null_error(self):
        """Test wrapping a NOT NULL violation."""
        exc = MockPostgreSQLError("null value", code="23502")
        wrapped = wrap_database_error(exc)
        self.assertIsInstance(wrapped, NotNullViolationError)
        self.assertEqual(wrapped.error_code, "23502")

    def test_wrap_generic_error(self):
        """Test wrapping a generic database error."""
        exc = Exception("Unknown database error")
        wrapped = wrap_database_error(exc)
        self.assertIsInstance(wrapped, DatabaseError)
        self.assertNotIsInstance(wrapped, DuplicateKeyError)
        self.assertIs(wrapped.original_error, exc)

    def test_wrap_already_wrapped_error(self):
        """Test that wrapping a DatabaseError returns it unchanged."""
        exc = DuplicateKeyError("Already wrapped")
        wrapped = wrap_database_error(exc)
        self.assertIs(wrapped, exc)


class TestDatabaseErrorClasses(unittest.TestCase):
    """Test DatabaseError class hierarchy."""

    def test_database_error_attributes(self):
        """Test DatabaseError stores original error and code."""
        original = Exception("Original")
        db_err = DatabaseError("Wrapped", original_error=original, error_code="12345")
        self.assertIs(db_err.original_error, original)
        self.assertEqual(db_err.error_code, "12345")

    def test_duplicate_key_error_is_database_error(self):
        """Test that DuplicateKeyError is a DatabaseError."""
        exc = DuplicateKeyError("Test")
        self.assertIsInstance(exc, DatabaseError)

    def test_foreign_key_error_is_database_error(self):
        """Test that ForeignKeyViolationError is a DatabaseError."""
        exc = ForeignKeyViolationError("Test")
        self.assertIsInstance(exc, DatabaseError)

    def test_not_null_error_is_database_error(self):
        """Test that NotNullViolationError is a DatabaseError."""
        exc = NotNullViolationError("Test")
        self.assertIsInstance(exc, DatabaseError)


class TestRealWorldErrorFormats(unittest.TestCase):
    """Test with realistic error message formats from Supabase/PostgREST."""

    def test_supabase_duplicate_json_format(self):
        """Test Supabase error in JSON format."""
        exc = Exception(
            '{"code":"23505","details":"Key (invoice_number, contact_id)=(INV-001, 123) '
            'already exists.","hint":null,"message":"duplicate key value violates unique '
            'constraint \\"invoices_invoice_number_contact_id_key\\""}'
        )
        self.assertTrue(is_duplicate_error(exc))

    def test_postgrest_error_format(self):
        """Test PostgREST error format."""
        exc = Exception(
            'duplicate key value violates unique constraint "invoices_pkey"'
        )
        self.assertTrue(is_duplicate_error(exc))

    def test_python_dict_error_format(self):
        """Test error format with Python dict representation."""
        exc = Exception(
            "{'code': '23505', 'message': 'duplicate key value violates unique constraint'}"
        )
        self.assertTrue(is_duplicate_error(exc))

    def test_foreign_key_violation_real_format(self):
        """Test real FK violation error format."""
        exc = Exception(
            '{"code":"23503","message":"insert or update on table \\"invoices\\" '
            'violates foreign key constraint \\"invoices_contact_id_fkey\\""}'
        )
        self.assertTrue(is_foreign_key_violation(exc))

    def test_not_null_violation_real_format(self):
        """Test real NOT NULL violation error format."""
        exc = Exception(
            '{"code":"23502","message":"null value in column \\"invoice_number\\" '
            'violates not-null constraint"}'
        )
        self.assertTrue(is_not_null_violation(exc))


class TestUserFriendlyErrors(unittest.TestCase):
    """Test user-friendly error message generation."""

    def test_user_friendly_duplicate_error(self):
        """Test user-friendly message for duplicate error."""
        from app.services.db_exceptions import get_user_friendly_db_error
        exc = MockPostgreSQLError("duplicate key", code="23505")
        message = get_user_friendly_db_error(exc)
        self.assertEqual(message, "This record already exists in the database.")

    def test_user_friendly_fk_error(self):
        """Test user-friendly message for FK violation."""
        from app.services.db_exceptions import get_user_friendly_db_error
        exc = MockPostgreSQLError("FK violation", code="23503")
        message = get_user_friendly_db_error(exc)
        self.assertEqual(
            message,
            "Cannot delete this record because it is being used by other records."
        )

    def test_user_friendly_not_null_error(self):
        """Test user-friendly message for NOT NULL violation."""
        from app.services.db_exceptions import get_user_friendly_db_error
        exc = MockPostgreSQLError("null value", code="23502")
        message = get_user_friendly_db_error(exc)
        self.assertEqual(
            message,
            "Required field is missing. Please provide all necessary information."
        )

    def test_user_friendly_generic_error(self):
        """Test user-friendly message for generic DB error."""
        from app.services.db_exceptions import get_user_friendly_db_error
        exc = Exception("Connection timeout")
        message = get_user_friendly_db_error(exc)
        self.assertEqual(message, "A database error occurred. Please try again.")


if __name__ == "__main__":
    unittest.main()
