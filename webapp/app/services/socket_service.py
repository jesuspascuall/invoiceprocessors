from app.services.db import supabase_client
import logging

# Gestionar las comunicaciones en tiempo real entre el backend y el frontend utilizando la funcionalidad "Realtime" de Supabase.

logger = logging.getLogger(__name__)

def emit_status_update(user_id: str, batch_id: str | None, filename: str, status: str, message: str | None = None, details: dict | None = None):
    """
    Broadcasts a status update to the user's Supabase Realtime channel.
    Channel: 'processing_{user_id}'
    Event: 'status_update'
    """
    try:
        sb = supabase_client()
        channel_name = f"processing_{user_id}"
        
        payload = {
            "batch_id": batch_id,
            "filename": filename,
            "status": status, # queued, processing, complete, error
            "message": message,
            "details": details or {}
        }
        
        # In Supabase Python SDK, broadcast is slightly different depending on version.
        # Assuming standard usage:
        channel = sb.channel(channel_name)
        channel.broadcast({
            "event": "status_update",
            "payload": payload
        }).send()
        
    except Exception as e:
        logger.warning(f"Failed to emit status update: {e}")
