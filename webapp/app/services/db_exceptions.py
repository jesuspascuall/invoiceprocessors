"""
Database exception handling utilities.

Provides robust error detection based on PostgreSQL error codes
rather than fragile string matching.
"""
from typing import Any, Optional


class DatabaseError(Exception):
    """Base class for database errors."""

    def __init__(self, message: str, original_error: Optional[Exception] = None, error_code: Optional[str] = None):
        super().__init__(message)
        self.original_error = original_error
        self.error_code = error_code


class DuplicateKeyError(DatabaseError):
    """Raised when a unique constraint is violated (PostgreSQL error code 23505)."""
    pass


class ForeignKeyViolationError(DatabaseError):
    """Raised when a foreign key constraint is violated (PostgreSQL error code 23503)."""
    pass


class NotNullViolationError(DatabaseError):
    """Raised when a NOT NULL constraint is violated (PostgreSQL error code 23502)."""
    pass


def is_duplicate_error(exc: Exception) -> bool:
    """
    Check if an exception represents a duplicate key violation.

    This function checks for PostgreSQL error code 23505 (unique_violation)
    instead of relying on fragile string matching.

    Args:
        exc: The exception to check

    Returns:
        True if this is a duplicate key error, False otherwise
    """
    if isinstance(exc, DuplicateKeyError):
        return True

    # Check for PostgREST/Supabase error structure
    if hasattr(exc, 'code') and exc.code == '23505':
        return True

    # Check for PostgreSQL error code in various formats
    error_str = str(exc)

    # PostgREST returns errors in format: {"code":"23505",...}
    if '"code":"23505"' in error_str or "'code': '23505'" in error_str:
        return True

    # Some clients expose the SQLSTATE code directly
    if hasattr(exc, 'pgcode') and exc.pgcode == '23505':
        return True

    # Check for error details that might contain the code
    if hasattr(exc, 'details') and isinstance(exc.details, dict):
        if exc.details.get('code') == '23505':
            return True

    # Fallback: check for specific PostgreSQL duplicate key error patterns
    # This is more robust than just checking for "duplicate" substring
    duplicate_patterns = [
        'duplicate key value violates unique constraint',
        'unique constraint',
        'already exists',
    ]
    error_lower = error_str.lower()

    # Only consider it a duplicate if multiple indicators are present
    indicators = sum(1 for pattern in duplicate_patterns if pattern in error_lower)
    return indicators >= 2


def is_foreign_key_violation(exc: Exception) -> bool:
    """
    Check if an exception represents a foreign key constraint violation.

    Args:
        exc: The exception to check

    Returns:
        True if this is a foreign key violation error, False otherwise
    """
    if isinstance(exc, ForeignKeyViolationError):
        return True

    if hasattr(exc, 'code') and exc.code == '23503':
        return True

    error_str = str(exc)
    if '"code":"23503"' in error_str or "'code': '23503'" in error_str:
        return True

    if hasattr(exc, 'pgcode') and exc.pgcode == '23503':
        return True

    return False


def is_not_null_violation(exc: Exception) -> bool:
    """
    Check if an exception represents a NOT NULL constraint violation.

    Args:
        exc: The exception to check

    Returns:
        True if this is a NOT NULL violation error, False otherwise
    """
    if isinstance(exc, NotNullViolationError):
        return True

    if hasattr(exc, 'code') and exc.code == '23502':
        return True

    error_str = str(exc)
    if '"code":"23502"' in error_str or "'code': '23502'" in error_str:
        return True

    if hasattr(exc, 'pgcode') and exc.pgcode == '23502':
        return True

    return False


def wrap_database_error(exc: Exception) -> DatabaseError:
    """
    Convert a generic exception into a specific DatabaseError subclass.

    Args:
        exc: The exception to wrap

    Returns:
        A DatabaseError instance (or subclass)
    """
    if isinstance(exc, DatabaseError):
        return exc

    error_msg = str(exc)
    error_code = None

    # Try to extract error code
    if hasattr(exc, 'code'):
        error_code = exc.code
    elif hasattr(exc, 'pgcode'):
        error_code = exc.pgcode

    # Return specific error types based on detection
    if is_duplicate_error(exc):
        return DuplicateKeyError(
            f"Duplicate key constraint violation: {error_msg}",
            original_error=exc,
            error_code=error_code or '23505'
        )
    elif is_foreign_key_violation(exc):
        return ForeignKeyViolationError(
            f"Foreign key constraint violation: {error_msg}",
            original_error=exc,
            error_code=error_code or '23503'
        )
    elif is_not_null_violation(exc):
        return NotNullViolationError(
            f"NOT NULL constraint violation: {error_msg}",
            original_error=exc,
            error_code=error_code or '23502'
        )
    else:
        return DatabaseError(
            f"Database error: {error_msg}",
            original_error=exc,
            error_code=error_code
        )


def get_user_friendly_db_error(exc: Exception) -> str:
    """
    Convert a database exception into a user-friendly error message.

    This is a helper function to provide better UX when database errors occur.

    Args:
        exc: The exception to convert

    Returns:
        A user-friendly error message

    Examples:
        >>> exc = Exception('{"code":"23505","message":"..."}')
        >>> get_user_friendly_db_error(exc)
        'This record already exists in the database.'

        >>> exc = Exception('{"code":"23503","message":"..."}')
        >>> get_user_friendly_db_error(exc)
        'Cannot delete this record because it is being used by other records.'
    """
    if is_duplicate_error(exc):
        return "This record already exists in the database."
    elif is_foreign_key_violation(exc):
        return "Cannot delete this record because it is being used by other records."
    elif is_not_null_violation(exc):
        return "Required field is missing. Please provide all necessary information."
    else:
        return "A database error occurred. Please try again."
