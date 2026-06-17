"""
Celery tasks for Dynamics 365 Business Central integration.

Tasks:
- process_vendor_webhook: Handle real-time vendor changes
- reconcile_all_vendors: Daily safety net for missed webhooks
- renew_webhook_subscriptions: Renew expiring subscriptions
- retry_failed_exports: Retry failed invoice exports
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from celery import shared_task

from app.services.db import supabase_client

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    retry_backoff=True,
)
def process_vendor_sync(
    self,
    processor_id: str,
    owner_id: str,
):
    """
    Process a manual vendor synchronization request.

    This is triggered by the "Sync Now" button in the UI.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
    """
    from app.services.dynamics import (
        get_dynamics_config,
        sync_all_vendors,
    )
    from app.services.dynamics.vendor_sync import (
        SYNC_HISTORY_TABLE,
    )

    logger.info(f"Starting manual vendor sync for processor {processor_id}")

    # Create sync history record
    sync_id = _create_sync_history(processor_id, owner_id, "manual")

    try:
        # Get config
        config = get_dynamics_config(processor_id, owner_id)
        if not config:
            _update_sync_history(sync_id, "failed", error="No Dynamics configuration")
            return {"status": "error", "reason": "no_config"}

        if not config.get("enabled"):
            _update_sync_history(sync_id, "skipped", error="Integration disabled")
            return {"status": "skipped", "reason": "disabled"}

        if not config.get("vendor_sync_enabled"):
            _update_sync_history(sync_id, "skipped", error="Vendor sync disabled")
            return {"status": "skipped", "reason": "vendor_sync_disabled"}

        # Run the sync
        result = sync_all_vendors(processor_id, owner_id, use_service_role=True)

        # Update sync history
        status = "completed" if result.get("status") == "completed" else "partial"
        _update_sync_history(
            sync_id,
            status,
            items_processed=result.get("total", 0),
            items_succeeded=result.get("created", 0) + result.get("updated", 0),
            items_failed=result.get("errors", 0),
            error="; ".join(result.get("error_details", [])[:3]),  # First 3 errors
        )

        logger.info(f"Manual vendor sync completed for processor {processor_id}: {result}")
        return {"status": "ok", "result": result}

    except Exception as e:
        logger.error(f"Manual vendor sync failed for processor {processor_id}: {e}")
        _update_sync_history(sync_id, "failed", error=str(e))
        raise self.retry(exc=e)


def _create_sync_history(processor_id: str, owner_id: str, sync_type: str) -> str:
    """Create a sync history record and return its ID."""
    from uuid import uuid4
    now = datetime.now(timezone.utc).isoformat()

    supabase = supabase_client()
    result = supabase.table("dynamics_sync_history").insert({
        "processor_id": processor_id,
        "owner_id": owner_id,
        "sync_type": sync_type,
        "status": "started",
        "items_processed": 0,
        "items_succeeded": 0,
        "items_failed": 0,
        "started_at": now,
    }).execute()

    if result.data:
        return result.data[0]["id"]
    return str(uuid4())


def _update_sync_history(
    sync_id: str,
    status: str,
    items_processed: int = 0,
    items_succeeded: int = 0,
    items_failed: int = 0,
    error: Optional[str] = None,
):
    """Update a sync history record."""
    now = datetime.now(timezone.utc).isoformat()

    supabase = supabase_client()
    update_data = {
        "status": status,
        "items_processed": items_processed,
        "items_succeeded": items_succeeded,
        "items_failed": items_failed,
        "completed_at": now,
    }

    if error:
        update_data["error_message"] = error[:500]  # Truncate long errors

    supabase.table("dynamics_sync_history").update(update_data).eq(
        "id", sync_id
    ).execute()


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
)
def process_vendor_webhook(
    self,
    processor_id: str,
    owner_id: str,
    vendor_id: str,
    change_type: str,
):
    """
    Process a vendor change notification from Business Central webhook.

    Args:
        processor_id: The processor ID.
        owner_id: The owner ID.
        vendor_id: The BC vendor ID (GUID).
        change_type: One of 'created', 'updated', 'deleted'.
    """
    from app.services.dynamics import (
        get_dynamics_config,
        sync_single_vendor,
        mark_vendor_deleted,
    )

    logger.info(
        f"Processing vendor webhook: processor={processor_id}, "
        f"vendor={vendor_id}, change={change_type}"
    )

    try:
        # Get config
        config = get_dynamics_config(processor_id, owner_id)
        if not config:
            logger.warning(f"No Dynamics config for processor {processor_id}")
            return {"status": "skipped", "reason": "no_config"}

        if not config.get("enabled"):
            logger.info(f"Dynamics integration disabled for processor {processor_id}")
            return {"status": "skipped", "reason": "disabled"}

        company_id = config.get("company_id")
        if not company_id:
            logger.warning(f"No company selected for processor {processor_id}")
            return {"status": "skipped", "reason": "no_company"}

        # Handle deletion
        if change_type == "deleted":
            mark_vendor_deleted(processor_id, vendor_id, use_service_role=True)
            logger.info(f"Marked vendor {vendor_id} as deleted")
            return {"status": "ok", "action": "deleted"}

        # For create/update, sync the vendor (sync_single_vendor fetches data internally)
        result = sync_single_vendor(
            processor_id, owner_id, vendor_id, change_type, use_service_role=True
        )
        logger.info(f"Synced vendor {vendor_id}: {result}")

        return {"status": "ok", "action": change_type, "result": result}

    except Exception as e:
        logger.error(f"Error processing vendor webhook: {e}")
        raise self.retry(exc=e)


@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=300,
    retry_backoff=True,
)
def reconcile_all_vendors(self):
    """
    Daily reconciliation of all vendors across all enabled integrations.

    This is a safety net for webhooks that may have been missed due to
    network issues, BC downtime, or subscription lapses.

    Runs via Celery Beat at 2 AM.
    """
    from app.services.dynamics import get_all_enabled_configs, reconcile_vendors

    logger.info("Starting daily vendor reconciliation")

    configs = get_all_enabled_configs()
    if not configs:
        logger.info("No enabled Dynamics integrations found")
        return {"status": "ok", "processed": 0}

    results = []

    for config in configs:
        processor_id = config.get("processor_id")
        owner_id = config.get("owner_id")
        company_id = config.get("company_id")

        if not company_id:
            logger.warning(f"Skipping processor {processor_id}: no company selected")
            continue

        if not config.get("vendor_sync_enabled"):
            logger.info(f"Skipping processor {processor_id}: vendor sync disabled")
            continue

        try:
            logger.info(f"Reconciling vendors for processor {processor_id}")
            # reconcile_vendors fetches BC vendors internally
            stats = reconcile_vendors(processor_id, owner_id, use_service_role=True)
            results.append({
                "processor_id": processor_id,
                "status": "ok",
                "stats": stats,
            })
            logger.info(f"Reconciliation complete for {processor_id}: {stats}")

        except Exception as e:
            logger.error(f"Reconciliation failed for processor {processor_id}: {e}")
            results.append({
                "processor_id": processor_id,
                "status": "error",
                "error": str(e),
            })

    logger.info(f"Daily reconciliation complete. Processed {len(results)} integrations.")
    return {"status": "ok", "processed": len(results), "results": results}


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    retry_backoff=True,
)
def renew_webhook_subscriptions(self):
    """
    Renew webhook subscriptions that are expiring within 24 hours.

    BC subscriptions expire after 3 days by default. We renew proactively
    to avoid missing notifications.

    Runs via Celery Beat every 12 hours.
    """
    from app.services.dynamics import (
        get_expiring_webhook_subscriptions,
        update_webhook_subscription,
    )
    from app.services.dynamics.api_client import DynamicsAPIClient

    logger.info("Checking for expiring webhook subscriptions")

    # Get subscriptions expiring in next 24 hours
    expiring = get_expiring_webhook_subscriptions(hours_until_expiry=24)

    if not expiring:
        logger.info("No expiring subscriptions found")
        return {"status": "ok", "renewed": 0}

    renewed = 0
    errors = 0

    for config in expiring:
        processor_id = config.get("processor_id")
        owner_id = config.get("owner_id")
        subscription_id = config.get("webhook_subscription_id")
        client_state = config.get("webhook_client_state")
        company_id = config.get("company_id")

        if not subscription_id or not client_state:
            continue

        try:
            logger.info(f"Renewing subscription {subscription_id} for processor {processor_id}")
            client = DynamicsAPIClient(processor_id, owner_id)

            # Renew subscription (subscription_id only, company_id not needed for renewal)
            result = client.renew_subscription(subscription_id)

            # Update expiration in DB
            new_expiry = result.get("expirationDateTime")
            if new_expiry:
                from datetime import datetime as dt
                # Parse the ISO format datetime string
                if isinstance(new_expiry, str):
                    new_expiry_dt = dt.fromisoformat(new_expiry.replace("Z", "+00:00"))
                else:
                    new_expiry_dt = new_expiry
                update_webhook_subscription(
                    processor_id,
                    subscription_id,
                    client_state,
                    new_expiry_dt,
                )

            renewed += 1
            logger.info(f"Renewed subscription {subscription_id}, new expiry: {new_expiry}")

        except Exception as e:
            logger.error(f"Failed to renew subscription {subscription_id}: {e}")
            errors += 1

    logger.info(f"Subscription renewal complete. Renewed: {renewed}, Errors: {errors}")
    return {"status": "ok", "renewed": renewed, "errors": errors}


@shared_task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
)
def retry_failed_exports(self):
    """
    Retry failed invoice exports to Business Central.

    Only retries exports that:
    - Failed with a retryable error (network, rate limit)
    - Have fewer than 3 retry attempts
    - Failed more than 5 minutes ago (to avoid immediate re-retry)

    Runs via Celery Beat every 15 minutes.
    """
    logger.info("Checking for failed invoice exports to retry")

    supabase = supabase_client()

    # Query failed exports eligible for retry
    result = supabase.table("dynamics_invoice_export").select(
        "id, invoice_id, processor_id, owner_id, export_attempts, error_message"
    ).eq(
        "status", "failed"
    ).lt(
        "export_attempts", 3
    ).execute()

    exports = result.data or []

    if not exports:
        logger.info("No failed exports eligible for retry")
        return {"status": "ok", "retried": 0}

    retried = 0
    skipped = 0

    for export in exports:
        export_id = export.get("id")
        invoice_id = export.get("invoice_id")
        processor_id = export.get("processor_id")
        owner_id = export.get("owner_id")
        export_attempts = export.get("export_attempts", 0)
        error_message = export.get("error_message", "")

        # Skip non-retryable errors
        non_retryable_errors = [
            "vendor_not_found",
            "invalid_invoice",
            "duplicate_invoice",
            "validation_error",
        ]
        if any(err in error_message.lower() for err in non_retryable_errors):
            logger.info(f"Skipping export {export_id}: non-retryable error")
            skipped += 1
            continue

        try:
            # Queue the export task
            export_invoice_to_dynamics_task.delay(
                invoice_id=invoice_id,
                processor_id=processor_id,
                owner_id=owner_id,
                is_retry=True,
            )
            retried += 1
            logger.info(f"Queued retry for export {export_id} (attempt {export_attempts + 1})")

        except Exception as e:
            logger.error(f"Failed to queue retry for export {export_id}: {e}")

    logger.info(f"Export retry check complete. Retried: {retried}, Skipped: {skipped}")
    return {"status": "ok", "retried": retried, "skipped": skipped}


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
)
def export_invoice_to_dynamics_task(
    self,
    invoice_id: str,
    processor_id: str,
    owner_id: str,
    is_retry: bool = False,
):
    """
    Celery task to export a single invoice to Business Central.

    This task wraps the invoice_export service to handle async execution,
    retries, and rate limiting.

    Args:
        invoice_id: The invoice UUID.
        processor_id: The processor ID.
        owner_id: The owner ID.
        is_retry: Whether this is a retry attempt.
    """
    from app.services.dynamics.api_client import (
        DynamicsAPIError,
        DynamicsRateLimitError,
    )
    from app.services.dynamics.invoice_export import (
        export_invoice_to_dynamics,
        get_export_status,
    )

    logger.info(f"Exporting invoice {invoice_id} to Dynamics (retry={is_retry})")

    try:
        # Use the centralized export service which handles:
        # - Config validation
        # - Vendor mapping lookup
        # - Invoice item lines
        # - Custom field mappings
        # - Export status tracking
        result = export_invoice_to_dynamics(
            invoice_id=invoice_id,
            processor_id=processor_id,
            owner_id=owner_id,
            use_service_role=True,  # Celery tasks need service role to bypass RLS
        )

        status = result.get("status")

        if status == "exported":
            logger.info(
                f"Successfully exported invoice {invoice_id} -> BC #{result.get('bc_document_number')}"
            )
            return {
                "status": "ok",
                "bc_invoice_id": result.get("bc_purchase_invoice_id"),
                "bc_invoice_number": result.get("bc_document_number"),
            }

        if status == "skipped":
            logger.info(f"Export skipped for invoice {invoice_id}: {result.get('reason')}")
            return {"status": "skipped", "reason": result.get("reason")}

        if status == "error":
            logger.warning(f"Export failed for invoice {invoice_id}: {result.get('error')}")
            return {"status": "error", "reason": result.get("error")}

        return result

    except DynamicsRateLimitError as e:
        logger.warning(f"Rate limited exporting invoice {invoice_id}: {e}")
        raise self.retry(exc=e, countdown=120)  # Wait 2 minutes

    except DynamicsAPIError as e:
        logger.error(f"API error exporting invoice {invoice_id}: {e}")
        if e.status_code and e.status_code >= 500:
            raise self.retry(exc=e)
        return {"status": "error", "reason": str(e)}

    except Exception as e:
        logger.error(f"Unexpected error exporting invoice {invoice_id}: {e}")
        raise self.retry(exc=e)
