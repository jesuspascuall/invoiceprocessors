-- Enable RLS for export_distribution_invoices
ALTER TABLE public.export_distribution_invoices ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can only access their own invoice export preferences" ON public.export_distribution_invoices;

CREATE POLICY "Users can only access their own invoice export preferences"
ON public.export_distribution_invoices
FOR ALL
USING (auth.uid() = owner_id);

-- Enable RLS for export_distribution_items
ALTER TABLE public.export_distribution_items ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can only access their own item export preferences" ON public.export_distribution_items;

CREATE POLICY "Users can only access their own item export preferences"
ON public.export_distribution_items
FOR ALL
USING (auth.uid() = owner_id);
