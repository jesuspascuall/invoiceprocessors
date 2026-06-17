import hmac
import hashlib
import os
import base64
import time
import uuid
from functools import wraps
from typing import Optional

from flask import Blueprint, render_template, request, jsonify, current_app, abort, url_for, g
from werkzeug.utils import secure_filename

from app.services import email_import, email_processor
from app.services.mailboxes import get_mailbox
from app import limiter
from app.auth_utils import current_supabase_user
from app.utils.csrf import validate_csrf_token
from app.utils.log_sanitizer import sanitize_email, sanitize_path, safe_log_sender
from app.services.db import supabase_client


# This blueprint serves two kinds of routes, both registered with no url_prefix
# so they can declare their full paths explicitly:
#   1. UI routes under /mailbox/<id>/integrations/...  (session + CSRF protected)
#   2. Webhooks under /api/webhooks/...                (HMAC / clientState protected)
integrations_bp = Blueprint("integrations", __name__)


@integrations_bp.before_request
def enforce_auth_and_csrf():
    """Authenticate UI routes and validate CSRF, except webhooks.

    Webhook endpoints under /api/webhooks/ authenticate via HMAC signature
    (email) or clientState (Dynamics), not user sessions, so they are exempt.
    All other routes require an authenticated Supabase user; without this the
    UI routes would run with owner_id=None and, because the backend uses the
    service-role key (RLS bypassed), expose/modify any tenant's config.
    """
    # Skip auth + CSRF for webhook endpoints (verified by HMAC/clientState)
    if request.path.startswith('/api/webhooks/'):
        return None

    # Require an authenticated user for every UI route (aborts 401 otherwise)
    current_supabase_user(force=True)

    if request.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
        token = request.headers.get('X-CSRF-Token')
        if not validate_csrf_token(token):
            return jsonify({"error": "Invalid CSRF token"}), 403
    return None


def _get_shared_secret() -> str:
    """
    Get the shared secret for HMAC verification.
    Validates that it's properly configured in production.
    """
    secret = os.getenv("EMAIL_WEBHOOK_SECRET")

    # In production, fail explicitly if not configured
    if not secret:
        if os.getenv("FLASK_ENV") == "production":
            raise RuntimeError("EMAIL_WEBHOOK_SECRET must be set in production")
        # Only use default in development
        current_app.logger.warning("EMAIL_WEBHOOK_SECRET not set, using development default")
        return "dev-secret-only-for-local-testing"

    # Reject insecure defaults
    if secret == "change-me-in-prod":
        raise RuntimeError("EMAIL_WEBHOOK_SECRET must be changed from default value")

    # Enforce minimum length for security
    if len(secret) < 32:
        raise RuntimeError("EMAIL_WEBHOOK_SECRET must be at least 32 characters long")

    return secret

# Anti-replay cache for email webhook signatures (defense in depth on top of
# the 5-minute timestamp window). Per-process only; for multi-worker guarantees
# this should be backed by Redis.
_processed_email_signatures: dict = {}
_EMAIL_SIG_CACHE_MAX_AGE = 5 * 60  # seconds (matches the timestamp window)
_EMAIL_SIG_CACHE_MAX_SIZE = 2000


def _is_replayed_email_signature(signature: str) -> bool:
    """Return True if this exact signature was already processed recently.

    Each signature is unique per (timestamp, processor_id, sender, body_hash),
    so a repeat means the same request is being replayed.
    """
    now = time.time()

    # Opportunistic cleanup of expired entries.
    if len(_processed_email_signatures) > _EMAIL_SIG_CACHE_MAX_SIZE:
        expired = [
            k for k, v in _processed_email_signatures.items()
            if now - v > _EMAIL_SIG_CACHE_MAX_AGE
        ]
        for k in expired:
            _processed_email_signatures.pop(k, None)

    last_seen = _processed_email_signatures.get(signature)
    if last_seen is not None and (now - last_seen) < _EMAIL_SIG_CACHE_MAX_AGE:
        return True

    _processed_email_signatures[signature] = now
    return False


def _compute_attachments_hash() -> str:
    """SHA-256 over the concatenation of attachment bytes, in multipart order.

    Must mirror the Worker's calculateBodyHash. Each file stream is rewound
    after reading so the route handler can read it again.
    """
    h = hashlib.sha256()
    for _key, file_storage in request.files.items():
        data = file_storage.read()
        h.update(data)
        try:
            file_storage.seek(0)
        except Exception:
            pass
    return h.hexdigest()


