import os

# Use the OS certificate store for TLS verification. On Windows, antivirus/proxy
# TLS inspection (e.g. AVG) re-signs HTTPS with a root CA that lives in the
# Windows store but not in certifi's bundle; without this, outbound HTTPS
# (Supabase, OpenAI, ...) fails with CERTIFICATE_VERIFY_FAILED. Harmless on
# Linux/production, where it simply uses the system trust store.
import truststore

truststore.inject_into_ssl()

from app import create_app

app = create_app()

if __name__ == "__main__":
    # Debug is opt-in via FLASK_DEBUG=1 so it is never enabled by accident.
    debug = os.getenv("FLASK_DEBUG", "").lower() in {"1", "true", "yes"}
    app.run(host="127.0.0.1", port=5000, debug=debug)
