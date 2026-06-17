-- ============================================================
-- DYNAMICS 365 BUSINESS CENTRAL INTEGRATION FIXES
-- Migration: 20260130000000_dynamics_fixes.sql
--
-- Fixes:
-- 1. Atomic increment function for sync stats (race condition fix)
-- 2. FK constraint to processors table
-- ============================================================

-- 1. Create atomic increment function for sync stats
-- This prevents race conditions when multiple workers update stats simultaneously
create or replace function "public"."increment_dynamics_sync_stats"(
    p_processor_id uuid,
    p_vendors_synced integer default 0,
    p_invoices_exported integer default 0
)
returns boolean
language plpgsql
security definer
as $$
begin
    update public.processor_dynamics_config
    set
        total_vendors_synced = coalesce(total_vendors_synced, 0) + p_vendors_synced,
        total_invoices_exported = coalesce(total_invoices_exported, 0) + p_invoices_exported,
        updated_at = now()
    where processor_id = p_processor_id;

    return found;
end;
$$;

-- Grant execute to service role only (for Celery tasks)
revoke all on function "public"."increment_dynamics_sync_stats" from public;
grant execute on function "public"."increment_dynamics_sync_stats" to service_role;


-- 2. Add FK constraint to processors table (if processors table exists)
-- This ensures processor_dynamics_config rows are linked to valid processors
do $$
begin
    -- Check if processors table exists before adding FK
    if exists (
        select 1 from information_schema.tables
        where table_schema = 'public' and table_name = 'processors'
    ) then
        -- Add FK if not already exists
        if not exists (
            select 1 from information_schema.table_constraints
            where constraint_name = 'processor_dynamics_config_processor_id_fkey'
            and table_name = 'processor_dynamics_config'
        ) then
            alter table "public"."processor_dynamics_config"
            add constraint "processor_dynamics_config_processor_id_fkey"
            foreign key ("processor_id")
            references "public"."processors"("id")
            on delete cascade;
        end if;
    end if;
end;
$$;


-- 3. Add index for faster webhook subscription lookups by client_state
-- (used in webhook validation)
create index if not exists "idx_dynamics_config_webhook_state"
on "public"."processor_dynamics_config" using btree ("webhook_client_state")
where ("webhook_client_state" is not null);