def verify_signature(f):
    """
    Decorator to verify HMAC-SHA256 signature from Cloudflare Worker.

    Validates, in order:
    - presence of signature and timestamp headers
    - timestamp freshness (5-minute window, rejects replays and future stamps)
    - body hash: attachments must match the X-Email-Body-Hash header
    - HMAC over timestamp:processor_id:from:body_hash
    - single-use: the exact signature must not have been seen before
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # 1. Check for signature header
        signature = request.headers.get("X-Email-Signature")
        if not signature:
            current_app.logger.warning("Email webhook called without signature")
            return jsonify({"error": "Missing signature"}), 401

        # 2. Check for timestamp header
        timestamp_str = request.headers.get("X-Email-Timestamp")
        if not timestamp_str:
            current_app.logger.warning("Email webhook called without timestamp")
            return jsonify({"error": "Missing timestamp"}), 401

        # 3. Validate timestamp format and age (prevent replay attacks)
        try:
            timestamp = int(timestamp_str)
            current_time = int(time.time() * 1000)  # milliseconds
            time_diff = abs(current_time - timestamp)

            # Reject if request is older than 5 minutes or from the future
            MAX_AGE_MS = 5 * 60 * 1000  # 5 minutes in milliseconds
            if time_diff > MAX_AGE_MS:
                current_app.logger.warning(
                    f"Timestamp too old or from future: {time_diff}ms (max: {MAX_AGE_MS}ms)"
                )
                return jsonify({"error": "Request expired or invalid timestamp"}), 401
        except (ValueError, TypeError):
            current_app.logger.warning(f"Invalid timestamp format: {timestamp_str}")
            return jsonify({"error": "Invalid timestamp"}), 400

        # 4. Get and validate secret
        try:
            secret = _get_shared_secret()
        except RuntimeError as e:
            current_app.logger.error(f"Secret configuration error: {e}")
            return jsonify({"error": "Server configuration error"}), 500

        # 5. Verify body hash so attachments are bound to the signature
        #    (prevents swapping file contents on a replayed request).
        processor_id = request.form.get("processor_id", "")
        sender = request.form.get("from", "")

        body_hash_header = request.headers.get("X-Email-Body-Hash", "")
        if not body_hash_header:
            current_app.logger.warning("Email webhook called without body hash")
            return jsonify({"error": "Missing body hash"}), 401

        computed_body_hash = _compute_attachments_hash()
        if not hmac.compare_digest(body_hash_header, computed_body_hash):
            current_app.logger.warning(
                f"Body hash mismatch: {safe_log_sender(sender, processor_id)}"
            )
            return jsonify({"error": "Invalid body hash"}), 403

        # 6. Verify HMAC-SHA256
        # Payload construction must match Worker: timestamp:processor_id:from:body_hash
        message = f"{timestamp_str}:{processor_id}:{sender}:{body_hash_header}"

        # Compute expected signature
        mac = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256)
        expected_signature = mac.hexdigest()

        # Use compare_digest for timing attack resistance
        if not hmac.compare_digest(signature, expected_signature):
            current_app.logger.warning(
                f"Invalid signature: {safe_log_sender(sender, processor_id)}"
            )
            return jsonify({"error": "Invalid signature"}), 403

        # 7. Single-use: reject replays of an already-seen signature within the window.
        if _is_replayed_email_signature(signature):
            current_app.logger.warning(
                f"Replayed email webhook ignored: {safe_log_sender(sender, processor_id)}"
            )
            return jsonify({"error": "Duplicate request"}), 409

        return f(*args, **kwargs)
    return decorated_function


# --- UI Routes ---

@integrations_bp.route("/mailbox/<mailbox_id>/integrations", methods=["GET"])
def index(mailbox_id: str):
    # Ownership is enforced by get_mailbox -> _current_owner, which derives the
    # owner_id from the authenticated session (flask.g), never from the URL.
    mailbox = get_mailbox(mailbox_id)

    if not mailbox or not mailbox.get("id"):
        abort(404)

    # Get email config
    config = email_import.get_email_config(mailbox_id, owner_id=mailbox.get("owner_id"))

    # Get Dynamics status
    from app.services import dynamics
    try:
        dynamics_status = dynamics.get_connection_status(
            processor_id=mailbox_id,
            owner_id=mailbox.get("owner_id")
        )
    except Exception:
        dynamics_status = {"connected": False}

    # Get Factusol status
    from app.services import factusol
    try:
        factusol_status = factusol.get_connection_status(
            processor_id=mailbox_id,
            owner_id=mailbox.get("owner_id")
        )
    except Exception:
        factusol_status = {"connected": False}

    return render_template(
        "integrations/index.html",
        mailbox=mailbox,
        email_config=config,
        dynamics_status=dynamics_status,
        factusol_status=factusol_status,
        current_processor=mailbox # For layout
    )

@integrations_bp.route("/mailbox/<mailbox_id>/integrations/email", methods=["GET"])
def email_detail(mailbox_id: str):
    mailbox = get_mailbox(mailbox_id)
    if not mailbox or not mailbox.get("id"):
        abort(404)
        
    config = email_import.get_email_config(mailbox_id, owner_id=mailbox.get("owner_id"), ensure_exists=True)
    history = email_import.get_email_history(mailbox_id, owner_id=mailbox.get("owner_id"))
    
    return render_template(
        "integrations/email.html",
        mailbox=mailbox,
        email_config=config,
        history=history,
        current_processor=mailbox
    )

@integrations_bp.route("/mailbox/<mailbox_id>/integrations/email/enable", methods=["POST"])
def toggle_email(mailbox_id: str):
    # CSRF validated by before_request hook
    mailbox = get_mailbox(mailbox_id)
    if not mailbox: abort(404)
    
    data = request.get_json() or {}
    enabled = bool(data.get("enabled"))
    
    config = email_import.toggle_email_config(mailbox_id, enabled, owner_id=mailbox.get("owner_id"))
    return jsonify(config)

@integrations_bp.route("/mailbox/<mailbox_id>/integrations/email/update-address", methods=["POST"])
def update_email_address(mailbox_id: str):
    # CSRF validated by before_request hook
    mailbox = get_mailbox(mailbox_id)
    if not mailbox: abort(404)

    data = request.get_json() or {}
    local_part = data.get("local_part")
    
    try:
        config = email_import.update_email_address(
            mailbox_id, 
            local_part,
            owner_id=mailbox.get("owner_id")
        )
        return jsonify(config)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": "Failed to update email address"}), 500

# --- Webhook ---

def _get_processor_id_for_limit():
    """Key function for rate limiting by processor_id"""
    return request.form.get("processor_id", "unknown")

@integrations_bp.route("/api/webhooks/email/inbound", methods=["POST"])
@limiter.limit("100 per minute")  # Per IP
@limiter.limit("1000 per hour")   # Per IP
@limiter.limit("50 per minute", key_func=_get_processor_id_for_limit)  # Per processor
@verify_signature
def inbound_email():
    """
    Handle incoming email from Cloudflare Worker.
    Multipart form data:
    - processor_id
    - from
    - subject
    - received_at
    - attachment_X
    """
    
    processor_id = request.form.get("processor_id")
    sender = request.form.get("from")
    subject = request.form.get("subject")

    # Validate processor_id is provided
    if not processor_id:
        current_app.logger.warning("Email webhook called without processor_id")
        return jsonify({"error": "Missing processor_id"}), 400

    # Validate processor_id is a valid UUID
    try:
        uuid.UUID(processor_id)
    except ValueError:
        return jsonify({"error": "Invalid processor_id format"}), 400

    # Verify processor exists and is enabled
    config = email_import.get_config_by_processor_id_internal(processor_id)
    if not config:
        return jsonify({"error": "Processor config not found"}), 404

    if not config.get("enabled"):
        return jsonify({"error": "Integration disabled"}), 403

    # Validate owner_id exists
    owner_id = config.get("owner_id")
    if not owner_id:
        current_app.logger.error("Processor has invalid owner configuration")
        return jsonify({"error": "Invalid processor configuration"}), 500

    # Validate owner_id is a valid UUID
    try:
        uuid.UUID(owner_id)
    except ValueError:
        current_app.logger.error("Invalid owner configuration format")
        return jsonify({"error": "Invalid processor configuration"}), 500

    # Validate attachments count (prevent DoS)
    MAX_ATTACHMENTS_PER_EMAIL = 25
    file_count = len(request.files)

    if file_count > MAX_ATTACHMENTS_PER_EMAIL:
        current_app.logger.warning(
            f"Email has {file_count} attachments (max {MAX_ATTACHMENTS_PER_EMAIL}): "
            f"{safe_log_sender(sender, processor_id)}"
        )
        return jsonify({
            "error": f"Too many attachments. Maximum {MAX_ATTACHMENTS_PER_EMAIL} allowed."
        }), 400

    # Record history "pending"
    meta = {
        "from": sender,
        "subject": subject,
        "received_at": request.form.get("received_at"),
        "attachments_count": file_count
    }

    history_id = email_import.create_email_history_entry(processor_id, owner_id, meta)

    # Process files
    # Upload to Supabase Storage to handle large files (avoid Redis limit)

    supabase = supabase_client()
    bucket_name = current_app.config.get("SUPABASE_BUCKET", "invoices")

    # We iterate files
    for key, file_storage in request.files.items():
        # Sanitize the attachment name before using it in a storage key to
        # prevent path traversal (e.g. "../../other_processor/secret.pdf").
        filename = secure_filename(file_storage.filename or "") or f"attachment_{key}"

        # Validate file size before reading (max 32MB)
        if file_storage.content_length and file_storage.content_length > 32 * 1024 * 1024:
            current_app.logger.warning(f"File {sanitize_path(filename)} exceeds 32MB limit, skipping")
            continue
        
        content = file_storage.read()

        # Additional size check after reading
        if len(content) > 32 * 1024 * 1024:  # 32MB
            current_app.logger.warning(f"File {sanitize_path(filename)} exceeds 32MB after reading, skipping")
            continue

        if not content:
            continue

        # Upload to Supabase Storage
        # Path: incoming_emails/{processor_id}/{history_id}/{filename}
        file_path = f"incoming_emails/{processor_id}/{history_id}/{filename}"
        
        try:
            # Upload using upsert
            supabase.storage.from_(bucket_name).upload(
                file_path,
                content,
                file_options={"upsert": "true", "content-type": file_storage.content_type or "application/octet-stream"}
            )
            
            # Pass the STORAGE PATH to Celery
            # Use email_queue for lower priority
            email_processor.process_email_file.apply_async(
                kwargs={
                    "processor_id": processor_id,
                    "owner_id": owner_id,
                    "history_id": history_id,
                    "filename": filename,
                    "storage_path": file_path,
                    "bucket_name": bucket_name
                },
                queue='email_queue'
            )
            
        except Exception as e:
            current_app.logger.error(f"Failed to upload file {sanitize_path(filename)} to storage: {type(e).__name__}")
            continue

    return jsonify({"status": "received", "history_id": history_id})


# =============================================================================
# Dynamics 365 Business Central Webhook
# =============================================================================

# Cache for tracking recently processed notifications (replay attack prevention)
# Key: notification_id, Value: timestamp
_processed_notifications: dict = {}
_NOTIFICATION_CACHE_MAX_AGE = 300  # 5 minutes
_NOTIFICATION_CACHE_MAX_SIZE = 1000


def _validate_uuid(value: str) -> bool:
    """Validate that a string is a valid UUID format."""
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _cleanup_notification_cache():
    """Remove old entries from notification cache."""
    if len(_processed_notifications) > _NOTIFICATION_CACHE_MAX_SIZE:
        current_time = time.time()
        # Remove entries older than max age
        expired = [
            k for k, v in _processed_notifications.items()
            if current_time - v > _NOTIFICATION_CACHE_MAX_AGE
        ]
        for k in expired:
            _processed_notifications.pop(k, None)


def _is_duplicate_notification(subscription_id: str, vendor_id: str, change_type: str) -> bool:
    """
    Check if this notification was recently processed (replay attack prevention).

    Returns True if this is a duplicate.
    """
    notification_key = f"{subscription_id}:{vendor_id}:{change_type}"
    current_time = time.time()

    # Cleanup old entries periodically
    _cleanup_notification_cache()

    if notification_key in _processed_notifications:
        last_processed = _processed_notifications[notification_key]
        # Consider duplicate if processed in last 60 seconds
        if current_time - last_processed < 60:
            return True

    # Mark as processed
    _processed_notifications[notification_key] = current_time
    return False


@integrations_bp.route("/api/webhooks/dynamics/vendor", methods=["POST"])
@limiter.limit("100 per minute")
@limiter.limit("1000 per hour")
def dynamics_vendor_webhook():
    """
    Receive vendor change notifications from Business Central.

    BC sends:
    1. Validation request (with validationToken query param) - respond with token
    2. Notification request (with payload) - validate clientState and process

    Security measures:
    - clientState validation (shared secret)
    - UUID format validation for vendor_id
    - Duplicate notification detection (replay attack prevention)
    - Rate limiting

    Notification payload:
    {
        "value": [
            {
                "subscriptionId": "...",
                "clientState": "...",
                "changeType": "created|updated|deleted",
                "resource": "vendors",
                "resourceUrl": "/companies({id})/vendors({vendorId})"
            }
        ]
    }
    """
    # 1. Handle BC validation handshake
    validation_token = request.args.get("validationToken")
    if validation_token:
        current_app.logger.info("Dynamics webhook validation request received")
        return validation_token, 200, {"Content-Type": "text/plain"}

    # 2. Process notification payload
    payload = request.get_json()
    if not payload or "value" not in payload:
        current_app.logger.warning("Dynamics webhook: empty or invalid payload")
        return jsonify({"error": "Invalid payload"}), 400

    notifications = payload.get("value", [])
    processed = 0
    errors = 0
    duplicates = 0

    for notification in notifications:
        try:
            subscription_id = notification.get("subscriptionId")
            client_state = notification.get("clientState")
            change_type = notification.get("changeType")
            resource_url = notification.get("resourceUrl", "")

            if not subscription_id or not client_state:
                current_app.logger.warning("Dynamics webhook: missing subscriptionId or clientState")
                errors += 1
                continue

            # Validate subscriptionId is UUID format
            if not _validate_uuid(subscription_id):
                current_app.logger.warning("Dynamics webhook: invalid subscriptionId format")
                errors += 1
                continue

            # Validate clientState against stored secret
            from app.services.dynamics import get_config_by_subscription_id

            config = get_config_by_subscription_id(subscription_id)
            if not config:
                current_app.logger.warning(f"Dynamics webhook: unknown subscription {subscription_id[:8]}...")
                errors += 1
                continue

            expected_state = config.get("webhook_client_state", "")
            if not expected_state or not hmac.compare_digest(client_state, expected_state):
                current_app.logger.warning(f"Dynamics webhook: invalid clientState for subscription")
                errors += 1
                continue

            # Extract and validate vendor ID from resource URL
            # Format: /companies({companyId})/vendors({vendorId})
            vendor_id = _extract_vendor_id(resource_url)
            if not vendor_id:
                current_app.logger.warning(f"Dynamics webhook: could not extract vendor ID")
                errors += 1
                continue

            # Validate vendor_id is UUID format
            if not _validate_uuid(vendor_id):
                current_app.logger.warning(f"Dynamics webhook: invalid vendor_id format")
                errors += 1
                continue

            # Check for duplicate/replay attack
            if _is_duplicate_notification(subscription_id, vendor_id, change_type):
                current_app.logger.debug(f"Dynamics webhook: duplicate notification ignored")
                duplicates += 1
                continue

            processor_id = config.get("processor_id")
            owner_id = config.get("owner_id")

            # Validate processor_id and owner_id are UUIDs
            if not _validate_uuid(str(processor_id)) or not _validate_uuid(str(owner_id)):
                current_app.logger.error("Dynamics webhook: invalid config IDs")
                errors += 1
                continue

            # Queue async processing via Celery
            from app.services.dynamics.tasks import process_vendor_webhook

            process_vendor_webhook.delay(
                processor_id=str(processor_id),
                owner_id=str(owner_id),
                vendor_id=vendor_id,
                change_type=change_type,
            )

            processed += 1

        except Exception as e:
            current_app.logger.error(f"Dynamics webhook processing error: {type(e).__name__}")
            errors += 1

    if duplicates > 0:
        current_app.logger.info(f"Dynamics webhook: {duplicates} duplicate notifications ignored")

    # Return 202 Accepted to acknowledge receipt
    # BC expects quick response (<3 seconds)
    return "", 202


def _extract_vendor_id(resource_url: str) -> Optional[str]:
    """
    Extract vendor ID from BC resource URL.

    Args:
        resource_url: URL like /companies({id})/vendors({vendorId})

    Returns:
        Vendor UUID string or None if not found/invalid.
    """
    import re

    if not resource_url or not isinstance(resource_url, str):
        return None

    match = re.search(r"/vendors\(([^)]+)\)", resource_url)
    if match:
        vendor_id = match.group(1)
        # Remove any quotes that might wrap the UUID
        vendor_id = vendor_id.strip("'\"")
        return vendor_id
    return None
