import email
from email import policy
import base64
from typing import Optional, List, Dict, Any

from celery import shared_task
from app.services import email_import, invoices
from app.services.processing_state import tracker

@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,        # 1 minute initial delay
    retry_backoff=True,             # Enable exponential backoff: 1min, 2min, 4min
    retry_backoff_max=600,          # Maximum 10 minutes between retries
    retry_jitter=True               # Add randomness to prevent thundering herd
)
def process_email_file(
    self,
    processor_id: str,
    owner_id: str,
    history_id: str,
    filename: str,
    file_content: Optional[str] = None,
    storage_path: Optional[str] = None,
    bucket_name: Optional[str] = None
):
    """
    Async task to process a single file attachment from an email.
    Supports direct (base64) content or Supabase Storage path.
    """
    
    # 1. Update status to processing
    email_import.update_email_history_status(history_id, "processing")
    
    # Initialize tracker for processing status logging
    try:
        proc_tracker = tracker(owner_id=owner_id, processor_id=processor_id)
    except Exception:
        proc_tracker = None

    try:
        raw_bytes = None
        
        # 2a. Download from Storage if path provided
        if storage_path and bucket_name:
            from app.services.db import supabase_client
            supabase = supabase_client()
            try:
                # download return file contents as bytes
                res = supabase.storage.from_(bucket_name).download(storage_path)
                raw_bytes = res

            except Exception as e:
                # Failed to download
                raise RuntimeError(f"Failed to download file from storage: {e}")
        
        # 2b. Use direct content (legacy or fallback)
        elif file_content:
            if isinstance(file_content, str):
                try:
                    raw_bytes = base64.b64decode(file_content)
                except Exception:
                    raw_bytes = file_content.encode('utf-8') 
            else:
                raw_bytes = file_content
                
        if not raw_bytes:
             raise ValueError("No file content provided")

        if filename.lower().endswith('.eml'):
            # Parse EML to find attachments
            results = _process_eml_content(raw_bytes, processor_id, owner_id)

            # Update history with aggregate results
            # Business errors (duplicada, usage_limit) count as "processed"
            business_error_codes = {"duplicada", "usage_limit", "processing_error"}

            success_count = sum(1 for r in results if r.get('estado') == 'ok')
            business_error_count = sum(1 for r in results
                                      if r.get('estado') != 'ok'
                                      and r.get('codigo') in business_error_codes)

            # Total processed = successes + business errors
            total_processed = success_count + business_error_count

            created_count = sum(1 for r in results if r.get('invoice_id'))
            all_invoice_ids = [str(r['invoice_id']) for r in results if r.get('invoice_id')]

            # Collect errors (both technical and business)
            errors = [r['detalle'] for r in results if r.get('estado') != 'ok']

            # Only mark as "failed" if NO files were processed at all
            # (all errors were technical errors)
            if total_processed > 0:
                status_final = "completed"
            else:
                status_final = "failed"

            email_import.update_email_history_status(
                history_id,
                status_final,
                error="; ".join(str(e) for e in errors) if errors else None,
                results={
                    "valid_attachments": total_processed,
                    "invoices_created": created_count,
                    "invoice_ids": all_invoice_ids,
                    "total_files": len(results),
                    "success_count": success_count,
                    "business_error_count": business_error_count
                }
            )

            # Cleanup: Delete .eml file from storage after processing
            if storage_path and bucket_name:
                try:
                    from app.services.db import supabase_client
                    supabase = supabase_client()
                    supabase.storage.from_(bucket_name).remove([storage_path])
                except Exception:
                    # Don't fail task if cleanup fails
                    pass

            return

        # 3. Process Invoice (Standard single file)
        # We reuse the robust process_invoice logic
        
        # Start tracking
        tracking_token = None
        if proc_tracker:
            try:
                tracking_token = proc_tracker.start(filename)
            except Exception:
                pass

        try:
            result = invoices.process_invoice(
                file_source=raw_bytes,
                original_name=filename,
                owner_id=owner_id,
                processor_id=processor_id
            )
            
            status = result.get("estado") # 'ok' or 'error'
            
            # 4. Result Handling
            if status == "ok":
                invoice_ids = []
                inv_id = result.get("invoice_id")
                if inv_id:
                    # Convert to string to ensure compatibility with text[] column
                    invoice_ids.append(str(inv_id))

                email_import.update_email_history_status(
                    history_id,
                    "completed",
                    results={
                        "valid_attachments": 1,
                        "invoices_created": 1,
                        "invoice_ids": invoice_ids
                    }
                )

                # Successful tracking completion
                if proc_tracker and tracking_token:
                    proc_tracker.finish_success(tracking_token)

                # Cleanup: Delete file from storage after successful processing
                if storage_path and bucket_name:
                    try:
                        from app.services.db import supabase_client
                        supabase = supabase_client()
                        supabase.storage.from_(bucket_name).remove([storage_path])
                    except Exception:
                        # Don't fail task if cleanup fails
                        pass

            else:
                # Error
                detail = result.get("detalle")
                code = result.get("codigo") or "unknown"

                # Distinguish between business errors (processed but failed validation)
                # and technical errors (couldn't process at all)
                business_error_codes = {"duplicada", "usage_limit", "processing_error"}

                if code in business_error_codes:
                    # Business error: file was processed, mark as completed
                    # The error is tracked in invoice_processing_status
                    email_import.update_email_history_status(
                        history_id,
                        "completed",
                        results={
                            "valid_attachments": 1,
                            "invoices_created": 0,
                            "invoice_ids": [],
                            "error_code": code,
                            "error_detail": detail
                        }
                    )

                    # Cleanup: Delete file even for business errors (file was processed)
                    if storage_path and bucket_name:
                        try:
                            from app.services.db import supabase_client
                            supabase = supabase_client()
                            supabase.storage.from_(bucket_name).remove([storage_path])
                        except Exception:
                            # Don't fail task if cleanup fails
                            pass
                else:
                    # Technical error: file couldn't be processed properly
                    email_import.update_email_history_status(
                        history_id,
                        "failed",
                        error=detail
                    )

                # Record error in tracking (for both types)
                if proc_tracker:
                    proc_tracker.record_error(tracking_token, filename, code, detail)

        except Exception as e:
            # Exception during processing
            if proc_tracker:
                proc_tracker.record_error(tracking_token, filename, "unknown", str(e))
            raise e

    except Exception as e:
        email_import.update_email_history_status(history_id, "failed", error=str(e))
        raise e

