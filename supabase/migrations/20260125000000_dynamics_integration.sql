-- ============================================================
-- DYNAMICS 365 BUSINESS CENTRAL INTEGRATION TABLES
-- Migration: 20260125000000_dynamics_integration.sql
-- ============================================================

-- 1. Configuracion principal por processor
create table "public"."processor_dynamics_config" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- OAuth tokens (encrypted at application level)
    "access_token" text,
    "refresh_token" text,
    "token_expires_at" timestamp with time zone,

    -- BC connection info
    "tenant_id" text,
    "environment_name" text default 'Production'::text,
    "company_id" text,
    "company_name" text,

    -- Feature toggles
    "enabled" boolean not null default false,
    "vendor_sync_enabled" boolean not null default false,
    "invoice_export_enabled" boolean not null default false,

    -- Webhook subscription
    "webhook_subscription_id" text,
    "webhook_client_state" text,
    "webhook_expires_at" timestamp with time zone,

    -- Sync metadata
    "last_vendor_sync_at" timestamp with time zone,
    "last_full_sync_at" timestamp with time zone,
    "last_invoice_export_at" timestamp with time zone,

    -- Stats
    "total_vendors_synced" bigint default 0,
    "total_invoices_exported" bigint default 0,

    "created_at" timestamp with time zone not null default now(),
    "updated_at" timestamp with time zone not null default now(),

    constraint "processor_dynamics_config_pkey" primary key ("id"),
    constraint "processor_dynamics_config_processor_id_key" unique ("processor_id")
);

alter table "public"."processor_dynamics_config" enable row level security;


-- 2. Mapeo de vendors BC <-> contacts
create table "public"."dynamics_vendor_mapping" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- BC vendor info
    "bc_vendor_id" text not null,
    "bc_vendor_number" text,
    "bc_vendor_name" text,
    "bc_last_modified" timestamp with time zone,
    "bc_deleted" boolean default false,

    -- Local contact
    "contact_id" bigint,

    -- Sync metadata
    "last_synced_at" timestamp with time zone default now(),
    "sync_source" text default 'webhook'::text,

    "created_at" timestamp with time zone not null default now(),
    "updated_at" timestamp with time zone not null default now(),

    constraint "dynamics_vendor_mapping_pkey" primary key ("id"),
    constraint "dynamics_vendor_mapping_processor_vendor_key" unique ("processor_id", "bc_vendor_id"),
    constraint "dynamics_vendor_mapping_contact_id_fkey" foreign key ("contact_id") references "public"."contacts"("id") on delete set null
);

alter table "public"."dynamics_vendor_mapping" enable row level security;


-- 3. Tracking de exportacion de facturas
create table "public"."dynamics_invoice_export" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- Local invoice
    "invoice_id" integer not null,

    -- BC purchase invoice
    "bc_purchase_invoice_id" text,
    "bc_document_number" text,

    -- Status tracking
    "status" text not null default 'pending'::text,
    "error_message" text,
    "error_code" text,

    -- Retry logic
    "export_attempts" integer default 0,
    "last_attempt_at" timestamp with time zone,
    "next_retry_at" timestamp with time zone,

    -- Timestamps
    "exported_at" timestamp with time zone,
    "created_at" timestamp with time zone not null default now(),
    "updated_at" timestamp with time zone not null default now(),

    constraint "dynamics_invoice_export_pkey" primary key ("id"),
    constraint "dynamics_invoice_export_processor_invoice_key" unique ("processor_id", "invoice_id"),
    constraint "dynamics_invoice_export_invoice_id_fkey" foreign key ("invoice_id") references "public"."invoices"("id") on delete cascade
);

alter table "public"."dynamics_invoice_export" enable row level security;


-- 4. Historial de sincronizacion
create table "public"."dynamics_sync_history" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- Sync info
    "sync_type" text not null,
    "status" text not null,

    -- Metrics
    "items_processed" integer default 0,
    "items_succeeded" integer default 0,
    "items_failed" integer default 0,

    -- Error details
    "error_message" text,
    "error_details" jsonb,

    -- Timing
    "started_at" timestamp with time zone not null default now(),
    "completed_at" timestamp with time zone,
    "duration_ms" integer,

    constraint "dynamics_sync_history_pkey" primary key ("id")
);

alter table "public"."dynamics_sync_history" enable row level security;


-- 5. Campos disponibles de BC (cache de $metadata)
create table "public"."dynamics_available_fields" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    "entity_type" text not null,
    "field_name" text not null,
    "field_type" text,
    "is_standard" boolean default true,

    "last_fetched_at" timestamp with time zone default now(),

    constraint "dynamics_available_fields_pkey" primary key ("id"),
    constraint "dynamics_available_fields_processor_entity_field_key" unique ("processor_id", "entity_type", "field_name")
);

