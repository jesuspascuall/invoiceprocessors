-- ============================================================
-- FACTUSOL ATOMIC INCREMENT FUNCTION
-- Migration: 20260130000000_factusol_atomic_increment.sql
-- Fixes race condition in increment_sync_stats
-- ============================================================

-- Function to atomically increment sync statistics
create or replace function "public"."factusol_increment_sync_stats"(
    p_processor_id uuid,
    p_proveedores_synced bigint default 0,
    p_facturas_exported bigint default 0
)
returns boolean
language plpgsql
security definer
as $$
begin
    update "public"."processor_factusol_config"
    set
        "total_proveedores_synced" = coalesce("total_proveedores_synced", 0) + p_proveedores_synced,
        "total_facturas_exported" = coalesce("total_facturas_exported", 0) + p_facturas_exported,
        "updated_at" = now()
    where "processor_id" = p_processor_id;

    return found;
end;
$$;

-- Grant execute permission to authenticated users and service role
grant execute on function "public"."factusol_increment_sync_stats"(uuid, bigint, bigint) to authenticated;
grant execute on function "public"."factusol_increment_sync_stats"(uuid, bigint, bigint) to service_role;
