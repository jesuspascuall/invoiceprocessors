"""
Stripe payment endpoints.

Handles checkout session creation, webhook events, and payment confirmation pages.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..services import stripe_service
from ..services.subscription_plans import get_subscription_plan
from ..services.i18n import get_translations, normalize_language
from ..services.usage_tracker import invalidate_user_cache
from ..utils.csrf import csrf_protected

bp = Blueprint("stripe_api", __name__, url_prefix="/api/stripe")


def _resolve_owner_id() -> Optional[str]:
    """Return the authenticated Supabase owner id, caching it in the session."""
    from ..auth_utils import current_supabase_user

    user = current_supabase_user(force=False) or {}
    owner_id = (user.get("id") or "").strip()
    if owner_id:
        session["owner_id"] = owner_id
        return owner_id
    cached = (session.get("owner_id") or "").strip()
    return cached or None


def _extract_invoice_period_start(invoice: Dict[str, Any]) -> Optional[str]:
    """
    Return the ISO date string for the start of the invoiced period, if available.
    """
    try:
        lines = (invoice.get("lines") or {}).get("data") or []
    except AttributeError:
        return None

    for line in lines:
        period = line.get("period") or {}
        start_ts = period.get("start")
        if start_ts is None:
            continue
        try:
            start_date = datetime.fromtimestamp(int(start_ts), tz=timezone.utc).date()
            return start_date.isoformat()
        except (TypeError, ValueError, OSError):
            continue
    return None


@bp.route("/create-checkout-session", methods=["POST"])
@csrf_protected
def create_checkout_session():
    """
    Create a Stripe Checkout session for upgrading subscription plan.

    Expects JSON body:
        {
            "plan_id": "plan-uuid"
        }

    Returns:
        JSON with checkout session URL or error message
    """
    from ..auth_utils import current_supabase_user

    user = current_supabase_user(force=False)
    owner_id = user.get("id") if user else None

    # For subscription changes, we use a default processor_id or the owner_id
    # since subscriptions are per-user, not per-processor
    # processor_id = getattr(g, "supabase_processor_id", None) or owner_id

    if not owner_id:
        return jsonify({"error": "Not authenticated"}), 401

    data = request.get_json()
    plan_id = data.get("plan_id")

    if not plan_id:
        return jsonify({"error": "plan_id is required"}), 400

    # Fetch plan details including Stripe price ID
    plan = get_subscription_plan(plan_id)
    if not plan:
        return jsonify({"error": "Invalid plan_id"}), 404

    stripe_price_id = plan.get("stripe_price_id")

    # Build success and cancel URLs
    success_url = url_for("stripe_api.payment_success", _external=True)
    cancel_url = url_for("stripe_api.payment_cancel", _external=True)

    try:
        checkout_session = stripe_service.create_checkout_session(
            owner_id=owner_id,
            plan_id=plan_id,
            stripe_price_id=stripe_price_id,
            success_url=success_url,
            cancel_url=cancel_url,
        )
        return jsonify({"url": checkout_session["url"]}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as e:
        current_app.logger.error(f"Error creating checkout session: {e}")
        return jsonify({"error": "Failed to create checkout session"}), 500


@bp.route("/webhook", methods=["POST"])
def webhook():
    """
    Stripe webhook endpoint for handling subscription events.

    Processes:
        - checkout.session.completed: Initial subscription creation
        - customer.subscription.updated: Subscription changes (plan upgrades, cancellations)
        - customer.subscription.deleted: Subscription ended
        - invoice.payment_succeeded: Recurring payment successful
        - invoice.payment_failed: Recurring payment failed
    """
    from ..services.db import supabase_client

    payload = request.get_data()
    sig_header = request.headers.get("Stripe-Signature")

    if not sig_header:
        current_app.logger.warning("Missing Stripe-Signature header")
        return jsonify({"error": "Missing signature"}), 400

    try:
        event = stripe_service.construct_webhook_event(payload, sig_header)
    except ValueError as e:
        current_app.logger.error(f"Invalid webhook payload: {e}")
        return jsonify({"error": "Invalid payload"}), 400
    except Exception as e:
        current_app.logger.error(f"Webhook signature verification failed: {e}")
        return jsonify({"error": "Invalid signature"}), 400

    # Extract event metadata
    event_id = event.get("id")
    event_type = event["type"]
    event_data = event.get("data", {}).get("object", {})

    # Idempotency check: Skip if we've already processed this event
    sb = supabase_client()
    try:
        existing = sb.table("processed_stripe_events").select("id").eq(
            "stripe_event_id", event_id
        ).execute()
        if existing.data:
            current_app.logger.info(
                f"Skipping duplicate webhook event: {event_id} ({event_type})"
            )
            return jsonify({"received": True, "duplicate": True}), 200
    except Exception as e:
        # If idempotency check fails, log but continue processing
        # Better to potentially double-process than to drop events
        current_app.logger.warning(f"Idempotency check failed: {e}")

    current_app.logger.info(f"Processing webhook event: {event_type} (id: {event_id})")

    try:
        if event_type == "checkout.session.completed":
            _handle_checkout_completed(event)
        elif event_type == "customer.subscription.updated":
            _handle_subscription_updated(event)
        elif event_type == "customer.subscription.deleted":
            _handle_subscription_deleted(event)
        elif event_type == "invoice.payment_succeeded":
            _handle_invoice_payment_succeeded(event)
        elif event_type == "invoice.payment_failed":
            _handle_invoice_payment_failed(event)
        else:
            current_app.logger.info(f"Unhandled event type: {event_type}")

        # Record successfully processed event for idempotency
        try:
            sb.table("processed_stripe_events").insert({
                "stripe_event_id": event_id,
                "event_type": event_type,
                "customer_id": event_data.get("customer"),
                "subscription_id": event_data.get("subscription") or event_data.get("id"),
            }).execute()
        except Exception as e:
            # Log but don't fail - the event was processed successfully
            current_app.logger.warning(f"Failed to record processed event: {e}")

    except Exception as e:
        current_app.logger.error(f"Failed to process webhook {event_type}: {e}")
        return jsonify({"error": "Processing failed"}), 500

    return jsonify({"received": True}), 200


def _handle_checkout_completed(event):
    """Handle checkout.session.completed event."""
    from ..services.db import supabase_client

    checkout_session = event["data"]["object"]
    metadata = checkout_session.get("metadata", {})

    owner_id = metadata.get("owner_id")
    # processor_id = metadata.get("processor_id") # Deprecated
    plan_id = metadata.get("plan_id")
    session_id = checkout_session.get("id")
    subscription_id = checkout_session.get("subscription")
    customer_id = checkout_session.get("customer")
    amount_total = checkout_session.get("amount_total", 0)
    is_upgrade = str(metadata.get("is_upgrade", "")).lower() in {"true", "1", "yes"}
    previous_subscription_id = metadata.get("previous_subscription_id")

    current_app.logger.info(
        f"Processing checkout.session.completed: session_id={session_id}, "
        f"owner_id={owner_id}, plan_id={plan_id}, subscription_id={subscription_id}, "
        f"is_upgrade={is_upgrade}"
    )

    if not all([owner_id, plan_id, session_id, subscription_id]):
        current_app.logger.error(
            f"Missing required data in checkout.session.completed. "
            f"owner_id={owner_id}, plan_id={plan_id}, "
            f"session_id={session_id}, subscription_id={subscription_id}"
        )
        return

    try:
        stripe_service.process_successful_payment(
            owner_id=owner_id,
            plan_id=plan_id,
            session_id=session_id,
            subscription_id=subscription_id,
            customer_id=customer_id,
            amount_total=amount_total,
            is_upgrade=is_upgrade,
            previous_subscription_id=previous_subscription_id,
        )
        current_app.logger.info(
            f"Successfully processed checkout.session.completed for owner_id={owner_id}, "
            f"plan_id={plan_id}"
        )
    except Exception as e:
        current_app.logger.error(
            f"Error in process_successful_payment for owner_id={owner_id}: {e}",
            exc_info=True
        )


def _handle_subscription_updated(event):
    """Handle customer.subscription.updated event."""
    from ..services.db import supabase_client

    subscription = event["data"]["object"]
    customer_id = subscription.get("customer")
    subscription_id = subscription.get("id")
    status = subscription.get("status")
    cancel_at_period_end = subscription.get("cancel_at_period_end", False)

    # Find user by customer_id
    sb = supabase_client()
    profile_response = sb.table("profiles").select("id, subscription_plan_id").eq("stripe_customer_id", customer_id).limit(1).execute()

    if not profile_response.data:
        current_app.logger.warning(f"No profile found for customer {customer_id}")
        return

    owner_id = profile_response.data[0]["id"]
    current_plan_id = profile_response.data[0].get("subscription_plan_id")

    # Update subscription status
    if cancel_at_period_end:
        current_app.logger.info(f"Subscription {subscription_id} marked for cancellation")
    elif status in ["active", "trialing", "past_due"]:
        # Get the new price ID from the subscription
        try:
            items = subscription.get("items", {}).get("data", [])
            if items:
                new_price_id = items[0].get("price", {}).get("id")
                current_app.logger.info(f"Webhook: Found price ID {new_price_id} in subscription {subscription_id}")
                
                if new_price_id:
                    # Find the corresponding local plan
                    from ..services.subscription_plans import get_subscription_plan_by_stripe_price_id
                    new_plan = get_subscription_plan_by_stripe_price_id(new_price_id)
                    
                    if new_plan:
                        new_plan_id = new_plan["id"]
                        current_app.logger.info(f"Webhook: Mapped price {new_price_id} to plan {new_plan_id}")
                        
                        # Update profile if plan has changed
                        if new_plan_id != current_plan_id:
                            # Get period start for current_month_period
                            current_period_start = subscription.get("current_period_start")
                            period_start_iso = None
                            if current_period_start:
                                from datetime import datetime, timezone
                                period_start_iso = datetime.fromtimestamp(current_period_start, tz=timezone.utc).date().isoformat()

                            updates = {
                                "subscription_plan_id": new_plan_id,
                                "stripe_subscription_id": subscription_id,
                                "subscription_status": status,
                                # Reset invoice count on upgrade/downgrade
                                "current_month_invoice_count": 0
                            }
                            if period_start_iso:
                                updates["current_month_period"] = period_start_iso

                            sb.table("profiles").update(updates).eq("id", owner_id).execute()

                            # Invalidate session cache to reflect updated subscription immediately
                            invalidate_user_cache(owner_id)

                            # Record the change
                            sb.table("subscription_changes").insert({
                                "user_id": owner_id,
                                "from_plan_id": current_plan_id,
                                "to_plan_id": new_plan_id,
                                "reason": "webhook_subscription_updated",
                            }).execute()
                            
                            current_app.logger.info(
                                f"Updated plan for user {owner_id} to {new_plan_id} via webhook. "
                                f"Status: {status}. Period: {period_start_iso}"
                            )
                        else:
                            current_app.logger.info(f"Webhook: Plan {new_plan_id} matches current plan. Only updating status.")
                            # Just update status if needed
                            sb.table("profiles").update({
                                "subscription_status": status,
                                "stripe_subscription_id": subscription_id
                            }).eq("id", owner_id).execute()
                            current_app.logger.info(f"Subscription status updated to {status} for user {owner_id}")
                    else:
                        current_app.logger.warning(f"Webhook: No local plan found for Stripe price {new_price_id}")
                else:
                    current_app.logger.warning(f"Webhook: No price ID found in subscription items for {subscription_id}")
            else:
                current_app.logger.warning(f"Webhook: No items found in subscription {subscription_id}")
        except Exception as e:
            current_app.logger.error(f"Error updating subscription from webhook: {e}", exc_info=True)
    else:
        current_app.logger.warning(f"Subscription {subscription_id} is {status}")


def _handle_subscription_deleted(event):
    """Handle customer.subscription.deleted event."""
    from ..services.db import supabase_client

    subscription = event["data"]["object"]
    customer_id = subscription.get("customer")
    subscription_id = subscription.get("id")

    # Find user by customer_id
    sb = supabase_client()
    profile_response = sb.table("profiles").select(
        "id, subscription_plan_id, stripe_subscription_id, scheduled_plan_id"
    ).eq("stripe_customer_id", customer_id).single().execute()

    if not profile_response.data:
        current_app.logger.warning(f"No profile found for customer {customer_id}")
        return

    owner_id = profile_response.data["id"]
    old_plan_id = profile_response.data.get("subscription_plan_id")
    current_subscription_id = profile_response.data.get("stripe_subscription_id")
    scheduled_plan_id = profile_response.data.get("scheduled_plan_id")

    # Only clear subscription if the deleted subscription is the current one
    # (not an old subscription cancelled during an upgrade)
    if current_subscription_id == subscription_id:
        # Check if there's a scheduled plan (e.g., downgrade to Free)
        if scheduled_plan_id:
            # Apply the scheduled plan
            sb.table("profiles").update({
                "subscription_plan_id": scheduled_plan_id,
                "stripe_subscription_id": None,
                "scheduled_plan_id": None,
            }).eq("id", owner_id).execute()

            # Invalidate session cache to reflect scheduled plan immediately
            invalidate_user_cache(owner_id)

            to_plan_id = scheduled_plan_id
            reason = "plan_downgrade_applied"
            current_app.logger.info(
                f"Subscription {subscription_id} ended and scheduled plan {scheduled_plan_id} "
                f"applied for user {owner_id}"
            )
        else:
            # No scheduled plan, clear subscription completely
            sb.table("profiles").update({
                "subscription_plan_id": None,
                "stripe_subscription_id": None,
            }).eq("id", owner_id).execute()

            # Invalidate session cache to reflect subscription cancellation immediately
            invalidate_user_cache(owner_id)

            to_plan_id = None
            reason = "subscription_ended"
            current_app.logger.info(f"Subscription {subscription_id} ended for user {owner_id}")

        # Record the change
        sb.table("subscription_changes").insert({
            "user_id": owner_id,
            "from_plan_id": old_plan_id,
            "to_plan_id": to_plan_id,
            "reason": reason,
        }).execute()

    else:
        current_app.logger.info(
            f"Ignoring subscription.deleted for {subscription_id} because it's not the current subscription "
            f"(current: {current_subscription_id}). This was likely an old subscription cancelled during upgrade."
        )


def _handle_invoice_payment_succeeded(event):
    """Handle invoice.payment_succeeded event (recurring payments)."""
    from ..services.db import supabase_client
    from ..services.subscription_plans import get_subscription_plan

    invoice = event["data"]["object"]
    customer_id = invoice.get("customer")
    subscription_id = invoice.get("subscription")
    amount_paid = invoice.get("amount_paid", 0)
    billing_reason = invoice.get("billing_reason")

    # Find user by customer_id
    sb = supabase_client()
    profile_response = sb.table("profiles").select("id, subscription_plan_id, scheduled_plan_id").eq("stripe_customer_id", customer_id).single().execute()

    if not profile_response.data:
        current_app.logger.warning(f"No profile found for customer {customer_id}")
        return

    owner_id = profile_response.data["id"]
    current_plan_id = profile_response.data.get("subscription_plan_id")
    scheduled_plan_id = profile_response.data.get("scheduled_plan_id")
    period_start_iso = _extract_invoice_period_start(invoice)

    profile_updates: Dict[str, Any] = {}
    if period_start_iso:
        profile_updates["current_month_period"] = period_start_iso
        # Reset invoice counter when new billing period starts
        profile_updates["current_month_invoice_count"] = 0

    # Check if this is a renewal and there's a scheduled downgrade to a paid plan
    # Note: Downgrades to Free are handled via subscription.deleted webhook
    if billing_reason == "subscription_cycle" and scheduled_plan_id:
        # Apply the scheduled downgrade to paid plan
        scheduled_plan = get_subscription_plan(scheduled_plan_id)
        if scheduled_plan:
            scheduled_price = float(scheduled_plan.get("price", 0))

            # Only handle downgrades to paid plans here
            # Downgrades to Free (price=0) are handled by subscription.deleted webhook
            if scheduled_price > 0 and scheduled_plan.get("stripe_price_id"):
                try:
                    stripe_service.initialize_stripe()

                    # Downgrade to paid plan: Modify subscription
                    subscription = stripe_service.stripe.Subscription.retrieve(subscription_id)
                    subscription_item_id = subscription['items']['data'][0]['id']

                    stripe_service.stripe.Subscription.modify(
                        subscription_id,
                        items=[{
                            'id': subscription_item_id,
                            'price': scheduled_plan["stripe_price_id"],
                        }],
                        proration_behavior='none',  # No proration for scheduled downgrades
                    )

                    # Update profile with new plan
                    profile_updates["subscription_plan_id"] = scheduled_plan_id
                    profile_updates["scheduled_plan_id"] = None  # Clear scheduled plan

                    current_app.logger.info(f"Scheduled downgrade to paid plan applied: owner={owner_id}, new_plan={scheduled_plan_id}")

                    # Record the change
                    sb.table("subscription_changes").insert({
                        "user_id": owner_id,
                        "from_plan_id": current_plan_id,
                        "to_plan_id": scheduled_plan_id,
                        "reason": "plan_downgrade_applied",
                    }).execute()

                    current_plan_id = scheduled_plan_id  # Update for payment record

                except Exception as e:
                    current_app.logger.error(f"Failed to apply scheduled downgrade: {e}")

    if profile_updates:
        sb.table("profiles").update(profile_updates).eq("id", owner_id).execute()

        # Invalidate session cache if profile was updated (subscription changes, usage resets, etc.)
        invalidate_user_cache(owner_id)

    # Record recurring payment (not initial payment, which is recorded in checkout.session.completed)
    # Only record if this is a subscription cycle renewal, not the initial invoice
    if billing_reason == "subscription_cycle":
        if not current_plan_id:
            current_app.logger.warning(
                f"Skipping payment record for subscription_cycle because current_plan_id is None. "
                f"owner_id={owner_id}, subscription_id={subscription_id}"
            )
        else:
            amount_euros = amount_paid / 100
            sb.table("payments").insert({
                "user_id": owner_id,
                "stripe_subscription_id": subscription_id,
                "to_plan_id": current_plan_id,
                "amount": amount_euros,
                "currency": "EUR",
                "status": "completed",
                "payment_method": "card",
            }).execute()

            current_app.logger.info(f"Recurring payment succeeded: user={owner_id}, amount={amount_euros}")
    else:
        current_app.logger.info(
            f"Skipping payment record for billing_reason={billing_reason} "
            f"(initial payment already recorded in checkout.session.completed)"
        )


def _handle_invoice_payment_failed(event):
    """Handle invoice.payment_failed event."""
    invoice = event["data"]["object"]
    customer_id = invoice.get("customer")
    subscription_id = invoice.get("subscription")

    current_app.logger.error(
        f"Payment failed for customer {customer_id}, subscription {subscription_id}"
    )
    # TODO: Notify user about failed payment


@bp.route("/customer-portal", methods=["POST"])
@csrf_protected
def customer_portal():
    """
    Create a Stripe Customer Portal session.

    Returns a URL where the user can manage their subscription, payment methods,
    and billing history.
    """
    from ..services.db import supabase_client

    owner_id = _resolve_owner_id()

    if not owner_id:
        return jsonify({"error": "Not authenticated"}), 401

    # Get customer ID from profile
    sb = supabase_client()
    try:
        profile_response = sb.table("profiles").select("stripe_customer_id").eq("id", owner_id).single().execute()

        if not profile_response.data or not profile_response.data.get("stripe_customer_id"):
            return jsonify({"error": "No active subscription found"}), 404

        customer_id = profile_response.data["stripe_customer_id"]

        # Create portal session
        return_url = url_for("home.index", _external=True)
        portal_url = stripe_service.create_customer_portal_session(customer_id, return_url)

        return jsonify({"url": portal_url}), 200

    except Exception as e:
        current_app.logger.error(f"Error creating portal session: {e}")
        return jsonify({"error": "Failed to create portal session"}), 500


@bp.route("/cancel-subscription", methods=["POST"])
@csrf_protected
def cancel_subscription():
    """
    Cancel the user's subscription at the end of the billing period.
    """
    from ..services.db import supabase_client

    owner_id = _resolve_owner_id()

    if not owner_id:
        return jsonify({"error": "Not authenticated"}), 401

    # Get subscription ID from profile
    sb = supabase_client()
    try:
        profile_response = sb.table("profiles").select("stripe_subscription_id").eq("id", owner_id).single().execute()

        if not profile_response.data or not profile_response.data.get("stripe_subscription_id"):
            return jsonify({"error": "No active subscription found"}), 404

        subscription_id = profile_response.data["stripe_subscription_id"]

        # Cancel subscription
        stripe_service.cancel_subscription(owner_id, subscription_id)

        return jsonify({"message": "Subscription will be cancelled at the end of the billing period"}), 200

    except Exception as e:
        current_app.logger.error(f"Error cancelling subscription: {e}")
        return jsonify({"error": "Failed to cancel subscription"}), 500


@bp.route("/reactivate-subscription", methods=["POST"])
@csrf_protected
def reactivate_subscription():
    """
    Reactivate a cancelled subscription before the end of the billing period.
    """
    from ..services.db import supabase_client

    owner_id = _resolve_owner_id()

    if not owner_id:
        return jsonify({"error": "Not authenticated"}), 401

    # Get subscription ID from profile
    sb = supabase_client()
    try:
        profile_response = sb.table("profiles").select("stripe_subscription_id").eq("id", owner_id).single().execute()

        if not profile_response.data or not profile_response.data.get("stripe_subscription_id"):
            return jsonify({"error": "No active subscription found"}), 404

        subscription_id = profile_response.data["stripe_subscription_id"]

        # Reactivate subscription
        stripe_service.reactivate_subscription(owner_id, subscription_id)

        return jsonify({"message": "Subscription has been reactivated"}), 200

    except Exception as e:
        current_app.logger.error(f"Error reactivating subscription: {e}")
        return jsonify({"error": "Failed to reactivate subscription"}), 500


@bp.route("/cancel-scheduled-downgrade", methods=["POST"])
@csrf_protected
def cancel_scheduled_downgrade():
    """
    Cancel a scheduled downgrade and keep the current plan.
    """
    from ..services.db import supabase_client

    owner_id = _resolve_owner_id()

    if not owner_id:
        return jsonify({"error": "Not authenticated"}), 401

    sb = supabase_client()
    try:
        profile_response = sb.table("profiles").select("scheduled_plan_id, stripe_subscription_id").eq("id", owner_id).single().execute()

        profile = profile_response.data
        if not profile or not profile.get("scheduled_plan_id"):
            return jsonify({"error": "No scheduled downgrade found"}), 404

        # Cancel in Stripe if subscription ID exists
        subscription_id = profile.get("stripe_subscription_id")
        if subscription_id:
            try:
                stripe_service.cancel_scheduled_downgrade_action(owner_id, subscription_id)
            except Exception as e:
                current_app.logger.error(f"Failed to cancel downgrade in Stripe: {e}")
                # We continue to clear it locally to avoid UI inconsistencies, 
                # but log the critical error. User might need support.

        # Clear the scheduled plan
        sb.table("profiles").update({
            "scheduled_plan_id": None,
        }).eq("id", owner_id).execute()

        # Record the cancellation
        sb.table("subscription_changes").insert({
            "user_id": owner_id,
            "from_plan_id": None,
            "to_plan_id": None,
            "reason": "scheduled_downgrade_cancelled",
        }).execute()

        current_app.logger.info(f"Scheduled downgrade cancelled: owner={owner_id}")

        return jsonify({"message": "Scheduled downgrade has been cancelled"}), 200

    except Exception as e:
        current_app.logger.error(f"Error cancelling scheduled downgrade: {e}")
        return jsonify({"error": "Failed to cancel scheduled downgrade"}), 500


@bp.route("/subscription-info", methods=["GET"])
def subscription_info():
    """
    Get current subscription information including any scheduled plan changes.

    Returns:
        JSON with current plan, scheduled plan (if any), and subscription details
    """
    from ..services.db import supabase_client
    from ..services.subscription_plans import get_subscription_plan

    owner_id = _resolve_owner_id()

    if not owner_id:
        return jsonify({"error": "Not authenticated"}), 401

    sb = supabase_client()
    try:
        profile_response = sb.table("profiles").select(
            "subscription_plan_id, scheduled_plan_id, stripe_subscription_id"
        ).eq("id", owner_id).single().execute()

        if not profile_response.data:
            return jsonify({"error": "Profile not found"}), 404

        current_plan_id = profile_response.data.get("subscription_plan_id")
        scheduled_plan_id = profile_response.data.get("scheduled_plan_id")
        subscription_id = profile_response.data.get("stripe_subscription_id")

        result = {
            "has_subscription": subscription_id is not None,
            "current_plan": None,
            "scheduled_plan": None,
            "has_scheduled_downgrade": scheduled_plan_id is not None,
        }

        # Get current plan details
        if current_plan_id:
            current_plan = get_subscription_plan(current_plan_id)
            if current_plan:
                result["current_plan"] = {
                    "id": current_plan["id"],
                    "name": current_plan.get("name"),
                    "price": current_plan.get("price"),
                    "invoices_per_month": current_plan.get("invoices_per_month"),
                }

        # Get scheduled plan details
        if scheduled_plan_id:
            scheduled_plan = get_subscription_plan(scheduled_plan_id)
            if scheduled_plan:
                result["scheduled_plan"] = {
                    "id": scheduled_plan["id"],
                    "name": scheduled_plan.get("name"),
                    "price": scheduled_plan.get("price"),
                    "invoices_per_month": scheduled_plan.get("invoices_per_month"),
                }

        # Get subscription details from Stripe if available
        if subscription_id:
            try:
                stripe_service.initialize_stripe()
                subscription = stripe_service.stripe.Subscription.retrieve(subscription_id)
                result["next_billing_date"] = subscription.get("current_period_end")
                result["cancel_at_period_end"] = subscription.get("cancel_at_period_end", False)
            except Exception as e:
                current_app.logger.warning(f"Could not retrieve Stripe subscription: {e}")

        return jsonify(result), 200

    except Exception as e:
        current_app.logger.error(f"Error getting subscription info: {e}")
        return jsonify({"error": "Failed to get subscription info"}), 500


@bp.route("/success")
def payment_success():
    """
    Payment success page.

    Shown after user completes Stripe checkout.
    """
    language = normalize_language(session.get("profile_language"))
    translations = get_translations(language)
    stripe_strings = translations.get("stripe", {})
    mailbox_strings = translations.get("mailbox", {})
    subscription_strings = translations.get("subscription", {})

    if request.args.get("downgrade") == "1":
        success_message = (
            subscription_strings.get("downgrade_success")
            or "Downgrade scheduled successfully. Your plan will change at the end of the current billing period."
        )
    else:
        success_message = (
            stripe_strings.get("payment_success_flash")
            or stripe_strings.get("payment_success")
            or "Subscription activated successfully! Welcome aboard."
        )
    flash(success_message, "success")

    if request.args.get("view") == "1":
        return render_template(
            "stripe/success.html",
            stripe_strings=stripe_strings,
            mailbox_strings=mailbox_strings,
            subscription_strings=subscription_strings,
        )

    return redirect(url_for("profile.subscription"))


@bp.route("/cancel")
def payment_cancel():
    """
    Payment cancellation page.

    Shown if user cancels Stripe checkout.
    """
    language = normalize_language(session.get("profile_language"))
    translations = get_translations(language)
    stripe_strings = translations.get("stripe", {})
    mailbox_strings = translations.get("mailbox", {})
    subscription_strings = translations.get("subscription", {})

    flash(
        "The checkout was cancelled. Your subscription has not been modified.",
        "info",
    )
    return render_template(
        "stripe/cancel.html",
        stripe_strings=stripe_strings,
        mailbox_strings=mailbox_strings,
        subscription_strings=subscription_strings,
    )
