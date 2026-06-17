-- Migration: Security fixes for payment system vulnerabilities
-- Date: 2026-01-31
-- Fixes:
--   1. CRITICAL: Revoke public execute permissions on sensitive RPC functions
--   2. CRITICAL: Restrict profiles UPDATE policy to only allow 'language' column updates
--   3. HIGH: Create table for webhook idempotency tracking

-- ============================================================================
-- FIX #1: Revoke public execute permissions on sensitive RPC functions
-- ============================================================================
-- These functions should only be callable by the service_role (backend)
-- Not by authenticated users directly via the Supabase client

REVOKE EXECUTE ON FUNCTION public.handle_successful_payment(uuid, uuid, text, text, numeric, boolean, date) FROM authenticated;
REVOKE EXECUTE ON FUNCTION public.handle_successful_payment(uuid, uuid, text, text, numeric, boolean, date) FROM anon;
REVOKE EXECUTE ON FUNCTION public.handle_successful_payment(uuid, uuid, text, text, numeric, boolean, date) FROM public;

REVOKE EXECUTE ON FUNCTION public.handle_subscription_downgrade(uuid, uuid, uuid) FROM authenticated;
REVOKE EXECUTE ON FUNCTION public.handle_subscription_downgrade(uuid, uuid, uuid) FROM anon;
REVOKE EXECUTE ON FUNCTION public.handle_subscription_downgrade(uuid, uuid, uuid) FROM public;

REVOKE EXECUTE ON FUNCTION public.increment_user_invoice_count(uuid) FROM authenticated;
REVOKE EXECUTE ON FUNCTION public.increment_user_invoice_count(uuid) FROM anon;
REVOKE EXECUTE ON FUNCTION public.increment_user_invoice_count(uuid) FROM public;

REVOKE EXECUTE ON FUNCTION public.reset_monthly_invoice_counts() FROM authenticated;
REVOKE EXECUTE ON FUNCTION public.reset_monthly_invoice_counts() FROM anon;
REVOKE EXECUTE ON FUNCTION public.reset_monthly_invoice_counts() FROM public;

-- Ensure service_role can still execute these functions
GRANT EXECUTE ON FUNCTION public.handle_successful_payment(uuid, uuid, text, text, numeric, boolean, date) TO service_role;
GRANT EXECUTE ON FUNCTION public.handle_subscription_downgrade(uuid, uuid, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.increment_user_invoice_count(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.reset_monthly_invoice_counts() TO service_role;

-- ============================================================================
-- FIX #2: Restrict profiles UPDATE policy to only allow 'language' column
-- ============================================================================
-- Users should NOT be able to update subscription-related columns directly

-- Drop the existing overly permissive policy
DROP POLICY IF EXISTS "Users can update own profile" ON profiles;

-- Create a new restrictive policy that only allows updating 'language'
-- All other columns (subscription_plan_id, stripe_*, counters, etc.) are protected
CREATE POLICY "Users can update own profile language only" ON profiles
FOR UPDATE TO authenticated
USING (id = auth.uid())
WITH CHECK (
    id = auth.uid()
    -- Ensure subscription-related columns are not being changed
    AND subscription_plan_id IS NOT DISTINCT FROM (SELECT subscription_plan_id FROM profiles WHERE id = auth.uid())
    AND stripe_customer_id IS NOT DISTINCT FROM (SELECT stripe_customer_id FROM profiles WHERE id = auth.uid())
    AND stripe_subscription_id IS NOT DISTINCT FROM (SELECT stripe_subscription_id FROM profiles WHERE id = auth.uid())
    AND scheduled_plan_id IS NOT DISTINCT FROM (SELECT scheduled_plan_id FROM profiles WHERE id = auth.uid())
    AND subscription_status IS NOT DISTINCT FROM (SELECT subscription_status FROM profiles WHERE id = auth.uid())
    AND current_month_invoice_count IS NOT DISTINCT FROM (SELECT current_month_invoice_count FROM profiles WHERE id = auth.uid())
    AND current_month_period IS NOT DISTINCT FROM (SELECT current_month_period FROM profiles WHERE id = auth.uid())
    AND monthly_invoice_usage IS NOT DISTINCT FROM (SELECT monthly_invoice_usage FROM profiles WHERE id = auth.uid())
);

-- ============================================================================
-- FIX #3: Create table for webhook idempotency tracking
-- ============================================================================

CREATE TABLE IF NOT EXISTS public.processed_stripe_events (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    stripe_event_id text NOT NULL UNIQUE,
    event_type text NOT NULL,
    processed_at timestamptz DEFAULT now() NOT NULL,
    -- Store minimal metadata for debugging
    customer_id text,
    subscription_id text
);

-- Index for fast lookups by stripe_event_id
CREATE INDEX IF NOT EXISTS idx_processed_stripe_events_event_id
ON public.processed_stripe_events(stripe_event_id);

-- Index for cleanup of old events (events older than 30 days can be deleted)
CREATE INDEX IF NOT EXISTS idx_processed_stripe_events_processed_at
ON public.processed_stripe_events(processed_at);

-- RLS: Only service_role can access this table
ALTER TABLE public.processed_stripe_events ENABLE ROW LEVEL SECURITY;

-- No policies for authenticated users - only service_role can insert/select
-- This is intentional: webhooks are processed server-side only

-- Grant permissions only to service_role
GRANT SELECT, INSERT ON public.processed_stripe_events TO service_role;

-- Add comment for documentation
COMMENT ON TABLE public.processed_stripe_events IS
'Tracks processed Stripe webhook events to ensure idempotency. Events are checked before processing to prevent duplicate handling.';

-- ============================================================================
-- CLEANUP: Fix functions with mutable search_path (from security advisor)
-- ============================================================================

ALTER FUNCTION public.factusol_increment_sync_stats(uuid, bigint, bigint)
SET search_path TO 'public', 'pg_temp';

ALTER FUNCTION public.increment_dynamics_sync_stats(uuid, integer, integer)
SET search_path TO 'public', 'pg_temp';

ALTER FUNCTION public.update_factusol_updated_at()
SET search_path TO 'public', 'pg_temp';

ALTER FUNCTION public.update_dynamics_updated_at()
SET search_path TO 'public', 'pg_temp';
