-- Migration: Add custom_fields JSONB column to export_distribution tables
-- Date: 2026-01-21
-- Description: Allows storing custom field positions in exports alongside mandatory/default fields
--
-- The custom_fields column stores a JSONB object mapping field names to their positions:
-- Example: {"purchase_order": 23, "project_code": 24}
--
-- This enables users to include custom fields created in the Fields tab
-- when customizing export column order.

-- Add custom_fields column to export_distribution_invoices
-- For custom fields in groups: invoice, contact, totals, identity
ALTER TABLE public.export_distribution_invoices
ADD COLUMN IF NOT EXISTS custom_fields JSONB DEFAULT '{}'::jsonb;

-- Add custom_fields column to export_distribution_items
-- For custom fields in group: items
ALTER TABLE public.export_distribution_items
ADD COLUMN IF NOT EXISTS custom_fields JSONB DEFAULT '{}'::jsonb;

-- Add comments for documentation
COMMENT ON COLUMN public.export_distribution_invoices.custom_fields IS
'JSONB storing custom field positions for export. Keys are field names (prefixed with group), values are integer positions. Example: {"invoice_purchase_order": 23, "contact_department": 24}';

COMMENT ON COLUMN public.export_distribution_items.custom_fields IS
'JSONB storing custom item field positions for export. Keys are field names (prefixed with item_), values are integer positions. Example: {"item_sku": 10, "item_warehouse": 11}';

-- Create index for efficient JSONB queries (optional but recommended)
CREATE INDEX IF NOT EXISTS idx_export_dist_invoices_custom_fields
ON public.export_distribution_invoices USING GIN (custom_fields);

CREATE INDEX IF NOT EXISTS idx_export_dist_items_custom_fields
ON public.export_distribution_items USING GIN (custom_fields);