def _process_eml_content(eml_bytes: bytes, processor_id: str, owner_id: str) -> List[Dict[str, Any]]:
    """Parse EML and process all valid attachments."""
    msg = email.message_from_bytes(eml_bytes, policy=policy.default)
    results = []
    
    try:
        proc_tracker = tracker(owner_id=owner_id, processor_id=processor_id)
    except Exception:
        proc_tracker = None
    
    for part in msg.walk():
        if part.get_content_maintype() == 'multipart':
            continue
        if part.get_content_disposition() is None:
            continue
            
        filename = part.get_filename()
        if not filename:
            continue
            
        # Basic filter
        ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
        if ext not in ['pdf', 'jpg', 'jpeg', 'png', 'tiff', 'tif', 'xml']:
            continue
            
        payload = part.get_payload(decode=True)
        if not payload:
            continue

        # Process attachment
        # Note: We process synchronously here inside the task. 
        # If many attachments, might timeout. 
        # Ideally spawn sub-tasks, but simple loop is okay for typical email.
        
        tracking_token = None
        if proc_tracker:
            try:
                tracking_token = proc_tracker.start(filename)
            except Exception:
                pass
        
        try:
            res = invoices.process_invoice(
                file_source=payload,
                original_name=filename,
                owner_id=owner_id,
                processor_id=processor_id
            )
            
            if res.get("estado") == "ok":
                if proc_tracker and tracking_token:
                    proc_tracker.finish_success(tracking_token)
            else:
                if proc_tracker:
                    detail = res.get("detalle")
                    code = res.get("codigo") or "unknown"
                    proc_tracker.record_error(tracking_token, filename, code, detail)

            results.append(res)
            
        except Exception as e:
            # Handle unexpected exceptions per attachment
            if proc_tracker:
                proc_tracker.record_error(tracking_token, filename, "unknown", str(e))
            
            # We append a failed result structure so the loop continues but we know it failed
            results.append({
                "estado": "error",
                "detalle": str(e),
                "status": "error"
            })
        
    return results
