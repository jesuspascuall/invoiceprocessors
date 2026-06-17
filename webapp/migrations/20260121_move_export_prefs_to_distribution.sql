-- Migration: Move export preferences from ui_field_prefs to export_distribution_invoices
-- Date: 2026-01-21
-- Description:
--   - Adds show_invoice_items_group and repeat_invoice_data columns to export_distribution_invoices
--   - Migrates existing data from ui_field_prefs
--   - ui_field_prefs table can be dropped after this migration (done separately)
--
-- These columns control export behavior:
--   - show_invoice_items_group: Whether to include item fields in the export
--   - repeat_invoice_data: Whether to repeat invoice-level data in each item row

-- Step 1: Add columns to export_distribution_invoices
ALTER TABLE public.export_distribution_invoices
ADD COLUMN IF NOT EXISTS show_invoice_items_group BOOLEAN DEFAULT true;

ALTER TABLE public.export_distribution_invoices
ADD COLUMN IF NOT EXISTS repeat_invoice_data BOOLEAN DEFAULT true;

-- Step 2: Migrate existing data from ui_field_prefs (if any)
-- This updates export_distribution_invoices rows that have matching ui_field_prefs entries
UPDATE public.export_distribution_invoices edi
SET
    show_invoice_items_group = COALESCE(ufp.show_invoice_items_group, true),
    repeat_invoice_data = COALESCE(ufp.repeat_invoice_data, true)
FROM public.ui_field_prefs ufp
WHERE edi.owner_id = ufp.owner_id
  AND edi.processor_id = ufp.processor_id;

-- Step 3: For processors that have ui_field_prefs but no export_distribution_invoices row,
-- insert new rows with the preferences
INSERT INTO public.export_distribution_invoices (owner_id, processor_id, show_invoice_items_group, repeat_invoice_data)
SELECT
    ufp.owner_id,
    ufp.processor_id,
    COALESCE(ufp.show_invoice_items_group, true),
    COALESCE(ufp.repeat_invoice_data, true)
FROM public.ui_field_prefs ufp
WHERE NOT EXISTS (
    SELECT 1 FROM public.export_distribution_invoices edi
    WHERE edi.owner_id = ufp.owner_id AND edi.processor_id = ufp.processor_id
);

-- Add comments for documentation
COMMENT ON COLUMN public.export_distribution_invoices.show_invoice_items_group IS
'Whether to include invoice item fields in the export. Default true.';

COMMENT ON COLUMN public.export_distribution_invoices.repeat_invoice_data IS
'Whether to repeat invoice-level data (number, date, contact, totals) in each item row. Default true.';
