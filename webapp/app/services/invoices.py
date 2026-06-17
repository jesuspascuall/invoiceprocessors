from __future__ import annotations

import io
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Dict, List, Any, Optional, Callable

from openai import OpenAI, APITimeoutError
from PIL import Image
import logging
from google import genai
from google.genai import types

from dotenv import load_dotenv
from flask import g, has_request_context, current_app

from . import db as db_service
from . import contact_match
from .db_custom_fields import build_invoice_schema, get_custom_fields_by_group, get_base_invoice_schema

from celery import shared_task
from app.services.socket_service import emit_status_update


from .i18n import translate
from .processing_state import error_label
from .usage_tracker import (
    can_process_invoice,
    increment_invoice_count,
    check_and_send_usage_notifications,
)

from .normalization import (
    normalize_boolean as _truthy_flag,
    coerce_int as _coerce_int,
    maybe_to_dict as _maybe_to_dict,
    is_number as _is_number,
    normalize_capitalized_text as _normalize_capitalized_text,
    normalize_percentage as _normalize_percentage_rates,
    normalize_tax_id as _normalize_tax_id_value,
    normalize_invoice_number as _coerce_invoice_number_value,
    normalize_postal_code as _normalize_postal_code_value,
    normalize_party_fields as _normalize_party_fields,
    coerce_embedding as _coerce_embedding,
    normalize_date_ddmmyyyy,
)
from .validations import compute_validation



INVOICE_EXTRACTION_MODEL = "gemini-3-flash-preview"
INVOICE_EXTRACTION_USER_MESSAGE = "Extract the required fields of the invoice and follow the JSON Schema."

INVOICE_SYSTEM_PROMPT = (
    "## Your mission:\n"
    "Extract structured data from invoices, filling only the fields specified in the schema_body\n"
    "\n"
    "## General Rules\n"
    "- Always follow the provided schema strictly -- do not add extra fields.\n"
    "- If a field cannot be found or is unclear, return the field empty.\n"
    "- Use a dot (.) as the decimal separator for all numeric values (e.g. 1234.56)\n"
    "- Respect the maxLength constraint for each field. Keep text concise.\n"
    "\n"
    "## Missing or Unclear Data\n"
    "- If any data cannot be determined confidently, return null or an empty field.\n"
    "- Do not infer or fabricate missing information, only output information that is implicitly in the invoice\n"
)


#-----------------------------------------------------------------------------------------

