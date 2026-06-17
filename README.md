# InvoiceProcessors

Web application that automates **invoice data extraction and ERP export**. Users upload
(or email in) supplier invoices as PDFs; the app extracts structured data with LLMs,
lets users review/correct fields, detects duplicates and contacts, and exports the
results to spreadsheets or directly to ERP systems.

## Features

- **AI invoice extraction** from PDFs using OpenAI and Google Gemini models.
- **Email import**: invoices sent to a dedicated address are ingested via a Cloudflare
  email worker that forwards to a signed webhook.
- **Review & correction UI** with custom fields, contact matching and duplicate detection.
- **Exports**: spreadsheet export plus direct integrations with
  **Microsoft Dynamics 365 Business Central** and **Factusol (Delsol)**.
- **Billing** via Stripe (subscription plans and usage tracking).
- **Async processing** with Celery + Redis.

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

See [`.env.example`](.env.example) for all required configuration variables
(Supabase, OpenAI, Google, Stripe, Redis and the optional ERP integrations).

## License

Released under the [MIT License](LICENSE).
