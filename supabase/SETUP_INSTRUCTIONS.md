# Supabase setup — InvoiceProcessors

`CONSOLIDATED_SETUP.sql` rebuilds the **entire** database an empty Supabase
project needs to run this app: tables, indexes, foreign keys, functions,
triggers, Row Level Security policies + grants, the Dynamics/Factusol
integration tables, the Stripe idempotency table, the `invoices` storage
bucket, and the seed `subscription_plans` rows.

It is the concatenation, in order, of every file in `migrations/` plus a
final seed/storage section.

## Steps

1. Create a new project at https://supabase.com (or use an empty one).
2. Open **SQL Editor → New query**.
3. Paste the full contents of [`CONSOLIDATED_SETUP.sql`](CONSOLIDATED_SETUP.sql)
   and click **Run**. It is safe to re-run (objects use
   `if not exists` / `on conflict do nothing` where practical).
4. Confirm in **Table Editor** that the tables exist and the shield icon
   (RLS) is on, and in **Storage** that the `invoices` bucket exists.
5. Get your keys from **Project Settings → API**:
   - `Project URL`           → `SUPABASE_URL`
   - `service_role` secret   → `SUPABASE_API_KEY`  (backend; bypasses RLS)
   - `anon` public key       → `SUPABASE_ANON_KEY` (frontend + email worker)
6. Enable an auth provider under **Authentication → Providers** (Email,
   Google, …). A `profiles` row is created automatically on sign-up via the
   `handle_new_user` trigger.

## Things to adjust before going live

- **`subscription_plans` seed** (end of the script): the `Free` plan UUID
  `b882d235-…` is referenced by the `profiles` default and **must stay**.
  Edit `invoices_per_month`/`price` to taste and fill `stripe_price_id`
  for the paid plans (or delete the Pro/Business example rows).
- The script now includes a security-hardening step
  (`20260617000000_security_hardening.sql`): anon can only read the columns
  of `processor_email_config` the email worker needs (no `webhook_secret`
  leak), the over-broad `invoices` Storage policies are removed (storage is
  accessed only by the backend via the service-role key), and users can no
  longer insert payment rows. No action needed; just be aware these differ
  from the original live-project policies.
- `pg_cron` is intentionally **not** created (scheduling is done by Celery).
  Re-enable it from **Database → Extensions** only if you add SQL cron jobs.

## Regenerating this file

If you add new files under `migrations/`, re-create the consolidated script
by concatenating them in chronological order followed by the seed/storage
block at the end of the current file.
