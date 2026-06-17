/**
 * Cloudflare Worker for Inbound Email Processing
 * For 'Invoice Processor' App
 *
 * Instructions:
 * 1. Create a Worker in Cloudflare Dashboard.
 * 2. Add environment variables in Settings > Variables:
 *    - EMAIL_WEBHOOK_URL: Your webhook endpoint
 *    - EMAIL_WEBHOOK_SECRET: Shared HMAC secret
 *    - SUPABASE_URL: Your Supabase project URL
 *    - SUPABASE_ANON_KEY: Your Supabase anon key
 * 3. Configure Email Routing to send to this Worker.
 */

import PostalMime from 'postal-mime';

/**
 * Calculate HMAC-SHA256 signature
 * @param {string} secret - The shared secret
 * @param {string} message - The message to sign
 * @returns {Promise<string>} - Hex-encoded signature
 */
async function calculateHMAC(secret, message) {
    const encoder = new TextEncoder();
    const keyData = encoder.encode(secret);
    const messageData = encoder.encode(message);

    // Import the secret as a CryptoKey
    const key = await crypto.subtle.importKey(
        'raw',
        keyData,
        { name: 'HMAC', hash: 'SHA-256' },
        false,
        ['sign']
    );

    // Sign the message
    const signature = await crypto.subtle.sign('HMAC', key, messageData);

    // Convert to hex string
    return Array.from(new Uint8Array(signature))
        .map(b => b.toString(16).padStart(2, '0'))
        .join('');
}

/**
 * Lookup processor ID by email address from Supabase
 * @param {string} emailAddress - The email address to lookup
 * @param {string} supabaseUrl - Supabase project URL
 * @param {string} supabaseKey - Supabase anon key
 * @returns {Promise<string|null>} - Processor ID or null if not found
 */
async function lookupProcessorByEmail(emailAddress, supabaseUrl, supabaseKey) {
    try {
        const url = `${supabaseUrl}/rest/v1/processor_email_config?email_address=eq.${encodeURIComponent(emailAddress)}&enabled=eq.true&select=processor_id`;

        const response = await fetch(url, {
            method: 'GET',
            headers: {
                'apikey': supabaseKey,
                'Authorization': `Bearer ${supabaseKey}`,
                'Content-Type': 'application/json'
            }
        });

        if (!response.ok) {
            console.error(`Supabase lookup failed: ${response.status}`);
            return null;
        }

        const data = await response.json();

        if (data && data.length > 0) {
            return data[0].processor_id;
        }

        return null;
    } catch (error) {
        console.error(`Error looking up processor: ${error.message}`);
        return null;
    }
}

export default {
    async email(message, env, ctx) {
        const webhookUrl = env.EMAIL_WEBHOOK_URL || "https://your-app.com/api/webhooks/email/inbound";
        const secret = env.EMAIL_WEBHOOK_SECRET || "change-me-in-prod";
        const supabaseUrl = env.SUPABASE_URL;
        const supabaseKey = env.SUPABASE_ANON_KEY;

        try {
            // 1. Parse Email Metadata
            const subject = message.headers.get("subject") || "(No Subject)";
            const from = message.from;
            const to = message.to; // e.g. invoices-PROCID@domain.com or custom@domain.com

            // Extract Processor ID from 'to' address
            // Try two methods:
            // Method 1: Extract from default format invoices-<uuid>@...
            let processorId = null;
            const match = to.match(/invoices-([a-f0-9\-]+)@/i);

            if (match) {
                // Default format matched
                processorId = match[1];
                console.log(`Processor ID extracted from address format: ${processorId}`);
            } else if (supabaseUrl && supabaseKey) {
                // Method 2: Lookup custom email address in Supabase
                console.log(`Custom email format detected: ${to}. Looking up in database...`);
                processorId = await lookupProcessorByEmail(to, supabaseUrl, supabaseKey);

                if (processorId) {
                    console.log(`Processor ID found via database lookup: ${processorId}`);
                } else {
                    console.log(`No active configuration found for address: ${to}`);
                    message.setReject("Email address not configured or disabled");
                    return;
                }
            } else {
                // No Supabase credentials configured and non-standard format
                console.log(`Invalid address format and no database lookup available: ${to}`);
                message.setReject("Invalid address format");
                return;
            }

            // 2. Parse the email using postal-mime
            const rawArrayBuffer = await new Response(message.raw).arrayBuffer();
            const parser = new PostalMime();
            const email = await parser.parse(rawArrayBuffer);

            // 3. Check for attachments
            const attachments = email.attachments || [];

            if (attachments.length === 0) {
                console.log(`No attachments found in email from ${from}`);
                // You can decide whether to accept or reject emails without attachments
                // For now, we'll accept but not forward to webhook
                return;
            }

            // 4. Prepare FormData with metadata
            const formData = new FormData();
            formData.append("processor_id", processorId);
            formData.append("from", from);
            formData.append("subject", subject);
            formData.append("received_at", new Date().toISOString());

            // 5. Add attachments to FormData
            // Only forward PDF, images, and XML files (matching backend's ALLOWED_EXTENSIONS)
            const allowedExtensions = ['pdf', 'xml', 'jpg', 'jpeg', 'png', 'tif', 'tiff'];
            let attachmentCount = 0;

            for (const attachment of attachments) {
                const filename = attachment.filename || `attachment_${attachmentCount}`;
                const extension = filename.split('.').pop()?.toLowerCase();

                // Check if extension is allowed
                if (extension && allowedExtensions.includes(extension)) {
                    // Create a Blob from the attachment content
                    const blob = new Blob([attachment.content], {
                        type: attachment.mimeType || 'application/octet-stream'
                    });

                    formData.append(`attachment_${attachmentCount}`, blob, filename);
                    attachmentCount++;
                } else {
                    console.log(`Skipping attachment ${filename} - unsupported extension: ${extension}`);
                }
            }

            if (attachmentCount === 0) {
                console.log(`No valid attachments (PDF/images) found in email from ${from}`);
                // Accept the email but don't forward
                return;
            }

            // 6. Calculate HMAC signature
            // Message format: timestamp:processor_id:from
            const timestamp = Date.now().toString();
            const signatureMessage = `${timestamp}:${processorId}:${from}`;
            const signature = await calculateHMAC(secret, signatureMessage);

            // 7. Send to webhook
            const headers = {
                "X-Email-Signature": signature,
                "X-Email-Timestamp": timestamp
            };

            const response = await fetch(webhookUrl, {
                method: "POST",
                headers: headers,
                body: formData
            });

            if (!response.ok) {
                const errorText = await response.text();
                console.error(`Webhook failed: ${response.status} ${errorText}`);
                message.setReject("Internal processing error");
                return;
            }

            console.log(`Email forwarded successfully: ${attachmentCount} attachments from ${from}`);

        } catch (e) {
            console.error(`Error processing email: ${e.message}`);
            console.error(e.stack);
            message.setReject("System Error");
        }
    }
}
