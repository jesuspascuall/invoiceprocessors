import argparse
import hashlib
import hmac
import os
import time
import requests
import sys
from datetime import datetime
from pathlib import Path

# Cargar variables de entorno desde webapp/.env
try:
    from dotenv import load_dotenv
    # Buscar .env en el directorio webapp
    env_path = Path(__file__).parent.parent / "webapp" / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        print(f"✓ Loaded .env from: {env_path}")
    else:
        print(f"⚠ Warning: .env not found at {env_path}")
except ImportError:
    print("⚠ Warning: python-dotenv not installed, using default secret")

def generate_signature(secret, timestamp, processor_id, sender):
    """
    Generates the HMAC-SHA256 signature required by the webhook.
    Payload format: timestamp:processor_id:from
    """
    message = f"{timestamp}:{processor_id}:{sender}"
    mac = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256)
    return mac.hexdigest()

def send_test_email(processor_id, file_path, sender="test@example.com", url="http://localhost:5000/api/webhooks/email/inbound", secret=None):
    # 1. Determine Secret
    if not secret:
        # Default fallback matches the code in integrations.py
        # You can set EMAIL_WEBHOOK_SECRET in your .env file
        secret = os.getenv("EMAIL_WEBHOOK_SECRET", "change-me-in-prod")
        print(f"🔑 Using secret: '{secret}' (from env or default)")

    # 2. Validate File
    if not os.path.exists(file_path):
        print(f"❌ Error: File not found at {file_path}")
        return False

    # 3. Prepare Payload
    timestamp = str(int(time.time()))
    signature = generate_signature(secret, timestamp, processor_id, sender)

    headers = {
        "X-Email-Signature": signature,
        "X-Email-Timestamp": timestamp
    }

    # Data matching what Cloudflare Worker sends
    data = {
        "processor_id": processor_id,
        "from": sender,
        "subject": f"Test Invoice Import {timestamp}",
        "received_at": datetime.now().isoformat()
    }

    print(f"📤 Sending request to {url}...")
    print(f"   Processor ID: {processor_id}")
    print(f"   Sender: {sender}")
    print(f"   File: {os.path.basename(file_path)}")

    try:
        with open(file_path, "rb") as f:
            files = {
                "file": (os.path.basename(file_path), f, "application/pdf")
            }
            response = requests.post(url, headers=headers, data=data, files=files)
        
        print(f"📥 Status Code: {response.status_code}")
        
        try:
            json_resp = response.json()
            print(f"   Response: {json_resp}")
            if response.status_code == 200:
                print("\n✅ Success! The invoice has been accepted by the webhook.")
            else:
                print(f"\n❌ Failed: {json_resp.get('error', 'Unknown error')}")
        except:
            print(f"   Response Text: {response.text}")
            
        return response.status_code == 200

    except Exception as e:
        print(f"❌ Request failed: {e}")
        return False

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test Email Import Webhook locally")
    parser.add_argument("processor_id", help="UUID of the processor")
    parser.add_argument("file_path", help="Path to the invoice file (PDF/Image)")
    parser.add_argument("--url", default="http://localhost:5000/api/webhooks/email/inbound", help="Webhook URL (default: localhost:5000)")
    parser.add_argument("--sender", default="test@example.com", help="Sender email address")
    parser.add_argument("--secret", help="Webhook secret (overrides env var)")

    args = parser.parse_args()
    
    send_test_email(args.processor_id, args.file_path, args.sender, args.url, args.secret)
