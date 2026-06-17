"""
Invoice export to Microsoft Dynamics 365 Business Central.

This module handles exporting verified invoices as Purchase Invoices in BC.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.services.db import supabase_client
from app.services.db_shared import supabase_client_service_role

from .api_client import DynamicsAPIClient, DynamicsAPIError
from .config import get_dynamics_config

logger = logging.getLogger(__name__)


def export_invoice_to_dynamics(
    invoice_id: int,
    processor_id: str,
    owner_id: str,
    export_id: Optional[str] = None,
    *,
    use_service_role: bool = False,
) -> Dict[str, Any]:
    """
    Export a verified invoice to Business Central as a Purchase Invoice.

    Args:
        invoice_id: The invoice ID (integer) from our database.
        processor_id: The processor ID.
        owner_id: The owner ID.
        export_id: Optional existing export record ID (for retries).
        use_service_role: Use service role client (for Celery tasks).

    Returns:
        Dict with status and export details.

    Raises:
        DynamicsAPIError: On API communication errors.
    """
    supabase = supabase_client_service_role() if use_service_role else supabase_client()
    now = datetime.now(timezone.utc).isoformat()

    # Get or create export record
    if export_id:
        export_record = _get_export_record(supabase, export_id)
    else:
        export_record = _get_or_create_export_record(
            supabase, invoice_id, processor_id, owner_id
        )
        export_id = export_record["id"]

    # Check if already exported
    if export_record.get("status") == "exported":
        logger.info(f"Invoice {invoice_id} already exported")
        return {
            "status": "exported",
            "bc_purchase_invoice_id": export_record.get("bc_purchase_invoice_id"),
            "bc_document_number": export_record.get("bc_document_number"),
        }

    # Update status to processing
    _update_export_record(supabase, export_id, {
        "status": "processing",
        "updated_at": now,
    })

    try:
        # Get Dynamics config
        config = get_dynamics_config(processor_id, owner_id)
        if not config:
            raise ValueError("No Dynamics configuration found")

        if not config.get("invoice_export_enabled"):
            _update_export_record(supabase, export_id, {
                "status": "skipped",
                "error_message": "Invoice export is disabled",
                "updated_at": now,
            })
            return {"status": "skipped", "reason": "export_disabled"}

        company_id = config.get("company_id")
        if not company_id:
            raise ValueError("No company selected in Dynamics configuration")

        # Get invoice data
        invoice = _get_invoice(supabase, invoice_id)
        if not invoice:
            raise ValueError(f"Invoice {invoice_id} not found")

        # Verify that invoice is marked as verified before export
        if not invoice.get("verified"):
            _update_export_record(supabase, export_id, {
                "status": "failed",
                "error_message": "Invoice must be verified before export",
                "updated_at": now,
            })
            return {"status": "error", "error": "not_verified"}

        # Get invoice items
        items = _get_invoice_items(supabase, invoice_id)

        # Get vendor mapping for the contact
        contact_id = invoice.get("contact_id")
        if not contact_id:
            _update_export_record(supabase, export_id, {
                "status": "failed",
                "error_message": "Invoice has no associated contact",
                "updated_at": now,
            })
            return {"status": "error", "error": "no_contact"}

        vendor_mapping = _get_vendor_mapping(supabase, processor_id, contact_id)
        if not vendor_mapping:
            _update_export_record(supabase, export_id, {
                "status": "failed",
                "error_message": "Contact is not linked to a BC vendor. Sync vendors first.",
                "updated_at": now,
            })
            return {"status": "error", "error": "vendor_not_mapped"}

        if vendor_mapping.get("bc_deleted"):
            _update_export_record(supabase, export_id, {
                "status": "failed",
                "error_message": "Vendor has been deleted in Business Central",
                "updated_at": now,
            })
            return {"status": "error", "error": "vendor_deleted"}

        # Build Purchase Invoice payload
        bc_vendor_id = vendor_mapping.get("bc_vendor_id")
        payload = _build_purchase_invoice_payload(
            invoice, items, bc_vendor_id, config,
            processor_id=processor_id, owner_id=owner_id
        )

        # Create in Business Central (use context manager to ensure cleanup)
        with DynamicsAPIClient(
            processor_id, owner_id, use_service_role=use_service_role
        ) as client:
            result = client.create_purchase_invoice(company_id, payload)

        bc_invoice_id = result.get("id")
        bc_document_number = result.get("number")

        # Update export record with success
        _update_export_record(supabase, export_id, {
            "status": "exported",
            "bc_purchase_invoice_id": bc_invoice_id,
            "bc_document_number": bc_document_number,
            "exported_at": now,
            "updated_at": now,
            "error_message": None,
        })

        # Update config stats
        _increment_export_stats(supabase, processor_id, owner_id)

        logger.info(
            f"Invoice {invoice_id} exported to BC as Purchase Invoice "
            f"{bc_document_number} (ID: {bc_invoice_id})"
        )

        return {
            "status": "exported",
            "bc_purchase_invoice_id": bc_invoice_id,
            "bc_document_number": bc_document_number,
        }

    except DynamicsAPIError as e:
        logger.error(f"API error exporting invoice {invoice_id}: {e}")
        attempts = export_record.get("export_attempts", 0) + 1
        _update_export_record(supabase, export_id, {
            "status": "failed",
            "error_message": str(e),
            "export_attempts": attempts,
            "updated_at": now,
        })
        raise

    except Exception as e:
        logger.error(f"Error exporting invoice {invoice_id}: {e}")
        attempts = export_record.get("export_attempts", 0) + 1
        _update_export_record(supabase, export_id, {
            "status": "failed",
            "error_message": str(e),
            "export_attempts": attempts,
            "updated_at": now,
        })
        return {"status": "error", "error": str(e)}


def get_pending_exports(
    status: str = "failed",
    max_attempts: int = 3,
) -> List[Dict[str, Any]]:
    """
    Get export records pending retry.

    Args:
        status: The status to filter by (default: 'failed').
        max_attempts: Maximum export attempts to consider.

    Returns:
        List of export records eligible for retry.
    """
    supabase = supabase_client()

    result = supabase.table("dynamics_invoice_export").select(
        "id, invoice_id, processor_id, owner_id, export_attempts, error_message"
    ).eq(
        "status", status
    ).lt(
        "export_attempts", max_attempts
    ).execute()

    return result.data or []


def get_export_status(invoice_id: int) -> Optional[Dict[str, Any]]:
    """
    Get the export status for an invoice.

    Args:
        invoice_id: The invoice UUID.

    Returns:
        Export record if exists, None otherwise.
    """
    supabase = supabase_client()

    result = supabase.table("dynamics_invoice_export").select("*").eq(
        "invoice_id", invoice_id
    ).execute()

    if result.data:
        return result.data[0]
    return None


def create_export_record(
    invoice_id: int,
    processor_id: str,
    owner_id: str,
) -> Dict[str, Any]:
    """
    Create a new export record for an invoice.

    Args:
        invoice_id: The invoice UUID.
        processor_id: The processor ID.
        owner_id: The owner ID.

    Returns:
        The created export record.
    """
    supabase = supabase_client()
    now = datetime.now(timezone.utc).isoformat()

    data = {
        "invoice_id": invoice_id,
        "processor_id": processor_id,
        "owner_id": owner_id,
        "status": "pending",
        "export_attempts": 0,
        "created_at": now,
        "updated_at": now,
    }

    result = supabase.table("dynamics_invoice_export").insert(data).execute()
    return result.data[0] if result.data else data


# -----------------------------------------------------------------------------
# Private helper functions
# -----------------------------------------------------------------------------


def _get_export_record(supabase, export_id: str) -> Optional[Dict[str, Any]]:
    """Get export record by ID."""
    result = supabase.table("dynamics_invoice_export").select("*").eq(
        "id", export_id
    ).single().execute()
    return result.data


def _get_or_create_export_record(
    supabase, invoice_id: int, processor_id: str, owner_id: str
) -> Dict[str, Any]:
    """Get existing export record or create a new one."""
    # Search by both processor_id and invoice_id to match the unique constraint
    result = supabase.table("dynamics_invoice_export").select("*").eq(
        "processor_id", processor_id
    ).eq(
        "invoice_id", invoice_id
    ).execute()

    if result.data:
        return result.data[0]

    # Create new record
    now = datetime.now(timezone.utc).isoformat()
    data = {
        "invoice_id": invoice_id,
        "processor_id": processor_id,
        "owner_id": owner_id,
        "status": "pending",
        "export_attempts": 0,
        "created_at": now,
        "updated_at": now,
    }

    insert_result = supabase.table("dynamics_invoice_export").insert(data).execute()
    return insert_result.data[0] if insert_result.data else data


def _update_export_record(supabase, export_id: str, data: Dict[str, Any]) -> None:
    """Update an export record."""
    supabase.table("dynamics_invoice_export").update(data).eq(
        "id", export_id
    ).execute()


def _get_invoice(supabase, invoice_id: int) -> Optional[Dict[str, Any]]:
    """Get invoice by ID."""
    result = supabase.table("invoices").select("*").eq(
        "id", invoice_id
    ).single().execute()
    return result.data


def _get_invoice_items(supabase, invoice_id: int) -> List[Dict[str, Any]]:
    """Get invoice items/lines."""
    result = supabase.table("invoice_items").select("*").eq(
        "invoice_id", invoice_id
    ).order("line_number").execute()
    return result.data or []


def _get_vendor_mapping(
    supabase, processor_id: str, contact_id: str
) -> Optional[Dict[str, Any]]:
    """Get vendor mapping for a contact."""
    result = supabase.table("dynamics_vendor_mapping").select("*").eq(
        "processor_id", processor_id
    ).eq(
        "contact_id", contact_id
    ).execute()

    if result.data:
        return result.data[0]
    return None


def _build_purchase_invoice_payload(
    invoice: Dict[str, Any],
    items: List[Dict[str, Any]],
    vendor_id: str,
    config: Dict[str, Any],
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build the JSON payload for a BC Purchase Invoice.

    Maps our invoice fields to BC's expected format, including custom field mappings.
    """
    payload: Dict[str, Any] = {
        "vendorId": vendor_id,
        "vendorInvoiceNumber": invoice.get("invoice_number") or "",
    }

    # Invoice date (convert dd/mm/yyyy to yyyy-mm-dd if needed)
    invoice_date = invoice.get("issue_date") or invoice.get("invoice_date")
    if invoice_date:
        payload["invoiceDate"] = _format_date_for_bc(invoice_date)

    # Due date
    due_date = invoice.get("due_date")
    if due_date:
        payload["dueDate"] = _format_date_for_bc(due_date)

    # Currency
    currency = invoice.get("currency")
    if currency:
        payload["currencyCode"] = currency

    # Apply custom field mappings for header
    if processor_id and owner_id:
        try:
            from .field_mapping import get_mapped_fields_for_export
            mapped = get_mapped_fields_for_export(
                processor_id, owner_id, invoice, items
            )
            # Add mapped header fields
            payload.update(mapped.get("header_fields", {}))
        except Exception as e:
            logger.warning(f"Failed to apply field mappings: {e}")

    # Build invoice lines if items exist
    if items:
        lines = []

        # Get line field mappings if available
        line_mappings = []
        if processor_id and owner_id:
            try:
                from .field_mapping import get_mapped_fields_for_export
                mapped = get_mapped_fields_for_export(
                    processor_id, owner_id, invoice, items
                )
                line_mappings = mapped.get("line_fields", [])
            except Exception:
                pass

        for idx, item in enumerate(items, start=1):
            line = {
                "sequence": idx,
                "description": item.get("description") or item.get("concept") or "",
            }

            # Quantity
            quantity = item.get("quantity")
            if quantity is not None:
                try:
                    line["quantity"] = float(quantity)
                except (ValueError, TypeError):
                    line["quantity"] = 1.0

            # Unit cost (net price)
            net_price = item.get("net_price") or item.get("unit_price")
            if net_price is not None:
                try:
                    line["directUnitCost"] = float(net_price)
                except (ValueError, TypeError):
                    pass

            # Line amount (net total)
            net_total = item.get("net_total") or item.get("line_amount")
            if net_total is not None:
                try:
                    line["lineAmount"] = float(net_total)
                except (ValueError, TypeError):
                    pass

            # Add mapped custom fields for this line
            if idx - 1 < len(line_mappings):
                line.update(line_mappings[idx - 1])

            lines.append(line)

        payload["purchaseInvoiceLines"] = lines

    return payload


