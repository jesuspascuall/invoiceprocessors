# InvoiceProcessors

Web application that automates **invoice data extraction and ERP export**. Users upload
(or email in) supplier invoices as PDFs; the app extracts structured data with LLMs,
lets users review/correct fields, detects duplicates and contacts, and exports the
results to spreadsheets or directly to ERP systems.

🌐 **Website / landing page:** <https://jesuspascuall.github.io/invoiceprocessors/>
(source in [`landingpage/`](landingpage/), auto-deployed to GitHub Pages on every push).

## Demo

<!-- Optional: drop a `demo.gif` in docs/screenshots/ and uncomment the line below to
     feature the full flow as an animation (you can then remove the 3-image table). -->
<!-- ![InvoiceProcessors demo](docs/screenshots/demo.gif) -->

| 1. Upload a PDF | 2. Review &amp; correct | 3. Export |
|:---:|:---:|:---:|
| ![Upload a supplier invoice PDF](docs/screenshots/01-upload.png) | ![Review and correct the extracted fields](docs/screenshots/02-review.png) | ![Export to a spreadsheet or ERP](docs/screenshots/03-export.png) |

> Screenshots live in [`docs/screenshots/`](docs/screenshots/) — see its
> [README](docs/screenshots/README.md) for what to capture.

## Features

- **AI invoice extraction** from PDFs using OpenAI and Google Gemini models.
- **Email import** *(restricted)*: invoices sent to a dedicated address are ingested via a
  Cloudflare email worker that forwards to a signed webhook.
- **Review & correction UI** with custom fields, contact matching and duplicate detection.
- **Exports**: spreadsheet export plus direct ERP integrations *(restricted)* with
  **Microsoft Dynamics 365 Business Central** and **Factusol (Delsol)**.
- **Billing** via Stripe (subscription plans and usage tracking).
- **Async processing** with Celery + Redis.

> **⚠️ Restricted features**: The **email routing / import** functionality and the **ERP
> integrations** (Factusol and Microsoft Dynamics) are only available to the owner of this
> repository and the **English Procesos** domain. They rely on infrastructure and domain
> configuration tied exclusively to English Procesos and cannot be used by third parties.

## Tech stack

- **Backend**: Python 3, Flask, Celery
- **Data / storage / auth**: Supabase (Postgres + Storage)
- **Queue / cache**: Redis
- **AI**: OpenAI, Google GenAI (Gemini)
- **Payments**: Stripe
- **Email**: Cloudflare Worker (`cloudflare-worker/`)
- **Frontend**: server-rendered templates + vanilla JS

## Project layout

```
webapp/             Flask application (blueprints, services, templates, tests)
  app/blueprints/   HTTP routes (mailbox, profile, stripe, auth, ...)
  app/services/     Business logic (invoices, exports, integrations, db access)
cloudflare-worker/  Inbound email handler that posts to the app webhook
landingpage/        Standalone marketing landing page
scripts/            Operational/dev helper scripts
supabase/           Database migrations
```

## Getting started

```bash
# 1. Clone and enter the project
cd webapp

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp ../.env.example ../.env      # then fill in your own values

# 5. Start Redis (e.g. via Docker) and run the app
flask --app app run
# In a second terminal, start the Celery worker:
celery -A make_celery.celery_app worker --loglevel=info
```

### Database (Supabase)

You must **create your own Supabase project** and provision the schema before the app
will work. Create an empty project at [supabase.com](https://supabase.com), then open
**SQL Editor → New query**, paste the full contents of
[`supabase/CONSOLIDATED_SETUP.sql`](supabase/CONSOLIDATED_SETUP.sql) and click **Run**.
This builds all tables, indexes, functions, triggers, RLS policies, the `invoices`
storage bucket and the seed data. Then copy your `Project URL`, `service_role` and
`anon` keys into the `.env` file. See
[`supabase/SETUP_INSTRUCTIONS.md`](supabase/SETUP_INSTRUCTIONS.md) for the full guide.

See [`.env.example`](.env.example) for all required configuration variables
(Supabase, OpenAI, Google, Stripe, Redis and the optional ERP integrations).

## License

Released under the [MIT License](LICENSE).
