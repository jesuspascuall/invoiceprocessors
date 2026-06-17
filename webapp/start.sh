#!/bin/bash
# Railway startup script
# Use SERVICE_TYPE environment variable to determine which process to run

set -e

if [ "$SERVICE_TYPE" = "worker" ]; then
    echo "Starting Celery worker with gevent pool..."
    # Use gevent pool for async I/O operations (Gemini, Supabase, etc.)
    exec celery -A make_celery.celery_app worker \
        -Q manual_queue,email_queue,celery \
        --pool=gevent \
        --concurrency=${CELERY_CONCURRENCY:-10} \
        --loglevel=info
elif [ "$SERVICE_TYPE" = "web" ] || [ -z "$SERVICE_TYPE" ]; then
    echo "Starting web server..."
    # Default to 1 worker if REDIS_URL not configured (safe for in-memory sessions)
    # Increase with WEB_CONCURRENCY when Redis is available
    exec gunicorn wsgi:app \
        --bind 0.0.0.0:${PORT:-8080} \
        --workers ${WEB_CONCURRENCY:-1} \
        --threads 4 \
        --timeout 180 \
        --worker-class gthread \
        --max-requests 1000 \
        --max-requests-jitter 50
else
    echo "ERROR: Unknown SERVICE_TYPE: $SERVICE_TYPE"
    echo "Valid values: 'web' or 'worker'"
    exit 1
fi
