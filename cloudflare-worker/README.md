# Cloudflare Email Worker - Setup Guide

## Overview

This Cloudflare Worker handles inbound email routing for the Invoice Processor app. It supports both:
- **Default format**: `invoices-{processor_id}@import.invoiceprocessors.com`
- **Custom addresses**: `custom-name@import.invoiceprocessors.com` (configured by users in the app)

## Prerequisites

1. Cloudflare account with Email Routing enabled
2. Domain configured with Cloudflare (for MX records)
3. Supabase project URL and anon key
4. Your Flask app's webhook URL

## Deployment Steps

### 1. Install Wrangler CLI (Cloudflare Workers CLI)

```bash
npm install -g wrangler
```

### 2. Login to Cloudflare

```bash
wrangler login
```

### 3. Configure Environment Variables

In Cloudflare Dashboard:
1. Go to **Workers & Pages** → Your worker → **Settings** → **Variables**
2. Add the following environment variables:

| Variable Name | Description | Example |
|--------------|-------------|---------|
| `EMAIL_WEBHOOK_URL` | Your app's webhook endpoint | `https://yourdomain.com/api/webhooks/email/inbound` |
| `EMAIL_WEBHOOK_SECRET` | HMAC secret (must match `.env`) | Generate with: `openssl rand -hex 32` |
| `SUPABASE_URL` | Your Supabase project URL | `https://xxxxx.supabase.co` |
| `SUPABASE_ANON_KEY` | Your Supabase anon key | `eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...` |

**IMPORTANT**: The `EMAIL_WEBHOOK_SECRET` must be identical to the value in your Flask app's `.env` file.

### 4. Deploy the Worker

From the `cloudflare-worker` directory:

```bash
wrangler deploy
```

This will:
- Package the worker code
- Deploy to Cloudflare's edge network
- Return a worker URL

### 5. Configure Email Routing

1. **Set up MX records** (if not already done):
   - Go to Cloudflare Dashboard → DNS
   - Add MX records:
     ```
     Type: MX, Name: @, Value: route1.mx.cloudflare.net, Priority: 10
     Type: MX, Name: @, Value: route2.mx.cloudflare.net, Priority: 20
     Type: MX, Name: @, Value: route3.mx.cloudflare.net, Priority: 30
     ```

2. **Configure Email Routing**:
   - Go to **Email Routing** → **Routes**
   - Click **Create address** or **Edit** catch-all
   - Select **Send to a Worker**
   - Choose your deployed worker
   - Save

## Testing

### Test with Default Format

Send an email to: `invoices-{your-processor-id}@import.invoiceprocessors.com`

### Test with Custom Address

1. In your app, go to: Mailbox → Integrations → Email Integration
2. Change the email address to something like: `test123`
3. The full address will be: `test123@import.invoiceprocessors.com`
4. Send an email to that address

### Verify in Cloudflare Logs

1. Go to **Workers & Pages** → Your worker → **Logs**
2. Click **Begin log stream**
3. Send a test email
4. Check for:
   - "Custom email format detected" or "Processor ID extracted from address format"
   - "Processor ID found via database lookup"
   - "Email forwarded successfully"

### Check Backend

1. Verify the email was received in your app's email history:
   - Navigate to: Mailbox → Integrations → Email Integration
   - Check the history table

2. Check Supabase:
   ```sql
   SELECT * FROM email_import_history
   ORDER BY created_at DESC
   LIMIT 5;
   ```

## Troubleshooting

### Error: "Invalid address format"

**Old worker version:**
- The old worker only accepts `invoices-{uuid}@...` format
- **Solution**: Deploy the updated worker with Supabase lookup support

### Error: "Email address not configured or disabled"

**Causes:**
- Custom email address not found in database
- Email integration is disabled for that processor

**Solutions:**
1. Verify the email address exists:
   ```sql
   SELECT * FROM processor_email_config
   WHERE email_address = 'youraddress@import.invoiceprocessors.com';
   ```
2. Enable the integration in the app UI

### Error: "Supabase lookup failed"

**Causes:**
- Incorrect `SUPABASE_URL` or `SUPABASE_ANON_KEY`
- Network issue between Cloudflare and Supabase

**Solutions:**
1. Verify environment variables in Cloudflare Dashboard
2. Test Supabase connection:
   ```bash
   curl "https://your-project.supabase.co/rest/v1/processor_email_config?select=processor_id&limit=1" \
     -H "apikey: YOUR_ANON_KEY"
   ```

### Error: "Invalid signature" (403)

**Causes:**
- `EMAIL_WEBHOOK_SECRET` mismatch between worker and Flask app

**Solutions:**
1. Verify the secret matches in both:
   - Cloudflare: Workers → Settings → Variables
   - Flask: `.env` file → `EMAIL_WEBHOOK_SECRET`
2. Ensure no extra spaces or newlines in the secret

## Updating the Worker

When you make changes to `email-handler.js`:

```bash
# From cloudflare-worker directory
wrangler deploy
```

Changes are deployed instantly to Cloudflare's edge network.

## Rollback

To revert to a previous version:

```bash
wrangler rollback
```

Or in Cloudflare Dashboard:
1. Go to **Workers & Pages** → Your worker → **Deployments**
2. Find the previous version
3. Click **Manage** → **Rollback to this deployment**

## Security Notes

- The worker validates HMAC signatures to prevent spoofing
- Only enabled configurations in Supabase will accept emails
- The anon key is safe to use (RLS policies protect sensitive data)
- Email content is forwarded over HTTPS only
- Attachments are size-limited to 32MB

## Performance

- The worker runs on Cloudflare's edge network (low latency)
- Database lookup adds ~50-100ms for custom addresses
- Default format (`invoices-{uuid}@...`) has no database overhead
- Worker is billed per request (see Cloudflare Workers pricing)

## Support

For issues or questions:
- Check Cloudflare Worker logs first
- Review Flask app logs: `/api/webhooks/email/inbound`
- Verify Supabase table: `processor_email_config`