alter table "public"."dynamics_available_fields" enable row level security;


-- 6. Mapeo de campos personalizados
create table "public"."dynamics_field_mapping" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- Source (app)
    "source_entity" text not null,
    "source_field" text not null,

    -- Target (BC)
    "target_entity" text not null,
    "target_field" text not null,

    -- Transform
    "transform_type" text default 'none'::text,
    "transform_config" jsonb,

    "enabled" boolean default true,
    "created_at" timestamp with time zone not null default now(),
    "updated_at" timestamp with time zone not null default now(),

    constraint "dynamics_field_mapping_pkey" primary key ("id"),
    constraint "dynamics_field_mapping_processor_source_key" unique ("processor_id", "source_entity", "source_field")
);

alter table "public"."dynamics_field_mapping" enable row level security;


-- ============================================================
-- INDICES
-- ============================================================

create index "idx_dynamics_config_processor" on "public"."processor_dynamics_config" using btree ("processor_id");
create index "idx_dynamics_config_enabled" on "public"."processor_dynamics_config" using btree ("enabled") where ("enabled" = true);
create index "idx_dynamics_config_webhook_sub" on "public"."processor_dynamics_config" using btree ("webhook_subscription_id") where ("webhook_subscription_id" is not null);

create index "idx_dynamics_vendor_mapping_processor" on "public"."dynamics_vendor_mapping" using btree ("processor_id");
create index "idx_dynamics_vendor_mapping_contact" on "public"."dynamics_vendor_mapping" using btree ("contact_id");
create index "idx_dynamics_vendor_mapping_bc_vendor" on "public"."dynamics_vendor_mapping" using btree ("processor_id", "bc_vendor_id");

create index "idx_dynamics_invoice_export_processor" on "public"."dynamics_invoice_export" using btree ("processor_id");
create index "idx_dynamics_invoice_export_status" on "public"."dynamics_invoice_export" using btree ("status") where ("status" in ('pending', 'failed'));
create index "idx_dynamics_invoice_export_invoice" on "public"."dynamics_invoice_export" using btree ("invoice_id");

create index "idx_dynamics_sync_history_processor" on "public"."dynamics_sync_history" using btree ("processor_id");
create index "idx_dynamics_sync_history_started" on "public"."dynamics_sync_history" using btree ("started_at" desc);

create index "idx_dynamics_available_fields_processor" on "public"."dynamics_available_fields" using btree ("processor_id", "entity_type");

create index "idx_dynamics_field_mapping_processor" on "public"."dynamics_field_mapping" using btree ("processor_id");
create index "idx_dynamics_field_mapping_source" on "public"."dynamics_field_mapping" using btree ("processor_id", "source_entity");


-- ============================================================
-- ROW LEVEL SECURITY POLICIES
-- ============================================================

create policy "Users can access their own dynamics config"
on "public"."processor_dynamics_config" for all
using (auth.uid() = owner_id);

create policy "Users can access their own vendor mappings"
on "public"."dynamics_vendor_mapping" for all
using (auth.uid() = owner_id);

create policy "Users can access their own invoice exports"
on "public"."dynamics_invoice_export" for all
using (auth.uid() = owner_id);

create policy "Users can access their own sync history"
on "public"."dynamics_sync_history" for all
using (auth.uid() = owner_id);

create policy "Users can access their own available fields"
on "public"."dynamics_available_fields" for all
using (auth.uid() = owner_id);

create policy "Users can access their own field mappings"
on "public"."dynamics_field_mapping" for all
using (auth.uid() = owner_id);


-- ============================================================
-- TRIGGERS para updated_at
-- ============================================================

create or replace function "public"."update_dynamics_updated_at"()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

create trigger "trg_dynamics_config_updated"
    before update on "public"."processor_dynamics_config"
    for each row execute function "public"."update_dynamics_updated_at"();

create trigger "trg_dynamics_vendor_mapping_updated"
    before update on "public"."dynamics_vendor_mapping"
    for each row execute function "public"."update_dynamics_updated_at"();

create trigger "trg_dynamics_invoice_export_updated"
    before update on "public"."dynamics_invoice_export"
    for each row execute function "public"."update_dynamics_updated_at"();

create trigger "trg_dynamics_field_mapping_updated"
    before update on "public"."dynamics_field_mapping"
    for each row execute function "public"."update_dynamics_updated_at"();
