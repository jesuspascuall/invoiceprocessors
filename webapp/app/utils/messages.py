"""
User-friendly error and notification messages.
Centralizes every message shown to the user to keep consistency and
avoid exposing technical details.
"""

from flask import g

from app.services.i18n import translate

ERROR_MESSAGES = {
    'upload_failed': "We couldn't process the file. Please try again.",
    'invalid_format': 'The file format is not supported. Allowed formats: PDF, XML, JPG, PNG, TIF.',
    'file_too_large': 'The file is too large. Maximum size: 32 MB.',
    'processing_timeout': 'Processing is taking longer than expected. Please check again in a few minutes.',
    'ai_extraction_failed': "We couldn't extract the document data automatically.",
    'database_error': 'There was an error while saving the data. Please try again.',
    'authentication_required': 'You must sign in to continue.',
    'no_permission': "You don't have permission to access this resource.",
    'contact_match_failed': "We couldn't identify the contact automatically.",
    'export_failed': "We couldn't generate the export file.",
    'processor_not_found': 'The selected processor was not found.',
    'processor_archived': 'This processor is archived. Unarchive it to open it.',
    'invoice_not_found': 'The requested invoice was not found.',
    'no_file_selected': 'No file was selected.',
    'session_expired': 'Your session has expired. Please sign in again.',
    'invoice_exists': 'This invoice is already registered for this contact.',
}

SUCCESS_MESSAGES = {
    'upload_success': 'File processed successfully.',
    'contact_updated': 'Contact updated successfully.',
    'export_ready': 'Export completed. Download started.',
    'invoice_updated': 'Invoice updated successfully.',
    'invoice_deleted': 'Invoice deleted successfully.',
    'processor_created': 'Processor created successfully.',
    'processor_updated': 'Processor updated successfully.',
}

ERROR_TRANSLATION_KEYS = {
    key: f"messages.errors.{key}"
    for key in ERROR_MESSAGES
}

SUCCESS_TRANSLATION_KEYS = {
    key: f"messages.success.{key}"
    for key in SUCCESS_MESSAGES
}


def _current_language():
    try:
        return getattr(g, "current_language", None)
    except RuntimeError:
        return None


def get_error_message(key: str, default: str = None) -> str:
    """
    Obtiene un mensaje de error por su clave.

    Args:
        key: Clave del mensaje de error
        default: Mensaje por defecto si la clave no existe

    Returns:
        Mensaje de error amigable
    """
    if default is None:
        default = 'An unexpected error occurred. Please try again.'

    translation_key = ERROR_TRANSLATION_KEYS.get(key)
    if translation_key:
        return translate(_current_language(), translation_key, default=ERROR_MESSAGES.get(key, default))
    return translate(_current_language(), "errors.generic", default=ERROR_MESSAGES.get(key, default))


def get_success_message(key: str, default: str = None) -> str:
    """
    Obtiene un mensaje de éxito por su clave.

    Args:
        key: Clave del mensaje de éxito
        default: Mensaje por defecto si la clave no existe

    Returns:
        Mensaje de éxito amigable
    """
    if default is None:
        default = 'Operation completed successfully.'

    translation_key = SUCCESS_TRANSLATION_KEYS.get(key)
    if translation_key:
        return translate(_current_language(), translation_key, default=SUCCESS_MESSAGES.get(key, default))
    return SUCCESS_MESSAGES.get(key, default)