def _format_date_for_bc(date_value: Any) -> str:
    """
    Format a date value for BC API (YYYY-MM-DD).

    Handles:
    - datetime objects
    - ISO format strings (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)
    - dd/mm/yyyy format strings (European format)

    For 2-digit years, uses a sliding window approach:
    - Years 00-30 are interpreted as 2000-2030
    - Years 31-99 are interpreted as 1931-1999
    This ensures dates work correctly until ~2030 for recent invoices.
    """
    if not date_value:
        return ""

    if isinstance(date_value, datetime):
        return date_value.strftime("%Y-%m-%d")

    if isinstance(date_value, str):
        date_str = date_value.strip()

        # Already in ISO format (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)
        if "-" in date_str and len(date_str) >= 10:
            # Extract just the date part
            return date_str[:10]

        # dd/mm/yyyy format (European)
        if "/" in date_str:
            parts = date_str.split("/")
            if len(parts) == 3:
                try:
                    day, month, year = parts
                    day = day.strip()
                    month = month.strip()
                    year = year.strip()

                    # Handle 2-digit years with sliding window
                    if len(year) == 2:
                        year_int = int(year)
                        # Use sliding window: 00-30 -> 2000-2030, 31-99 -> 1931-1999
                        # This is more future-proof than a fixed threshold
                        if year_int <= 30:
                            year = f"20{year.zfill(2)}"
                        else:
                            year = f"19{year}"

                    # Validate and format
                    return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                except (ValueError, IndexError):
                    logger.warning(f"Failed to parse date: {date_str}")
                    return ""

    return str(date_value)


def _increment_export_stats(
    supabase, processor_id: str, owner_id: str
) -> None:
    """Increment export statistics in config."""
    # Get current stats
    result = supabase.table("processor_dynamics_config").select(
        "total_invoices_exported"
    ).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).single().execute()

    current_count = 0
    if result.data:
        current_count = result.data.get("total_invoices_exported", 0) or 0

    # Update
    supabase.table("processor_dynamics_config").update({
        "total_invoices_exported": current_count + 1,
        "last_invoice_export_at": datetime.now(timezone.utc).isoformat(),
    }).eq(
        "processor_id", processor_id
    ).eq(
        "owner_id", owner_id
    ).execute()