def _resolve_context(
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    owner = (owner_id or "").strip() or None
    processor = (processor_id or "").strip() or None
    if has_request_context():
        if owner is None:
            owner = getattr(g, "supabase_owner_id", None)
        if processor is None:
            processor = getattr(g, "supabase_processor_id", None)
    return owner, processor


def _current_language() -> Optional[str]:
    try:
        return getattr(g, "current_language", None)
    except RuntimeError:
        return None


def _processing_message(key: str, default: str, **params: Any) -> str:
    return translate(_current_language(), key, default=default, **params)


# Build the standardized response dictionary for every processed invoice
def _result(
    file_name: str,
    estado: str,
    detalle: str,
    codigo: Optional[str] = None,
    invoice_number: Optional[str] = None,
    invoice_id: Optional[Any] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "archivo": file_name,
        "estado": estado,
        "detalle": detalle,
    }
    if codigo:
        payload["codigo"] = codigo
        payload["etiqueta"] = error_label(codigo)
    if invoice_number:
        payload["invoice_number"] = invoice_number
    if invoice_id is not None:
        payload["invoice_id"] = invoice_id
    if extra:
        payload["extra"] = extra
    return payload



#-----------------------------------------------------------------------------------------


# --- Document Service Logic ---

def prepare_document(file_source: Path | bytes | bytearray, original_name: str | None = None) -> tuple[bytes, str]:
    """
    Reads a file source (Path or bytes) and prepares it for processing.
    Converts images (jpg, png, etc.) to PDF.
    Returns the file content as bytes and the filename (with .pdf extension if converted).
    """
    source_path = file_source if isinstance(file_source, Path) else None
    source_name = source_path.name if source_path else ""
    candidate_name = (original_name or source_name or "").strip()
    if not candidate_name and source_path:
        candidate_name = source_path.name
    if not candidate_name:
        candidate_name = "document" # Default fallback
        
    candidate_path = Path(candidate_name)
    suffix = candidate_path.suffix.lower()
    if not suffix and source_path:
        suffix = source_path.suffix.lower()
        
    # Read bytes
    try:
        if source_path:
            raw_bytes = source_path.read_bytes()
        else:
            raw_bytes = bytes(file_source) if file_source else b""
    except Exception as e:
        raise ValueError(f"Unable to read file: {e}")

    # Convert if image
    img_exts = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
    pdf_bytes = raw_bytes
    pdf_filename = candidate_path.with_suffix(".pdf").name
    
    if suffix in img_exts:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                buffer = io.BytesIO()
                img.save(buffer, format="PDF")
                pdf_bytes = buffer.getvalue()
        except Exception as e:
            raise ValueError(f"Failed to convert image to PDF: {e}")
    elif suffix == ".pdf":
        pdf_bytes = raw_bytes
        # If the original name didn't have .pdf (unlikely but possible), ensure it does
        if not candidate_name.lower().endswith(".pdf"):
             pdf_filename = candidate_name + ".pdf"
        else:
             pdf_filename = candidate_name
    else:
        # Original code: "Unsupported file type"
        raise ValueError(f"Unsupported file type: {suffix}")

    return pdf_bytes, pdf_filename

# --- AI Extraction Service Logic ---

def extract_invoice_data_gemini(
    file_bytes: bytes,
    filename: str,
    processor_id: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> dict:
    """
    Extracts invoice data using Gemini 3 Flash Preview (via google.genai).

    Args:
        file_bytes: The PDF file content as bytes
        filename: Original filename
        processor_id: Processor UUID for dynamic schema (uses context if not provided)
        owner_id: Owner UUID (uses context if not provided)

    Returns:
        Dictionary with extracted invoice data
    """
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("GOOGLE_API_KEY missing in environment variables")

    client_genai = genai.Client(api_key=api_key)

    # Upload to Gemini (requires file path)
    suffix = Path(filename).suffix
    if not suffix:
        suffix = ".pdf" # Default

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name

    gemini_file = None
    try:
        gemini_file = client_genai.files.upload(file=tmp_path, config={'display_name': filename})
    except Exception as e:
        try:
            os.remove(tmp_path)
        except Exception:
            pass  # Temp file cleanup failed silently
        raise RuntimeError(f"Failed to upload PDF to Gemini: {e}")

    # Cleanup temp file locally
    try:
        os.remove(tmp_path)
    except Exception:
        pass  # Temp file cleanup is non-critical

    # Build dynamic schema based on processor's custom fields
    # Falls back to base schema if no processor_id or no custom fields
    owner_ctx, processor_ctx = _resolve_context(owner_id, processor_id)
    try:
        gemini_schema = build_invoice_schema(processor_ctx, owner_id=owner_ctx)
    except Exception:
        try:
            gemini_schema = get_base_invoice_schema()
        except Exception as fallback_err:
             logging.error("Failed to load base invoice schema")
             raise fallback_err

    # Model Name
    target_model = INVOICE_EXTRACTION_MODEL

    try:
        response = client_genai.models.generate_content(
            model=target_model,
            contents=[INVOICE_EXTRACTION_USER_MESSAGE, gemini_file],
            config={
                'response_mime_type': 'application/json',
                'response_schema': gemini_schema,
                'system_instruction': INVOICE_SYSTEM_PROMPT,
            }
        )

        extracted = json.loads(response.text)

        if response.usage_metadata:
             input_tok = response.usage_metadata.prompt_token_count
             output_tok = response.usage_metadata.candidates_token_count
             extracted['_meta_usage'] = {"input_tokens": input_tok, "output_tokens": output_tok}

        return extracted

    except Exception as e:
        raise RuntimeError(f"Gemini API call failed: {e}")
    finally:
        # Cleanup remote file
        if gemini_file:
            try:
                client_genai.files.delete(name=gemini_file.name)
            except Exception:
                pass  # Remote file cleanup is non-critical


# --- Assign or create invoice's contact ---

def _resolve_contact_for_invoice(
    extracted_data: Dict[str, Any],
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Helper to determine contact/embedding logic for an invoice."""
    owner_ctx, processor_ctx = _resolve_context(owner_id, processor_id)
    updates: Dict[str, Any] = {
        "seller_similarity": None,
        "buyer_similarity": None,
        "contact_id": None,
        "contact_similarity": None,
        "own_similarity": None
    }

    seller = extracted_data.get("seller") or {}

    # === MATCHING DE BUYER CON PROCESSOR IDENTITIES ===
    # 0. Check if processor has multiple identities
    if processor_ctx:
        try:
            from . import processor_info
            identities = processor_info.get_processor_identities(processor_ctx, owner_id=owner_ctx)

            if len(identities) > 1:
                buyer_data = extracted_data.get("buyer") or {}

                def _bg_mk_text(n: Any, t: Any) -> str:
                    nn = ("" if n is None else str(n)).strip().upper()
                    tt = ("" if t is None else str(t)).strip().upper()
                    return (nn + " " + tt).strip()

                b_txt = _bg_mk_text(buyer_data.get("name"), buyer_data.get("tax_id"))
                buyer_embedding = None

                if os.getenv("OPENAI_API_KEY") and b_txt:
                    try:
                        client = OpenAI()
                        buyer_embedding = client.embeddings.create(
                            model="text-embedding-3-small",
                            input=b_txt,
                        ).data[0].embedding
                    except Exception:
                        pass

                def _ensure_buyer_name_embedding():
                     name_val = (buyer_data.get("name") or "").strip()
                     if not name_val or not os.getenv("OPENAI_API_KEY"): return None
                     try:
                          client = OpenAI()
                          return client.embeddings.create(model="text-embedding-3-small", input=name_val).data[0].embedding
                     except:
                          return None

                from . import processor_identity_match
                identity_match, identity_sim = processor_identity_match.find_processor_identity_match(
                    buyer_data,
                    buyer_embedding=buyer_embedding,
                    ensure_name_embedding=_ensure_buyer_name_embedding,
                    owner_id=owner_ctx,
                    processor_id=processor_ctx,
                )

                if identity_match and identity_match.get("id"):
                    updates["processor_identity_id"] = identity_match.get("id")
                    updates["own_similarity"] = identity_sim

        except Exception:
            # Silent fail for identity logic to avoid blocking main flow
            pass

    
    # 1. Generate Embeddings (Seller only for Purchase)
    def _mk_text(n: Any, t: Any) -> str:
        nn = ("" if n is None else str(n)).strip().upper()
        tt = ("" if t is None else str(t)).strip().upper()
        return (nn + " " + tt).strip()

    s_txt = _mk_text(seller.get("name"), seller.get("tax_id"))
    seller_embedding: List[float] | None = None
    
    try:
        load_dotenv()
        if os.getenv("OPENAI_API_KEY"):
            # Reuse global client or instantiate new one
            client = OpenAI()
            if s_txt:
                seller_embedding = client.embeddings.create(
                    model="text-embedding-3-small",
                    input=s_txt,
                ).data[0].embedding
    except Exception:
        seller_embedding = None

    # 2. Find Existing Match
    seller_name_embedding = None
    def _ensure_name_embedding() -> List[float] | None:
        nonlocal seller_name_embedding
        if seller_name_embedding: return seller_name_embedding
        name_val = (seller.get("name") or "").strip()
        if not name_val or not os.getenv("OPENAI_API_KEY"): return None
        try:
             client = OpenAI()
             seller_name_embedding = client.embeddings.create(
                 model="text-embedding-3-small",
                 input=name_val,
             ).data[0].embedding
        except: return None
        return seller_name_embedding

    match_row, match_sim = contact_match.find_existing_contact_match(
        seller,
        counterparty_embedding=seller_embedding,
        ensure_name_embedding=_ensure_name_embedding,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
    )

    if match_row and match_row.get("id"):
        updates["contact_id"] = match_row.get("id")
        updates["contact_similarity"] = match_sim
        if match_row.get("name"): updates["seller_name"] = match_row.get("name")
        if match_row.get("tax_id"): updates["seller_tax_id"] = match_row.get("tax_id")
        if match_row.get("address"): updates["seller_address"] = match_row.get("address")

    # 3. Create provisional contact if needed
    if not updates.get("contact_id"):
        has_id = (seller.get("name") or "").strip() or (seller.get("tax_id") or "").strip()
        if has_id:
             cp = {k: seller.get(k) for k in ("name", "tax_id", "address", "city", "postal_code", "province", "country", "email", "contact_number")}
             cp["verified"] = False
             if s_txt: cp["search_text"] = s_txt
             if seller_embedding: cp["embedding"] = seller_embedding
             ne = _ensure_name_embedding()
             if ne: cp["name_embedding"] = ne

             # Include custom fields for the contact
             contact_custom = _extract_contact_custom_fields(seller)
             if contact_custom:
                 cp["custom_fields"] = contact_custom

             cid, _ = db_service.ensure_contact(cp, owner_id=owner_ctx, processor_id=processor_ctx)
             if cid: updates["contact_id"] = cid

    return updates


# --- Custom Fields Extraction Helper ---

# Base fields that are NOT custom (these are the mandatory fields in the schema)
# Note: due_date is included because it has a dedicated column in the invoices table
BASE_INVOICE_FIELDS = {
    "invoice_number", "issue_date", "due_date", "language", "payment_method",
    "seller", "buyer", "items", "totals",
}
BASE_SELLER_BUYER_FIELDS = {
    "name", "tax_id", "address", "postal_code", "city",
    "province", "country", "contact_number", "email",
}

BASE_TOTALS_FIELDS = {
    "net_worth", "vat", "gross_worth", "currency",
}
BASE_ITEM_FIELDS = {
    "description", "quantity", "net_price", "discount_rate",
    "net_total", "vat_rate", "gross_total",
}


def _extract_contact_custom_fields(seller: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract custom fields from seller data for storage in contacts.custom_fields.

    Returns:
        Dictionary of custom field values (without prefix), or empty dict if no custom fields
    """
    contact_custom: Dict[str, Any] = {}
    for key, value in seller.items():
        if key not in BASE_SELLER_BUYER_FIELDS:
            if value is not None and value != "":
                contact_custom[key] = value
    return contact_custom


def _extract_custom_fields_from_data(
    extracted_data: Dict[str, Any],
    seller: Dict[str, Any],
    totals: Dict[str, Any],
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Extract custom field values from the extracted invoice data.

    This function identifies fields that are NOT part of the base schema
    and collects them into a dictionary for storage in the custom_fields JSONB column.

    Note: Identity (buyer) fields are NOT extracted as custom fields.
    The identity group only supports mandatory name/tax_id fields.

    Returns:
        Dictionary of custom field values, or empty dict if no custom fields
    """
    custom_fields: Dict[str, Any] = {}

    # 1. Extract invoice-level custom fields
    for key, value in extracted_data.items():
        if key not in BASE_INVOICE_FIELDS and key != "_meta_usage":
            if value is not None and value != "":
                custom_fields[f"invoice_{key}"] = value

    # 2. Extract seller (contact) custom fields
    for key, value in seller.items():
        if key not in BASE_SELLER_BUYER_FIELDS:
            if value is not None and value != "":
                custom_fields[f"contact_{key}"] = value

    # 3. Extract totals custom fields
    for key, value in totals.items():
        if key not in BASE_TOTALS_FIELDS:
            if value is not None and value != "":
                custom_fields[f"totals_{key}"] = value

    return custom_fields


def _extract_item_custom_fields(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract custom fields from a single invoice item.

    Returns:
        Dictionary of custom field values for the item
    """
    extra_fields: Dict[str, Any] = {}

    for key, value in item.items():
        if key not in BASE_ITEM_FIELDS:
            if value is not None and value != "":
                extra_fields[key] = value

    return extra_fields


# --- Invoice Persistence Logic ---

def persist_invoice_data(
    extracted_data: dict,
    file_bytes: bytes,
    filename: str,
    owner_id: str,
    processor_id: str | None = None,
    replace_existing: bool = False,
    extra_row_data: Dict[str, Any] | None = None
) -> dict:
    """
    Persists the extracted invoice data to Supabase.
    """
    owner_ctx, processor_ctx = _resolve_context(owner_id, processor_id)
    if not owner_ctx:
        raise ValueError("Missing owner_id context")

    # Auto-resolve processor if missing (Worker scenario)
    if not processor_ctx:
        try:
            # Try fetching primary processor for this owner
            proc_row = db_service.fetch_primary_processor(owner_id=owner_ctx)
            if proc_row:
                processor_ctx = proc_row.get("id")
        except Exception:
            pass  # Silently continue - will fail later if processor is required

    # 1. Normalization & Preparation
    invoice_no = extracted_data.get("invoice_number")

    # 1.5. Check for duplicates BEFORE attempting insert
    # The unique constraint includes type_invoice which is often NULL,
    # so NULL values won't trigger the constraint. We need explicit check.
    contact_id = (extra_row_data or {}).get("contact_id") if extra_row_data else None
    if invoice_no and contact_id:
        try:
            existing = db_service.invoice_exists(
                invoice_no,
                contact_id,
                owner_id=owner_ctx,
                processor_id=processor_ctx
            )
            if existing and not replace_existing:
                from .db_exceptions import DuplicateKeyError
                raise DuplicateKeyError(f"Duplicate invoice: {invoice_no} already exists for this contact")
        except DuplicateKeyError:
            # Re-raise DuplicateKeyError (our duplicate error)
            raise
        except Exception:
            # Silently continue - duplicate check is not critical
            pass
    # Date normalization
    issue_date = extracted_data.get("issue_date")
    if issue_date:
        issue_date = normalize_date_ddmmyyyy(issue_date)

    due_date = extracted_data.get("due_date")
    if due_date:
        due_date = normalize_date_ddmmyyyy(due_date)

    seller = extracted_data.get("seller") or {}
    buyer = extracted_data.get("buyer") or {}
    totals = extracted_data.get("totals") or {}

    # Flatten structure for row_general
    row_general = {
        "invoice_number": invoice_no,
        "issue_date": issue_date,
        "due_date": due_date,
        "language": extracted_data.get("language"),
        "doc_name": filename,
        "payment_method": extracted_data.get("payment_method"),

        # Seller
        "seller_name": seller.get("name"),
        "seller_tax_id": seller.get("tax_id"),
        "seller_address": seller.get("address"),
        "seller_city": seller.get("city"),
        "seller_postal_code": seller.get("postal_code"),
        "seller_province": seller.get("province"),
        "seller_country": seller.get("country"),
        "seller_email": seller.get("email"),
        "seller_contact_number": seller.get("contact_number"),

        # Buyer (only mandatory fields - identity group does not support custom fields)
        "buyer_name": buyer.get("name"),
        "buyer_tax_id": buyer.get("tax_id"),

        # Totals
        "net_worth": totals.get("net_worth"),
        "total_vat": totals.get("vat"),
        "gross_worth": totals.get("gross_worth"),
        "currency": totals.get("currency"),
    }

    # 2. Extract and store custom fields
    custom_fields_data = _extract_custom_fields_from_data(
        extracted_data,
        seller,
        totals,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
    )
    if custom_fields_data:
        row_general["custom_fields"] = custom_fields_data

    if extra_row_data:
        row_general.update(extra_row_data)

    # 3. Insert Invoice first (without pdf_path)
    try:
        inv_id = db_service.insert_invoice(
            row_general,
            owner_id=owner_ctx,
            processor_id=processor_ctx,
        )
    except Exception as e:
        from .db_exceptions import is_duplicate_error
        # Handle simple duplicate
        if is_duplicate_error(e) and replace_existing:
             # handle replace if needed (not fully implemented in original persistence either)
             raise e
        raise e

    if not inv_id:
        raise ValueError("Failed to insert invoice")

    # 4. Upload processed PDF with invoice_id in filename
    try:
        storage_path = db_service.storage_upload_invoice_pdf(
            file_bytes,
            invoice_number=invoice_no or "unknown",
            preferred_name=filename,
            invoice_id=inv_id,
            owner_id=owner_ctx,
            processor_id=processor_ctx,
        )
        if storage_path:
            # Update invoice with pdf_path
            db_service.update_invoice(
                inv_id,
                {"pdf_path": storage_path},
                owner_id=owner_ctx,
                processor_id=processor_ctx,
            )
    except Exception:
        pass  # PDF upload failure is non-critical, invoice is already saved

    # 5. Insert Items (with custom field support)
    items = extracted_data.get("items") or []
    rows_items = []
    for i, it in enumerate(items, start=1):
        q = it.get("quantity")
        p = it.get("net_price")
        dr = it.get("discount_rate")
        item_row = {
            "line_number": i,
            "description": it.get("description"),
            "quantity": q,
            "net_price": p,
            "net_total": it.get("net_total"),
            "vat_rate": it.get("vat_rate"),
            "gross_total": it.get("gross_total"),
            "discount_rate": dr,
        }
        # Extract custom fields for this item
        item_custom_fields = _extract_item_custom_fields(it)
        if item_custom_fields:
            item_row["custom_fields"] = item_custom_fields
        rows_items.append(item_row)

    db_service.insert_invoice_items(
        rows_items,
        invoice_id=inv_id,
        owner_id=owner_ctx,
        processor_id=processor_ctx,
    )
    
    return {"invoice_id": inv_id, "status": "success", "rows": rows_items}

#-----------------------------------------------------------------------------------------

def process_invoice(
    file_source: Path | bytes | bytearray,
    original_name: str | None = None,
    *,
    owner_id: Optional[str] = None,
    processor_id: Optional[str] = None,
    replace_existing: bool = False,
) -> Dict[str, Any]:
    """
    Process an invoice using the modular pipeline:
    1. Prepare (convert to PDF)
    2. Extract (Gemini AI)
    3. Persist (Supabase)
    Includes logic for contact matching and usage tracking.
    """
    owner_ctx, processor_ctx = _resolve_context(owner_id, processor_id)
    
    def _error_result(code: str, detail: str, invoice_no: str | None = None) -> Dict[str, Any]:
         msg = _processing_message(f"processing.errors.{code}", detail)
         return _result(original_name or "document", "error", msg, codigo=code, invoice_number=invoice_no)

    # 0. Check Limits
    can, limit_msg = can_process_invoice(owner_ctx)
    if not can:
         return _error_result("usage_limit", limit_msg or "Usage limit reached")

    # 1. Prepare
    try:
        pdf_bytes, pdf_filename = prepare_document(file_source, original_name)
    except Exception as e:
        return _error_result("conversion_failed", f"Failed to prepare file: {e}")

    # 2. Extract (with dynamic schema based on processor's custom fields)
    try:
        extracted = extract_invoice_data_gemini(
            pdf_bytes,
            pdf_filename,
            processor_id=processor_ctx,
            owner_id=owner_ctx,
        )
    except Exception as e:
        return _error_result("ai_error", f"AI Extraction failed: {e}")

    # 3. Resolve Contact & Context
    try:
        invoice_no = extracted.get("invoice_number")
        contact_updates = _resolve_contact_for_invoice(extracted, owner_id=owner_ctx, processor_id=processor_ctx)
        
        # 4. Usage Tokens
        usage_meta = extracted.pop('_meta_usage', {})
        
        extra_data = {}
        extra_data.update(contact_updates)
        extra_data.update(usage_meta)
    except Exception as e:
        return _error_result("processing_error", f"Contact resolution failed: {e}")

    # 5. Persist
    try:
        result = persist_invoice_data(
            extracted,
            pdf_bytes,
            pdf_filename,
            owner_id=owner_ctx or "",
            processor_id=processor_ctx,
            replace_existing=replace_existing,
            extra_row_data=extra_data
        )
    except Exception as e:
        from .db_exceptions import is_duplicate_error, DuplicateKeyError
        # Check for duplicate errors (both application-level and database-level)
        if isinstance(e, DuplicateKeyError) or is_duplicate_error(e):
             # Increment usage for duplicates too (legacy behavior)
             try:
                increment_invoice_count(owner_ctx)
                check_and_send_usage_notifications(owner_ctx)
             except: pass
             return _error_result("duplicada", f"Duplicate invoice: {invoice_no}", invoice_no=invoice_no)
        # Handle validation errors
        if isinstance(e, ValueError):
            return _error_result("supabase_write_failed", f"Validation error: {e}", invoice_no=invoice_no)
        # All other database or processing errors
        return _error_result("supabase_write_failed", f"Database error: {e}", invoice_no=invoice_no)

    # 6. Increment Counters (Success)
    try:
        increment_invoice_count(owner_ctx)
        check_and_send_usage_notifications(owner_ctx)
    except: pass
    
    msgs = []
    if pdf_filename.lower().endswith(".pdf") and not (original_name or "").lower().endswith(".pdf"):
         msgs.append(f"Converted to {pdf_filename}")
    items_count = len(result.get("rows", []))
    msgs.append(f"Saved {items_count} items")
    
    return _result(
        pdf_filename,
        "ok",
        "; ".join(msgs),
        invoice_number=invoice_no,
        invoice_id=result.get("invoice_id")
    )


#-----------------------------------------------------------------------------------------
# Legacy function removed - use is_duplicate_error from db_exceptions instead
#-----------------------------------------------------------------------------------------


@shared_task(bind=True, max_retries=3)
def process_invoice_job(self, file_path_str: str, user_id: str, processor_id: str, batch_id: str | None = None, original_filename: str | None = None, tracking_token: str | None = None):
    """
    Celery task to process a single invoice.
    Delegates the actual logic to process_invoice
    to ensure consistency (contact matching, usage tracking, etc).
    """
    from app.services.processing_state import tracker as processing_tracker

    logger = logging.getLogger(__name__)
    filename = original_filename or Path(file_path_str).name

    # Initialize tracker
    state = processing_tracker(owner_id=user_id, processor_id=processor_id)

    emit_status_update(user_id, batch_id, filename, "processing", message="Starting processing")

    file_path = Path(file_path_str)

    try:
        # 1. Read File
        raw_bytes = None
        is_storage = "::" in file_path_str

        if is_storage:
             # db_service is already imported as db_service
             try:
                 raw_bytes = db_service.storage_download_invoice_pdf(file_path_str, owner_id=user_id, processor_id=processor_id)
             except Exception:
                 emit_status_update(user_id, batch_id, filename, "error", message="Storage download error")
                 state.record_error(tracking_token, filename, "storage_error", "Storage download error")
                 return {"status": "error", "reason": "Storage download error"}
             if not raw_bytes:
                 emit_status_update(user_id, batch_id, filename, "error", message="Storage download failed")
                 state.record_error(tracking_token, filename, "read_failed", "Storage download failed")
                 return {"status": "error", "reason": "Storage download failed"}
        else:
            # Local file
            if not file_path.exists():
                 emit_status_update(user_id, batch_id, filename, "error", message="File not found")
                 state.record_error(tracking_token, filename, "read_failed", "File not found")
                 return {"status": "error", "reason": "File not found"}
            raw_bytes = file_path.read_bytes()

        # 2. Call Unified Service
        emit_status_update(user_id, batch_id, filename, "processing", message="Processing Document...")

        original_name_arg = original_filename or (file_path.name if not is_storage else "sourcedoc")

        # internal call to process_invoice which is in this same file now
        result = process_invoice(
            file_source=raw_bytes,
            original_name=original_name_arg,
            owner_id=user_id,
            processor_id=processor_id
        )

        # 3. Handle Result
        status = result.get("estado", "error")
        detail = result.get("detalle", "")

        if status in ("ok", "success"):
             invoice_id = result.get("invoice_id")
             emit_status_update(
                 user_id,
                 batch_id,
                 filename,
                 "complete",
                 message="Processing complete",
                 details={"invoice_id": invoice_id}
             )
             # Update tracker: success
             if tracking_token:
                 state.finish_success(tracking_token)
             state.clear_for_name(filename)
             return {"status": "success", "invoice_id": invoice_id}
        else:
             # Error case
             error_code = result.get("codigo", "unknown")
             msg = f"{detail} ({error_code})"
             emit_status_update(user_id, batch_id, filename, "error", message=msg)
             # Update tracker: error
             state.record_error(tracking_token, filename, error_code, detail)
             return {"status": "error", "reason": msg}

    except Exception as e:
        error_type = type(e).__name__
        # Truncate very long error messages but keep them readable
        error_detail = str(e)
        if len(error_detail) > 200:
            error_detail = error_detail[:197] + "..."
        user_message = f"{error_type}: {error_detail}"
        emit_status_update(user_id, batch_id, filename, "error", message=user_message)
        state.record_error(tracking_token, filename, "unknown", user_message)
        return {"status": "error", "reason": user_message}