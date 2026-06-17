-- Create export_distribution_invoices table
CREATE TABLE IF NOT EXISTS public.export_distribution_invoices (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    owner_id uuid,
    processor_id uuid,
    updated_at timestamp with time zone DEFAULT now(),
    invoice_number integer,
    type_invoice integer,
    issue_date integer,
    due_date integer,
    language integer,
    doc_name integer,
    payment_method integer,
    currency integer,
    gross_worth integer,
    net_worth integer,
    total_vat integer,
    identity_name integer,
    identity_tax_id integer,
    contact_name integer,
    contact_tax_id integer,
    contact_full_address integer,
    contact_address integer,
    contact_city integer,
    contact_postal_code integer,
    contact_province integer,
    contact_country integer,
    contact_number integer,
    contact_email integer,
    UNIQUE(owner_id, processor_id)
);

-- Create export_distribution_items table
CREATE TABLE IF NOT EXISTS public.export_distribution_items (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    owner_id uuid,
    processor_id uuid,
    updated_at timestamp with time zone DEFAULT now(),
    item_description integer,
    item_quantity integer,
    item_unit_price integer,
    item_total_price integer,
    item_tax_rate integer,
    item_tax_amount integer,
    item_discount_rate integer,
    item_gross_total integer,
    item_line_number integer,
    UNIQUE(owner_id, processor_id)
);

-- Migrate data from export_distribution to export_distribution_invoices
INSERT INTO public.export_distribution_invoices (
    owner_id, processor_id, updated_at,
    invoice_number, type_invoice, issue_date, due_date, language, doc_name,
    payment_method, currency, gross_worth, net_worth, total_vat,
    identity_name, identity_tax_id,
    contact_name, contact_tax_id, contact_full_address, contact_address,
    contact_city, contact_postal_code, contact_province, contact_country,
    contact_number, contact_email
)
SELECT 
    owner_id::uuid, processor_id::uuid, updated_at,
    invoice_number, type_invoice, issue_date, due_date, language, doc_name,
    payment_method, currency, gross_worth, net_worth, total_vat,
    identity_name, identity_tax_id,
    contact_name, contact_tax_id, contact_full_address, contact_address,
    contact_city, contact_postal_code, contact_province, contact_country,
    contact_number, contact_email
FROM public.export_distribution
ON CONFLICT (owner_id, processor_id) DO NOTHING;

-- Migrate data from export_distribution to export_distribution_items
INSERT INTO public.export_distribution_items (
    owner_id, processor_id, updated_at,
    item_description, item_quantity, item_unit_price, item_total_price,
    item_tax_rate, item_tax_amount, item_discount_rate, item_gross_total,
    item_line_number
)
SELECT 
    owner_id::uuid, processor_id::uuid, updated_at,
    item_description, item_quantity, item_unit_price, item_total_price,
    item_tax_rate, item_tax_amount, item_discount_rate, item_gross_total,
    item_line_number
FROM public.export_distribution
ON CONFLICT (owner_id, processor_id) DO NOTHING;
