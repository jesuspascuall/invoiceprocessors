"""
Invoice export to Factusol Cloud as Factura Recibida.

Handles:
- Exporting verified invoices to Factusol
- Field mapping from invoices to F_FAR (cabecera) and F_LFR (lineas)
- Tracking export status and retries
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..db_shared import _client, supabase_client_service_role
from .api_client import FactusolAPIClient, FactusolAPIError
from .config import (
    get_factusol_config,
    get_factusol_config_by_processor,
    increment_sync_stats,
    update_last_sync_time,
)
from .proveedor_sync import get_proveedor_mapping_by_contact

logger = logging.getLogger(__name__)

# Table names
FACTURA_EXPORT_TABLE = "factusol_factura_export"

# Mapping of invoice fields to Factusol F_FAR (factura recibida cabecera)
INVOICE_TO_FACTURA_MAPPING = {
    "invoice_number": "NUMFAR",    # Numero factura proveedor
    "issue_date": "FECFAR",        # Fecha factura
    "due_date": "FVCFAR",          # Fecha vencimiento
    "net_total": "BASFAR",         # Base imponible
    "tax_total": "IVAFAR",         # IVA
    "total": "TOTFAR",             # Total factura
}

# Mapping of invoice_items to Factusol F_LFR (lineas factura recibida)
LINE_TO_LINEA_MAPPING = {
    "description": "DESLFR",       # Descripcion
    "quantity": "CANLFR",          # Cantidad
    "net_price": "PRELFR",         # Precio unitario sin IVA
    "net_total": "TOTLFR",         # Importe linea sin IVA
    "discount_rate": "DTOLFR",     # % Descuento linea
    "vat_rate": "TIVLFR",          # Tipo IVA linea (%)
}


@dataclass
class ExportResult:
    """Result of an export operation."""
    success: bool = False
    factusol_id: Optional[str] = None
    numero_documento: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "factusol_id": self.factusol_id,
            "numero_documento": self.numero_documento,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


def _format_date(date_value: Any) -> Optional[str]:
    """
    Format date for Factusol API.

    Factusol expects YYYY-MM-DD format.
    Handles multiple input formats:
    - datetime objects
    - ISO format strings (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)
    - European format strings (DD/MM/YYYY)
    """
    if not date_value:
        return None

    if isinstance(date_value, datetime):
        return date_value.strftime("%Y-%m-%d")

    if isinstance(date_value, str):
        date_str = date_value.strip()

        # Try ISO format first (YYYY-MM-DD with optional time)
        if len(date_str) >= 10 and date_str[4] == "-" and date_str[7] == "-":
            try:
                dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
                return dt.strftime("%Y-%m-%d")
            except ValueError:
                pass

        # Try European format (DD/MM/YYYY)
        if len(date_str) >= 10 and date_str[2] == "/" and date_str[5] == "/":
            try:
                dt = datetime.strptime(date_str[:10], "%d/%m/%Y")
                return dt.strftime("%Y-%m-%d")
            except ValueError:
                pass

        # If already in YYYY-MM-DD format, return as is
        if len(date_str) == 10:
            return date_str

    return str(date_value)


def _format_decimal(value: Any) -> Optional[float]:
    """Format decimal value for Factusol API."""
    if value is None:
        return None
    try:
        return round(float(value), 2)
    except (ValueError, TypeError):
        return None


def get_export_record(
    invoice_id: int,
    processor_id: str,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get export record for an invoice.

    Args:
        invoice_id: Invoice ID.
        processor_id: Processor UUID.
        use_service_role: Use service role client.

    Returns:
        Export record dict or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(FACTURA_EXPORT_TABLE)
            .select("*")
            .eq("processor_id", processor_id)
            .eq("invoice_id", invoice_id)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to get export record: {e}")
        return None


def create_export_record(
    invoice_id: int,
    processor_id: str,
    owner_id: str,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Create an export record for tracking.

    Args:
        invoice_id: Invoice ID.
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role client.

    Returns:
        Created export record or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        result = (
            sb.table(FACTURA_EXPORT_TABLE)
            .insert({
                "invoice_id": invoice_id,
                "processor_id": processor_id,
                "owner_id": owner_id,
                "status": "pending",
                "export_attempts": 0,
            })
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to create export record: {e}")
        return None


def update_export_record(
    record_id: str,
    *,
    use_service_role: bool = False,
    **updates,
) -> Optional[Dict[str, Any]]:
    """
    Update an export record.

    Args:
        record_id: Export record UUID.
        use_service_role: Use service role client.
        **updates: Fields to update.

    Returns:
        Updated export record or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        result = (
            sb.table(FACTURA_EXPORT_TABLE)
            .update(updates)
            .eq("id", record_id)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Failed to update export record: {e}")
        return None


def get_invoice_with_items(
    invoice_id: int,
    *,
    use_service_role: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Get invoice with its line items.

    Args:
        invoice_id: Invoice ID.
        use_service_role: Use service role client.

    Returns:
        Invoice dict with items or None.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        # Get invoice
        invoice_result = (
            sb.table("invoices")
            .select("*")
            .eq("id", invoice_id)
            .limit(1)
            .execute()
        )

        if not invoice_result.data:
            return None

        invoice = invoice_result.data[0]

        # Get line items
        items_result = (
            sb.table("invoice_items")
            .select("*")
            .eq("invoice_id", invoice_id)
            .order("line_number")
            .execute()
        )

        invoice["items"] = items_result.data or []

        return invoice

    except Exception as e:
        logger.error(f"Failed to get invoice with items: {e}")
        return None


def build_factura_payload(
    invoice: Dict[str, Any],
    proveedor_codigo: str,
) -> Dict[str, Any]:
    """
    Build Factusol factura recibida payload from invoice.

    Args:
        invoice: Invoice dict.
        proveedor_codigo: Factusol CODPRO.

    Returns:
        Payload dict for F_FAR table.
    """
    payload = {"CODPRO": proveedor_codigo}

    for invoice_field, factusol_field in INVOICE_TO_FACTURA_MAPPING.items():
        value = invoice.get(invoice_field)
        if value is not None:
            if "date" in invoice_field.lower():
                payload[factusol_field] = _format_date(value)
            elif invoice_field in ("net_total", "tax_total", "total"):
                payload[factusol_field] = _format_decimal(value)
            else:
                payload[factusol_field] = str(value)

    return payload


def build_linea_payload(
    item: Dict[str, Any],
    numero_factura: str,
    line_number: int,
) -> Dict[str, Any]:
    """
    Build Factusol linea factura payload from invoice item.

    Args:
        item: Invoice item dict.
        numero_factura: Factusol NUMFAR.
        line_number: Line number.

    Returns:
        Payload dict for F_LFR table.
    """
    payload = {
        "NUMFAR": numero_factura,
        "LINLFR": line_number,
    }

    for item_field, factusol_field in LINE_TO_LINEA_MAPPING.items():
        value = item.get(item_field)
        if value is not None:
            if item_field in ("quantity", "net_price", "net_total", "discount_rate", "vat_rate"):
                payload[factusol_field] = _format_decimal(value)
            else:
                payload[factusol_field] = str(value)[:200]  # Limit description length

    # Calculate IVOLFR (importe IVA linea) = net_total * vat_rate / 100
    net_total = item.get("net_total")
    vat_rate = item.get("vat_rate")
    if net_total is not None and vat_rate is not None:
        try:
            iva_linea = float(net_total) * float(vat_rate) / 100
            payload["IVOLFR"] = _format_decimal(iva_linea)
        except (ValueError, TypeError):
            pass  # Skip if values can't be converted

    return payload


def export_invoice(
    invoice_id: int,
    processor_id: str,
    owner_id: str,
    *,
    use_service_role: bool = False,
    is_retry: bool = False,
) -> ExportResult:
    """
    Export a verified invoice to Factusol as Factura Recibida.

    Args:
        invoice_id: Invoice ID.
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        use_service_role: Use service role for DB operations.
        is_retry: Whether this is a retry attempt.

    Returns:
        ExportResult with success/failure info.
    """
    result = ExportResult()

    # Get or create export record
    export_record = get_export_record(
        invoice_id, processor_id, use_service_role=use_service_role
    )

    if not export_record:
        export_record = create_export_record(
            invoice_id, processor_id, owner_id, use_service_role=use_service_role
        )

    if not export_record:
        result.error_code = "record_creation_failed"
        result.error_message = "Failed to create export tracking record"
        return result

    # Check if already exported
    if export_record.get("status") == "completed":
        result.success = True
        result.factusol_id = export_record.get("factusol_factura_id")
        result.numero_documento = export_record.get("factusol_numero_documento")
        return result

    # Increment attempt counter
    attempts = (export_record.get("export_attempts") or 0) + 1
    update_export_record(
        export_record["id"],
        use_service_role=use_service_role,
        export_attempts=attempts,
        last_attempt_at=datetime.now(timezone.utc).isoformat(),
        status="processing",
    )

    # Get invoice with items
    invoice = get_invoice_with_items(invoice_id, use_service_role=use_service_role)
    if not invoice:
        result.error_code = "invoice_not_found"
        result.error_message = f"Invoice {invoice_id} not found"
        update_export_record(
            export_record["id"],
            use_service_role=use_service_role,
            status="failed",
            error_code=result.error_code,
            error_message=result.error_message,
        )
        return result

    # Get proveedor mapping
    contact_id = invoice.get("contact_id")
    if not contact_id:
        result.error_code = "no_contact"
        result.error_message = "Invoice has no associated contact"
        update_export_record(
            export_record["id"],
            use_service_role=use_service_role,
            status="failed",
            error_code=result.error_code,
            error_message=result.error_message,
        )
        return result

    mapping = get_proveedor_mapping_by_contact(
        processor_id, contact_id, use_service_role=use_service_role
    )

    if not mapping:
        result.error_code = "proveedor_not_mapped"
        result.error_message = (
            f"Contact {contact_id} is not mapped to a Factusol proveedor. "
            "Sync proveedores first or manually link the contact."
        )
        update_export_record(
            export_record["id"],
            use_service_role=use_service_role,
            status="failed",
            error_code=result.error_code,
            error_message=result.error_message,
        )
        return result

    proveedor_codigo = mapping["factusol_proveedor_codigo"]

    # Get ejercicio (fiscal year) from invoice date
    issue_date = invoice.get("issue_date")
    if issue_date:
        try:
            if isinstance(issue_date, str):
                ejercicio = issue_date[:4]
            else:
                ejercicio = str(issue_date.year)
        except Exception:
            ejercicio = str(datetime.now().year)
    else:
        ejercicio = str(datetime.now().year)

    try:
        with FactusolAPIClient(processor_id, owner_id, use_service_role=use_service_role) as client:
            # Build and send factura payload
            factura_payload = build_factura_payload(invoice, proveedor_codigo)
            factura_response = client.create_factura_recibida(ejercicio, factura_payload)

            # Get the created factura ID/number
            # The API may return the ID in 'resultado' or we use invoice_number
            numero_factura = invoice.get("invoice_number") or factura_payload.get("NUMFAR")

            # Create line items and track failures
            items = invoice.get("items", [])
            lines_succeeded = 0
            lines_failed = 0
            failed_lines = []

            for i, item in enumerate(items, start=1):
                linea_payload = build_linea_payload(item, numero_factura, i)
                try:
                    client.create_linea_factura(ejercicio, linea_payload)
                    lines_succeeded += 1
                except FactusolAPIError as e:
                    logger.warning(f"Failed to create line {i}: {e}")
                    lines_failed += 1
                    failed_lines.append(f"Line {i}: {str(e)[:100]}")

            # Determine export status based on line item results
            result.numero_documento = numero_factura
            result.factusol_id = factura_response.get("resultado") or numero_factura

            if lines_failed == 0:
                # All lines succeeded - complete success
                result.success = True
                export_status = "completed"
                error_msg = None
            elif lines_succeeded > 0:
                # Some lines failed - partial success
                result.success = True  # Header was created, treat as partial success
                export_status = "partial"
                error_msg = f"{lines_failed}/{len(items)} lines failed: {'; '.join(failed_lines[:3])}"
                logger.warning(f"Invoice {invoice_id} exported partially: {error_msg}")
            else:
                # All lines failed - header created but no lines
                result.success = False
                result.error_code = "all_lines_failed"
                result.error_message = f"All {lines_failed} line items failed"
                export_status = "partial"
                error_msg = result.error_message

            # Update export record
            update_export_record(
                export_record["id"],
                use_service_role=use_service_role,
                status=export_status,
                factusol_factura_id=result.factusol_id,
                factusol_numero_documento=result.numero_documento,
                exported_at=datetime.now(timezone.utc).isoformat(),
                error_code="partial_line_failure" if lines_failed > 0 else None,
                error_message=error_msg,
            )

            # Update stats only if header was created
            increment_sync_stats(processor_id, facturas_exported=1)
            update_last_sync_time(processor_id, sync_type="factura")

            if lines_failed == 0:
                logger.info(f"Invoice {invoice_id} exported to Factusol as {numero_factura}")
            else:
                logger.info(
                    f"Invoice {invoice_id} exported to Factusol as {numero_factura} "
                    f"({lines_succeeded}/{len(items)} lines succeeded)"
                )

    except FactusolAPIError as e:
        result.error_code = "api_error"
        result.error_message = str(e)
        logger.error(f"Factusol API error exporting invoice {invoice_id}: {e}")

        update_export_record(
            export_record["id"],
            use_service_role=use_service_role,
            status="failed",
            error_code=result.error_code,
            error_message=result.error_message,
        )

    except Exception as e:
        result.error_code = "unexpected_error"
        result.error_message = str(e)
        logger.error(f"Unexpected error exporting invoice {invoice_id}: {e}")

        update_export_record(
            export_record["id"],
            use_service_role=use_service_role,
            status="failed",
            error_code=result.error_code,
            error_message=result.error_message,
        )

    return result


def get_failed_exports(
    processor_id: Optional[str] = None,
    *,
    max_attempts: int = 3,
    limit: int = 10,
    use_service_role: bool = False,
) -> List[Dict[str, Any]]:
    """
    Get failed export records that can be retried.

    Args:
        processor_id: Filter by processor (optional for cron).
        max_attempts: Maximum attempts before giving up.
        limit: Maximum records to return.
        use_service_role: Use service role client.

    Returns:
        List of export records.
    """
    sb = supabase_client_service_role() if use_service_role else _client()

    try:
        query = (
            sb.table(FACTURA_EXPORT_TABLE)
            .select("*")
            .eq("status", "failed")
            .lt("export_attempts", max_attempts)
            .order("last_attempt_at")
            .limit(limit)
        )

        if processor_id:
            query = query.eq("processor_id", processor_id)

        result = query.execute()
        return result.data or []

    except Exception as e:
        logger.error(f"Failed to get failed exports: {e}")
        return []


def is_retryable_error(error_code: Optional[str]) -> bool:
    """
    Check if an export error is retryable.

    Args:
        error_code: Error code from export record.

    Returns:
        True if the error is retryable.
    """
    # Non-retryable errors
    non_retryable = {
        "proveedor_not_mapped",  # Requires user action
        "no_contact",            # Requires user action
        "invoice_not_found",     # Data issue
    }

    if not error_code:
        return True

    return error_code not in non_retryable
