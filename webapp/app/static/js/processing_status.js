/**
 * processing_status.js
 * Listens for Supabase Realtime updates on 'processing_{userId}' channel.
 */
document.addEventListener('DOMContentLoaded', () => {
    const userId = window.currentUserId;
    if (!userId) {
        console.log("No userId found for processing status subscription.");
        return;
    }

    // Attempt to find existing Supabase client
    const sb = window.supabase || (window.supabaseClient);
    
    if (!sb) {
        console.warn("Supabase client not available. Realtime updates disabled.");
        return;
    }

    const channelName = `processing_${userId}`;
    console.log(`Subscribing to channel: ${channelName}`);

    sb.channel(channelName)
      .on('broadcast', { event: 'status_update' }, (payload) => {
          console.log('Status Update Received:', payload);
          // payload.payload contains: { batch_id, filename, status, message, details }
          handleStatusUpdate(payload.payload);
      })
      .subscribe((status) => {
          console.log(`Subscription status for ${channelName}:`, status);
      });
});

function handleStatusUpdate(data) {
    if (!data) return;
    
    // Dispatch a custom event so other components (React/Vue/Vanilla) can listen
    const event = new CustomEvent('invoice-status-update', { detail: data });
    window.dispatchEvent(event);
    
    // Fallback UI: Simple Toast if no other listener handles it (optional)
    // For now, we just log and dispatch.
    // If there is a specific UI element for "Processing...", we can update it here.
    const statusElement = document.getElementById('processing-status-indicator');
    if (statusElement) {
        statusElement.innerText = `Processing: ${data.filename} - ${data.message} (${data.status})`;
        statusElement.style.display = 'block';
        if (data.status === 'complete' || data.status === 'error') {
            setTimeout(() => {
                statusElement.style.display = 'none';
                if (data.status === 'complete') {
                    // Optional: Refresh list
                    if (window.refreshInvoiceList) window.refreshInvoiceList();
                    else window.location.reload(); // Simple reload on completion for now
                }
            }, 3000);
        }
    }
}
