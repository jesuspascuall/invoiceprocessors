"""
Stripe payment service wrapper.

Handles checkout sessions, webhook events, and payment confirmations.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

import stripe
from flask import current_app

from .db import supabase_client
from .subscription_plans import get_subscription_plan


def _get_stripe_key() -> str:
    """Get Stripe secret key from environment."""
    key = os.getenv("STRIPE_SECRET_KEY", "")
    if not key:
        raise ValueError("STRIPE_SECRET_KEY not configured")
    return key


def initialize_stripe() -> None:
    """Initialize Stripe SDK with API key."""
    stripe.api_key = _get_stripe_key()


def _timestamp_to_date(value: Any) -> Optional[date]:
    """Convert a UNIX timestamp (seconds) to a date."""
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).date()
    except (TypeError, ValueError, OSError):
        return None


def _get_subscription_period_start(subscription_id: str) -> Optional[date]:
    """Return the current period start date for a subscription."""
    try:
        subscription = stripe.Subscription.retrieve(subscription_id)
    except stripe.StripeError as exc:
        current_app.logger.warning(f"Failed to fetch subscription period start: {exc}")
        return None
    except Exception as exc:  # pragma: no cover - defensive catch
        current_app.logger.warning(f"Unexpected error fetching subscription period start: {exc}")
        return None

    start_ts = subscription.get("current_period_start")
    return _timestamp_to_date(start_ts)


def is_plan_upgrade(current_plan_id: Optional[str], new_plan_id: str) -> bool:
    """
    Determine if changing from current plan to new plan is an upgrade.

    Compares plan prices. If new plan price is higher, it's an upgrade.
    If new plan price is lower or equal, it's a downgrade or lateral move.

    Args:
        current_plan_id: Current subscription plan ID (None if no current plan)
        new_plan_id: New plan ID user wants to switch to

    Returns:
        True if it's an upgrade (higher price), False for downgrade or lateral move
    """
    # If no current plan, treat as upgrade (new subscription)
    if not current_plan_id:
        return True

    current_plan = get_subscription_plan(current_plan_id)
    new_plan = get_subscription_plan(new_plan_id)

    if not current_plan or not new_plan:
        # If we can't fetch plan details, treat as upgrade to be safe
        return True

    current_price = current_plan.get("price", 0)
    new_price = new_plan.get("price", 0)

    # Upgrade if new price is higher
    return new_price > current_price


def create_checkout_session(
    owner_id: str,
    plan_id: str,
    stripe_price_id: Optional[str],
    success_url: str,
    cancel_url: str,
) -> Dict[str, Any]:
    """
    Create a Stripe Checkout session for a subscription plan purchase.

    Args:
        owner_id: User ID for metadata
        plan_id: Plan ID from subscription_plans table
        stripe_price_id: Stripe Price ID from subscription_plans.stripe_price_id
        success_url: URL to redirect after successful payment
        cancel_url: URL to redirect if user cancels

    Returns:
        Dictionary with session data including 'id' and 'url'

    Raises:
        stripe.error.StripeError: If Stripe API fails
    """
    initialize_stripe()

    try:
        # Create or retrieve Stripe customer
        sb = supabase_client()
        profile_response = sb.table("profiles").select("stripe_customer_id, subscription_plan_id, stripe_subscription_id").eq("id", owner_id).single().execute()

        stripe_customer_id = None
        current_plan_id = None
        current_subscription_id = None

        if profile_response.data:
            stripe_customer_id = profile_response.data.get("stripe_customer_id")
            current_plan_id = profile_response.data.get("subscription_plan_id")
            current_subscription_id = profile_response.data.get("stripe_subscription_id")

        if not stripe_customer_id:
            # Create new Stripe customer
            customer = stripe.Customer.create(
                metadata={
                    "owner_id": owner_id,
                }
            )
            stripe_customer_id = customer.id

            # Store customer ID in profiles
            sb.table("profiles").update({"stripe_customer_id": stripe_customer_id}).eq("id", owner_id).execute()

        # Determine if this is an upgrade or downgrade
        is_upgrade = is_plan_upgrade(current_plan_id, plan_id)

        # For existing subscriptions, we need to handle plan changes differently
        if current_subscription_id and not is_upgrade:
            # Check if downgrade is to Free plan
            new_plan = get_subscription_plan(plan_id)
            new_price = float(new_plan.get("price", 0)) if new_plan else 0

            if new_price == 0:
                # Downgrade to Free: Cancel subscription at period end (no new charge)
                try:
                    stripe.Subscription.modify(
                        current_subscription_id,
                        cancel_at_period_end=True,
                    )
                    current_app.logger.info(
                        f"Downgrade to Free: subscription {current_subscription_id} "
                        f"will cancel at period end for owner={owner_id}"
                    )
                    
                    # Update local DB to reflect scheduled downgrade
                    sb.rpc("handle_subscription_downgrade", {
                        "p_user_id": owner_id,
                        "p_new_plan_id": plan_id,
                        "p_current_plan_id": current_plan_id
                    }).execute()

                    downgrade_success_url = f"{success_url}?downgrade=1"
                    return {
                        "id": current_subscription_id,
                        "url": downgrade_success_url,
                        "modified": True,
                        "scheduled": True,
                    }

                except stripe.StripeError as e:
                    current_app.logger.error(f"Failed to cancel subscription at period end: {e}")
                    raise

            # Downgrade: Schedule for end of period using Stripe Subscription Schedules
            try:
                # 1. Retrieve current subscription to get period end
                stripe_sub = stripe.Subscription.retrieve(current_subscription_id)
                current_period_end = stripe_sub.current_period_end
                
                # 2. Get new price ID
                if not stripe_price_id:
                     # Fetch from DB if not provided (should be provided by caller usually, but failsafe)
                     new_plan_data = get_subscription_plan(plan_id)
                     if new_plan_data:
                        stripe_price_id = new_plan_data.get("stripe_price_id")
                
                if not stripe_price_id:
                     raise ValueError(f"No Stripe price ID found for plan {plan_id}")

                # 3. Create Subscription Schedule from existing subscription
                # This locks the current state as Phase 1
                schedule = stripe.SubscriptionSchedule.create(
                    from_subscription=current_subscription_id,
                )
                
                # 4. Update the schedule to transition to the new plan
                # Phase 0 is the current remaining period (automatically created by from_subscription)
                # Phase 1 will be the new plan
                stripe.SubscriptionSchedule.modify(
                    schedule.id,
                    phases=[
                        {
                            "items": [{"price": stripe_sub["items"]["data"][0]["price"]["id"], "quantity": 1}],
                            "end_date": current_period_end, # End at current period end
                        },
                        {
                            "items": [{"price": stripe_price_id, "quantity": 1}],
                            # Phase 2 starts automatically after Phase 1
                        }
                    ],
                )

                # 5. Keep local DB record for UI/State consistency
                sb.rpc("handle_subscription_downgrade", {
                    "p_user_id": owner_id,
                    "p_new_plan_id": plan_id,
                    "p_current_plan_id": current_plan_id
                }).execute()

                current_app.logger.info(
                    f"Plan downgrade scheduled via Stripe: owner={owner_id}, "
                    f"new_plan={plan_id}, schedule_id={schedule.id}"
                )

            except Exception as e:
                current_app.logger.error(f"Failed to handle atomic downgrade with Stripe Schedule for {owner_id}: {e}")
                raise

            downgrade_success_url = f"{success_url}?downgrade=1"

            return {
                "id": current_subscription_id,
                "url": downgrade_success_url,
                "modified": True,
                "scheduled": True,
            }

        # For new subscriptions or upgrades, create checkout session
        if not stripe_price_id:
            raise ValueError("Plan does not have a Stripe price configured")

        session_metadata = {
            "owner_id": owner_id,
            "plan_id": plan_id,
            "is_upgrade": str(is_upgrade).lower(),
        }

        # Handling Upgrades via Checkout (Cancel old + Create new)
        # If the user has an existing paid subscription (current_subscription_id is not None),
        # we add it to metadata so the webhook can cancel it after the new one is paid.
        #
        # If upgrading from Free (current_subscription_id is None), this block is skipped,
        # and it effectively calls session.create() as a new subscription, which is correct.
        if is_upgrade and current_subscription_id:
            current_app.logger.info(f"Preparing upgrade checkout for owner={owner_id} to plan={plan_id}. Previous sub: {current_subscription_id}")
            session_metadata["previous_subscription_id"] = current_subscription_id



        # Retry logic for handling "No such customer" error
        for attempt in range(2):
            try:
                session = stripe.checkout.Session.create(
                    customer=stripe_customer_id,
                    payment_method_types=["card"],
                    mode="subscription",  # Subscription mode for recurring payments
                    line_items=[
                        {
                            "price": stripe_price_id,
                            "quantity": 1,
                        }
                    ],
                    success_url=success_url,
                    cancel_url=cancel_url,
                    metadata=session_metadata,
                    # Allow promotion codes
                    allow_promotion_codes=True,
                    # Collect billing address
                    billing_address_collection="auto",
                )
                return {
                    "id": session.id,
                    "url": session.url,
                }
            except stripe.InvalidRequestError as e:
                # Check for specific "No such customer" error
                if "No such customer" in str(e) and attempt == 0:
                    current_app.logger.warning(
                        f"Stripe customer {stripe_customer_id} missing for owner={owner_id}. Re-creating customer and retrying..."
                    )
                    
                    # Create new Stripe customer
                    new_customer = stripe.Customer.create(
                        metadata={
                            "owner_id": owner_id,
                        }
                    )
                    stripe_customer_id = new_customer.id

                    # Update local DB: set new customer ID and clear old subscription
                    sb.table("profiles").update({
                        "stripe_customer_id": stripe_customer_id,
                        "stripe_subscription_id": None
                    }).eq("id", owner_id).execute()

                    # Cleanup metadata for retry since old subscription is gone
                    if "previous_subscription_id" in session_metadata:
                        del session_metadata["previous_subscription_id"]
                    
                    # Continue to next attempt
                    continue
                
                # If not the specific error or out of retries, re-raise
                current_app.logger.error(f"Stripe checkout error: {e}")
                raise
            except stripe.StripeError as e:
                current_app.logger.error(f"Stripe checkout error: {e}")
                raise

    except stripe.StripeError as e:
        current_app.logger.error(f"Stripe checkout error: {e}")
        raise


def construct_webhook_event(payload: bytes, sig_header: str) -> stripe.Event:
    """
    Verify and construct a webhook event from Stripe.

    Args:
        payload: Raw request body
        sig_header: Stripe-Signature header value

    Returns:
        Verified Stripe Event object

    Raises:
        ValueError: If signature verification fails
        stripe.error.SignatureVerificationError: If signature is invalid
    """
    initialize_stripe()

    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    if not webhook_secret:
        raise ValueError("STRIPE_WEBHOOK_SECRET not configured")

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
        return event
    except stripe.SignatureVerificationError as e:
        current_app.logger.error(f"Stripe webhook signature verification failed: {e}")
        raise


def process_successful_payment(
    owner_id: str,
    plan_id: str,
    session_id: str,
    subscription_id: str,
    customer_id: str,
    amount_total: int,
    *,
    is_upgrade: bool = False,
    previous_subscription_id: Optional[str] = None,
) -> None:
    """
    Process a successful payment by updating subscription and recording transaction.

    Args:
        owner_id: User ID
        plan_id: New subscription plan ID
        session_id: Stripe checkout session ID
        subscription_id: Stripe subscription ID
        customer_id: Stripe customer ID
        amount_total: Payment amount in cents
        is_upgrade: True when this checkout represents an upgrade of an existing plan
        previous_subscription_id: Subscription to cancel after upgrade (if any)
    """
    current_app.logger.info(
        f"[STRIPE] Starting process_successful_payment: owner_id={owner_id}, "
        f"plan_id={plan_id}, subscription_id={subscription_id}, is_upgrade={is_upgrade}"
    )

    sb = supabase_client()

    initialize_stripe()
    period_start_date = _get_subscription_period_start(subscription_id) or date.today()

    try:
        # Execute atomic payment and subscription update via RPC
        amount_euros = amount_total / 100  # Convert cents to euros
        
        sb.rpc("handle_successful_payment", {
            "p_user_id": owner_id,
            "p_plan_id": plan_id,
            "p_stripe_customer_id": customer_id,
            "p_stripe_subscription_id": subscription_id,
            "p_amount_euros": amount_euros,
            "p_is_upgrade": is_upgrade,
            "p_period_start_date": period_start_date.isoformat()
        }).execute()
        
        change_reason = "plan_upgraded" if is_upgrade else "subscription_created"

        if previous_subscription_id and previous_subscription_id != subscription_id:
            try:
                current_app.logger.info(
                    f"[STRIPE] Cancelling previous subscription: {previous_subscription_id}"
                )
                stripe.Subscription.delete(previous_subscription_id)
                current_app.logger.info(
                    f"[STRIPE] Cancelled previous subscription {previous_subscription_id} after upgrade for owner={owner_id}"
                )
            except stripe.StripeError as exc:
                current_app.logger.error(
                    f"[STRIPE] Failed to cancel previous subscription {previous_subscription_id} for owner={owner_id}: {exc}"
                )

        current_app.logger.info(
            f"[STRIPE] ✓ Subscription processed successfully: owner={owner_id}, "
            f"subscription={subscription_id}, plan={plan_id}, reason={change_reason}"
        )
    except Exception as e:
        current_app.logger.error(
            f"[STRIPE] ✗ Failed to process subscription for owner={owner_id}: {e}",
            exc_info=True
        )
        raise


def cancel_subscription(owner_id: str, subscription_id: str) -> None:
    """
    Cancel a Stripe subscription at period end.

    Args:
        owner_id: User ID
        subscription_id: Stripe subscription ID
    """
    initialize_stripe()
    sb = supabase_client()

    try:
        # Cancel subscription at period end (user keeps access until billing cycle ends)
        subscription = stripe.Subscription.modify(
            subscription_id,
            cancel_at_period_end=True,
        )

        # Record cancellation
        sb.table("subscription_changes").insert({
            "user_id": owner_id,
            "from_plan_id": None,
            "to_plan_id": None,
            "reason": "subscription_cancelled",
        }).execute()

        current_app.logger.info(
            f"Subscription cancelled at period end: owner={owner_id}, subscription={subscription_id}"
        )
    except stripe.StripeError as e:
        current_app.logger.error(f"Failed to cancel subscription: {e}")
        raise


def reactivate_subscription(owner_id: str, subscription_id: str) -> None:
    """
    Reactivate a cancelled subscription before period end.

    Args:
        owner_id: User ID
        subscription_id: Stripe subscription ID
    """
    initialize_stripe()
    sb = supabase_client()

    try:
        # Reactivate subscription
        subscription = stripe.Subscription.modify(
            subscription_id,
            cancel_at_period_end=False,
        )

        # Record reactivation
        sb.table("subscription_changes").insert({
            "user_id": owner_id,
            "from_plan_id": None,
            "to_plan_id": None,
            "reason": "subscription_reactivated",
        }).execute()

        current_app.logger.info(
            f"Subscription reactivated: owner={owner_id}, subscription={subscription_id}"
        )
    except stripe.StripeError as e:
        current_app.logger.error(f"Failed to reactivate subscription: {e}")
        raise


def create_customer_portal_session(customer_id: str, return_url: str) -> str:
    """
    Create a Stripe Customer Portal session for managing subscriptions.

    Args:
        customer_id: Stripe customer ID
        return_url: URL to redirect after portal session

    Returns:
        Portal session URL

    Raises:
        stripe.error.StripeError: If Stripe API fails
    """
    initialize_stripe()

    try:
        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=return_url,
        )
        return session.url
    except stripe.StripeError as e:
        current_app.logger.error(f"Failed to create portal session: {e}")
        raise


def cancel_scheduled_downgrade_action(owner_id: str, subscription_id: str) -> None:
    """
    Cancel a scheduled downgrade in Stripe (revert to current plan renewal).

    Handles two cases:
    1. Downgrade to Free: The subscription was set to cancel_at_period_end=True.
       We update it to cancel_at_period_end=False.
    2. Downgrade to Paid: A Subscription Schedule was created.
       We release the schedule to revert to the normal subscription behavior.

    Args:
        owner_id: User ID
        subscription_id: Stripe subscription ID
    """
    initialize_stripe()

    try:
        # Retrieve the subscription to check its status
        sub = stripe.Subscription.retrieve(subscription_id)
        
        # Case 1: Subscription is set to cancel at period end (Downgrade to Free)
        if sub.get("cancel_at_period_end"):
            stripe.Subscription.modify(
                subscription_id,
                cancel_at_period_end=False,
            )
            current_app.logger.info(
                f"Reverted cancel_at_period_end for subscription {subscription_id} (owner={owner_id})"
            )
            return

        # Case 2: Subscription is governed by a Schedule (Downgrade to Paid)
        schedule_id = sub.get("schedule")
        if schedule_id:
            # Releasing the schedule preserves the current subscription but removes future changes
            stripe.SubscriptionSchedule.release(schedule_id)
            current_app.logger.info(
                f"Released subscription schedule {schedule_id} for subscription {subscription_id} (owner={owner_id})"
            )
            return

        current_app.logger.info(
            f"No active downgrade found in Stripe for subscription {subscription_id} (owner={owner_id})"
        )

    except stripe.StripeError as e:
        current_app.logger.error(f"Failed to cancel scheduled downgrade in Stripe: {e}")
        raise
