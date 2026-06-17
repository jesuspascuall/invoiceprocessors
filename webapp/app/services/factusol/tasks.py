"""
Celery tasks for Factusol Cloud integration.

Tasks:
- sync_proveedores_manual: User-triggered proveedor sync
- reconcile_all_proveedores: Daily cron job for reconciliation
- export_factura_task: Export verified invoice to Factusol
- retry_failed_factura_exports: Retry failed exports every 15 min
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    retry_backoff=True,
    retry_backoff_max=300,
)
def sync_proveedores_manual(self, processor_id: str, owner_id: str) -> Dict[str, Any]:
    """
    Manual proveedor sync triggered by user.

    Args:
        processor_id: Processor UUID.
        owner_id: Owner UUID.

    Returns:
        Sync result dict.
    """
    from .proveedor_sync import (
        create_sync_history,
        sync_all_proveedores,
        update_sync_history,
    )

    logger.info(f"Starting manual proveedor sync for processor {processor_id}")

    # Create sync history record
    sync_id = create_sync_history(
        processor_id, owner_id, "manual", use_service_role=True
    )

    try:
        result = sync_all_proveedores(
            processor_id, owner_id, use_service_role=True
        )

        # Update sync history
        status = "completed" if result.get("failed", 0) == 0 else "partial"
        if sync_id:
            update_sync_history(
                sync_id,
                status,
                items_processed=result.get("total", 0),
                items_succeeded=result.get("synced", 0),
                items_failed=result.get("failed", 0),
                error_message=result.get("errors", [None])[0] if result.get("errors") else None,
                use_service_role=True,
            )

        logger.info(
            f"Manual sync complete: {result.get('synced', 0)}/{result.get('total', 0)} synced"
        )
        return {"status": "ok", "result": result}

    except Exception as e:
        logger.error(f"Manual sync failed: {e}")

        if sync_id:
            update_sync_history(
                sync_id,
                "failed",
                error_message=str(e),
                use_service_role=True,
            )

        # Retry on transient errors
        raise self.retry(exc=e)


@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=300,
    retry_backoff=True,
    retry_backoff_max=600,
)
def reconcile_all_proveedores(self) -> Dict[str, Any]:
    """
    Daily reconciliation of all proveedores.

    Runs at 2:30 AM to avoid conflict with Dynamics (2:00 AM).
    """
    from .config import get_all_enabled_configs
    from .proveedor_sync import (
        create_sync_history,
        reconcile_proveedores,
        update_sync_history,
    )

    logger.info("Starting daily proveedor reconciliation")

    results = []

    # Get all processors with proveedor sync enabled
    configs = get_all_enabled_configs(proveedor_sync=True)

    if not configs:
        logger.info("No processors with proveedor sync enabled")
        return {"status": "ok", "processors": 0, "results": []}

    for config in configs:
        processor_id = config.get("processor_id")
        owner_id = config.get("owner_id")

        if not processor_id or not owner_id:
            continue

        logger.info(f"Reconciling proveedores for processor {processor_id}")

        # Create sync history
        sync_id = create_sync_history(
            processor_id, owner_id, "reconciliation", use_service_role=True
        )

        try:
            result = reconcile_proveedores(
                processor_id, owner_id, use_service_role=True
            )

            # Update sync history
            status = "completed" if not result.get("error") else "partial"
            if sync_id:
                update_sync_history(
                    sync_id,
                    status,
                    items_processed=result.get("total_in_factusol", 0),
                    items_succeeded=result.get("synced", 0),
                    items_failed=0,
                    error_message=result.get("error"),
                    use_service_role=True,
                )

            results.append({
                "processor_id": processor_id,
                "status": status,
                "result": result,
            })

        except Exception as e:
            logger.error(f"Reconciliation failed for processor {processor_id}: {e}")

            if sync_id:
                update_sync_history(
                    sync_id,
                    "failed",
                    error_message=str(e),
                    use_service_role=True,
                )

            results.append({
                "processor_id": processor_id,
                "status": "failed",
                "error": str(e),
            })

    logger.info(f"Reconciliation complete for {len(configs)} processors")

    return {
        "status": "ok",
        "processors": len(configs),
        "results": results,
    }


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
)
def export_factura_task(
    self,
    invoice_id: int,
    processor_id: str,
    owner_id: str,
    is_retry: bool = False,
) -> Dict[str, Any]:
    """
    Export a verified invoice to Factusol.

    Args:
        invoice_id: Invoice ID.
        processor_id: Processor UUID.
        owner_id: Owner UUID.
        is_retry: Whether this is a retry attempt.

    Returns:
        Export result dict.
    """
    from .factura_export import export_invoice, is_retryable_error

    logger.info(f"Exporting invoice {invoice_id} to Factusol (retry={is_retry})")

    try:
        result = export_invoice(
            invoice_id,
            processor_id,
            owner_id,
            use_service_role=True,
            is_retry=is_retry,
        )

        if result.success:
            logger.info(
                f"Invoice {invoice_id} exported successfully as {result.numero_documento}"
            )
            return {"status": "ok", "result": result.to_dict()}

        # Check if error is retryable
        if is_retryable_error(result.error_code):
            logger.warning(f"Export failed with retryable error: {result.error_message}")
            raise self.retry(exc=Exception(result.error_message))

        logger.error(f"Export failed with non-retryable error: {result.error_message}")
        return {"status": "error", "result": result.to_dict()}

    except Exception as e:
        logger.error(f"Export task failed: {e}")
        raise self.retry(exc=e)


@shared_task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
)
def retry_failed_factura_exports(self) -> Dict[str, Any]:
    """
    Retry failed factura exports.

    Runs every 15 minutes to pick up failed exports and retry them.
    """
    from .factura_export import get_failed_exports, is_retryable_error

    logger.info("Checking for failed factura exports to retry")

    # Get failed exports across all processors
    failed_exports = get_failed_exports(
        max_attempts=3,
        limit=10,
        use_service_role=True,
    )

    if not failed_exports:
        logger.info("No failed exports to retry")
        return {"status": "ok", "retried": 0}

    retried = 0
    skipped = 0

    for export in failed_exports:
        error_code = export.get("error_code")

        # Skip non-retryable errors
        if not is_retryable_error(error_code):
            logger.debug(f"Skipping non-retryable export: {export.get('id')}")
            skipped += 1
            continue

        # Queue retry task
        try:
            export_factura_task.delay(
                invoice_id=export["invoice_id"],
                processor_id=export["processor_id"],
                owner_id=export["owner_id"],
                is_retry=True,
            )
            retried += 1
            logger.info(f"Queued retry for invoice {export['invoice_id']}")
        except Exception as e:
            logger.error(f"Failed to queue retry: {e}")

    logger.info(f"Retry task complete: {retried} queued, {skipped} skipped")

    return {
        "status": "ok",
        "retried": retried,
        "skipped": skipped,
    }
