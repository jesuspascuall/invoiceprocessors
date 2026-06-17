"""
Celery worker entrypoint.
This module creates the Flask app and exposes the Celery instance for the worker.
"""

# Use the OS certificate store for TLS verification (see app.py for rationale).
import truststore

truststore.inject_into_ssl()

from app import create_app

# Create Flask app (this also initializes Celery via celery_init_app)
flask_app = create_app()

# Get the Celery instance from Flask extensions
celery_app = flask_app.extensions["celery"]
