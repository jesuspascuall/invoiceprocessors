-- Migration: Drop ui_field_prefs table (now obsolete)
-- Date: 2026-01-22
-- Description:
--   The ui_field_prefs table is no longer needed because:
--   1. Field visibility is now controlled by custom_extracted_fields.is_active
--   2. Export preferences (show_invoice_items_group, repeat_invoice_data) have been
--      moved to export_distribution_invoices (see 20260121_move_export_prefs_to_distribution.sql)
--
-- IMPORTANT: Run 20260121_move_export_prefs_to_distribution.sql BEFORE this migration
--            to ensure export preferences are migrated.

-- Drop RLS policy first
DROP POLICY IF EXISTS "ui_field_prefs_owner_scope" ON public.ui_field_prefs;

-- Drop trigger
DROP TRIGGER IF EXISTS "set_ui_field_prefs_updated_at" ON public.ui_field_prefs;

-- Drop the table
DROP TABLE IF EXISTS public.ui_field_prefs;
