"""
Log sanitization utilities to prevent sensitive data exposure in logs.

Provides functions to redact:
- Email addresses (PII)
- JWT tokens and API keys
- Sensitive file paths
- Stack trace credentials
"""

import re
from typing import Any, Dict, Optional


# Email pattern: matches standard email formats
_EMAIL_PATTERN = re.compile(
    r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',
    re.IGNORECASE
)

# JWT pattern: matches JWT tokens (header.payload.signature)
_JWT_PATTERN = re.compile(
    r'eyJ[a-zA-Z0-9_-]*\.eyJ[a-zA-Z0-9_-]*\.[a-zA-Z0-9_-]*'
)

# API key patterns: common formats (sk_, pk_, key_, api_, etc.)
_API_KEY_PATTERN = re.compile(
    r'\b(sk_|pk_|api_|key_|secret_|token_|bearer\s+)[a-zA-Z0-9_-]{10,}\b',
    re.IGNORECASE
)

# Supabase service role key pattern
_SUPABASE_KEY_PATTERN = re.compile(
    r'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+'
)

# Password patterns in URLs or config
_PASSWORD_PATTERN = re.compile(
    r'(password|passwd|pwd|secret)[\s]*[=:]\s*["\']?[^\s"\']+',
    re.IGNORECASE
)


def sanitize_email(email: Optional[str]) -> str:
    """
    Redact an email address, keeping only domain TLD for debugging.

    Example: "user@example.com" -> "***@***.com"
    """
    if not email:
        return "[empty]"

    match = _EMAIL_PATTERN.search(str(email))
    if match:
        # Extract TLD for minimal context
        parts = match.group().split('@')
        if len(parts) == 2:
            domain_parts = parts[1].split('.')
            tld = domain_parts[-1] if domain_parts else "***"
            return f"***@***.{tld}"

    return "[redacted-email]"


def sanitize_token(text: str) -> str:
    """
    Redact JWT tokens and API keys from text.

    Replaces tokens with [REDACTED-TOKEN] or [REDACTED-KEY].
    """
    if not text:
        return text

    result = str(text)

    # Redact JWTs
    result = _JWT_PATTERN.sub('[REDACTED-JWT]', result)
    result = _SUPABASE_KEY_PATTERN.sub('[REDACTED-KEY]', result)

    # Redact API keys
    result = _API_KEY_PATTERN.sub(r'\1[REDACTED]', result)

    # Redact passwords
    result = _PASSWORD_PATTERN.sub(r'\1=[REDACTED]', result)

    return result


def sanitize_path(path: Optional[str], keep_filename: bool = True) -> str:
    """
    Sanitize file paths to avoid exposing directory structure.

    Args:
        path: File path to sanitize
        keep_filename: If True, keeps the filename; otherwise fully redacts

    Example: "/home/user/uploads/secret.pdf" -> ".../secret.pdf"
    """
    if not path:
        return "[no-path]"

    path_str = str(path)

    # Handle both Windows and Unix paths
    separators = ['/', '\\']
    for sep in separators:
        if sep in path_str:
            parts = path_str.split(sep)
            if keep_filename and parts:
                filename = parts[-1]
                return f"...{sep}{filename}"
            return "[redacted-path]"

    # No separator found, return as-is (just a filename)
    return path_str


def sanitize_text(text: str) -> str:
    """
    General text sanitization: redacts emails, tokens, and sensitive patterns.

    Use this for sanitizing arbitrary text like error messages or stack traces.
    """
    if not text:
        return text

    result = str(text)

    # Redact emails
    result = _EMAIL_PATTERN.sub('[REDACTED-EMAIL]', result)

    # Redact tokens
    result = sanitize_token(result)

    return result


def sanitize_error_details(details: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sanitize a dictionary of error details for logging.

    Processes common fields like 'error_message', 'path', etc.
    """
    if not details:
        return details

    sanitized = {}

    for key, value in details.items():
        if value is None:
            sanitized[key] = value
            continue

        str_value = str(value)

        # Sanitize based on key type
        if key in ('email', 'sender', 'from', 'to', 'recipient'):
            sanitized[key] = sanitize_email(str_value)
        elif key in ('token', 'api_key', 'secret', 'password', 'authorization'):
            sanitized[key] = '[REDACTED]'
        elif key in ('path', 'file_path', 'filepath'):
            sanitized[key] = sanitize_path(str_value)
        elif key in ('error_message', 'message', 'error'):
            sanitized[key] = sanitize_text(str_value)
        else:
            # General sanitization for unknown fields
            sanitized[key] = sanitize_text(str_value)

    return sanitized


def safe_log_sender(sender: Optional[str], processor_id: Optional[str]) -> str:
    """
    Create a safe log message for email webhook events.

    Returns a formatted string with sanitized sender info.
    """
    safe_sender = sanitize_email(sender)
    # Processor ID is a UUID, generally safe but truncate for brevity
    safe_processor = str(processor_id)[:8] + "..." if processor_id else "[none]"
    return f"sender={safe_sender}, processor={safe_processor}"
