from flask import Blueprint, jsonify
from app.services.db import supabase_client

bp = Blueprint('health', __name__)

@bp.route('/health', methods=['GET'])
def health_check():
    """
    Liveness probe to monitor application health.
    Validates Supabase connectivity and reports service status.
    """
    try:
        supabase = supabase_client()
        supabase.table('processor_info').select('count').limit(1).execute()
        return jsonify({"status": "healthy"}), 200
    except Exception:
        return jsonify({"status": "unhealthy"}), 503
