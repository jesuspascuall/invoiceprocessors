-- ============================================================
-- FACTUSOL CLOUD INTEGRATION TABLES
-- Migration: 20260129000000_factusol_integration.sql
-- API DELSOL (https://api.sdelsol.com)
-- ============================================================

-- 1. Configuracion principal por processor
create table "public"."processor_factusol_config" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- API credentials (encrypted at application level)
    "codigo_fabricante" text,
    "api_email" text,
    "api_password" text,  -- encrypted

    -- Bearer token (encrypted at application level)
    "access_token" text,
    "token_obtained_at" timestamp with time zone,
    "token_expires_at" timestamp with time zone,

    -- Empresa seleccionada
    "empresa_id" text,
    "empresa_nombre" text,

    -- Feature toggles
    "enabled" boolean not null default false,
    "proveedor_sync_enabled" boolean not null default false,
    "factura_export_enabled" boolean not null default false,

    -- Sync metadata
    "last_proveedor_sync_at" timestamp with time zone,
    "last_factura_export_at" timestamp with time zone,

    -- Stats
    "total_proveedores_synced" bigint default 0,
    "total_facturas_exported" bigint default 0,

    "created_at" timestamp with time zone not null default now(),
    "updated_at" timestamp with time zone not null default now(),

    constraint "processor_factusol_config_pkey" primary key ("id"),
    constraint "processor_factusol_config_processor_id_key" unique ("processor_id")
);

alter table "public"."processor_factusol_config" enable row level security;


-- 2. Mapeo de proveedores Factusol <-> contacts
create table "public"."factusol_proveedor_mapping" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- Factusol proveedor info
    "factusol_proveedor_codigo" text not null,  -- CODPRO
    "factusol_proveedor_nombre" text,            -- NOFPRO

    -- Local contact
    "contact_id" bigint,

    -- Sync metadata
    "last_synced_at" timestamp with time zone default now(),
    "factusol_deleted" boolean default false,

    "created_at" timestamp with time zone not null default now(),
    "updated_at" timestamp with time zone not null default now(),

    constraint "factusol_proveedor_mapping_pkey" primary key ("id"),
    constraint "factusol_proveedor_mapping_processor_proveedor_key" unique ("processor_id", "factusol_proveedor_codigo"),
    constraint "factusol_proveedor_mapping_contact_id_fkey" foreign key ("contact_id") references "public"."contacts"("id") on delete set null
);

alter table "public"."factusol_proveedor_mapping" enable row level security;


-- 3. Tracking de exportacion de facturas a Factusol
create table "public"."factusol_factura_export" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- Local invoice
    "invoice_id" integer not null,

    -- Factusol factura recibida (F_FAR)
    "factusol_factura_id" text,
    "factusol_numero_documento" text,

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

    constraint "factusol_factura_export_pkey" primary key ("id"),
    constraint "factusol_factura_export_processor_invoice_key" unique ("processor_id", "invoice_id"),
    constraint "factusol_factura_export_invoice_id_fkey" foreign key ("invoice_id") references "public"."invoices"("id") on delete cascade
);

alter table "public"."factusol_factura_export" enable row level security;


-- 4. Historial de sincronizacion
create table "public"."factusol_sync_history" (
    "id" uuid not null default gen_random_uuid(),
    "processor_id" uuid not null,
    "owner_id" uuid not null,

    -- Sync info
    "sync_type" text not null,  -- 'manual', 'cron', 'reconciliation'
    "status" text not null,     -- 'started', 'completed', 'partial', 'failed'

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

    constraint "factusol_sync_history_pkey" primary key ("id")
);

alter table "public"."factusol_sync_history" enable row level security;


-- ============================================================
-- INDICES
-- ============================================================

create index "idx_factusol_config_processor" on "public"."processor_factusol_config" using btree ("processor_id");
create index "idx_factusol_config_enabled" on "public"."processor_factusol_config" using btree ("enabled") where ("enabled" = true);

create index "idx_factusol_proveedor_mapping_processor" on "public"."factusol_proveedor_mapping" using btree ("processor_id");
create index "idx_factusol_proveedor_mapping_contact" on "public"."factusol_proveedor_mapping" using btree ("contact_id");
create index "idx_factusol_proveedor_mapping_codigo" on "public"."factusol_proveedor_mapping" using btree ("processor_id", "factusol_proveedor_codigo");

create index "idx_factusol_factura_export_processor" on "public"."factusol_factura_export" using btree ("processor_id");
create index "idx_factusol_factura_export_status" on "public"."factusol_factura_export" using btree ("status") where ("status" in ('pending', 'failed'));
create index "idx_factusol_factura_export_invoice" on "public"."factusol_factura_export" using btree ("invoice_id");

create index "idx_factusol_sync_history_processor" on "public"."factusol_sync_history" using btree ("processor_id");
create index "idx_factusol_sync_history_started" on "public"."factusol_sync_history" using btree ("started_at" desc);


-- ============================================================
-- ROW LEVEL SECURITY POLICIES
-- ============================================================

create policy "Users can access their own factusol config"
on "public"."processor_factusol_config" for all
using (auth.uid() = owner_id);

create policy "Users can access their own proveedor mappings"
on "public"."factusol_proveedor_mapping" for all
using (auth.uid() = owner_id);

create policy "Users can access their own factura exports"
on "public"."factusol_factura_export" for all
using (auth.uid() = owner_id);

create policy "Users can access their own factusol sync history"
on "public"."factusol_sync_history" for all
using (auth.uid() = owner_id);


-- ============================================================
-- TRIGGERS para updated_at
-- ============================================================

-- Reuse function if exists from dynamics migration, otherwise create
create or replace function "public"."update_factusol_updated_at"()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

create trigger "trg_factusol_config_updated"
    before update on "public"."processor_factusol_config"
    for each row execute function "public"."update_factusol_updated_at"();

create trigger "trg_factusol_proveedor_mapping_updated"
    before update on "public"."factusol_proveedor_mapping"
    for each row execute function "public"."update_factusol_updated_at"();

create trigger "trg_factusol_factura_export_updated"
    before update on "public"."factusol_factura_export"
    for each row execute function "public"."update_factusol_updated_at"();
