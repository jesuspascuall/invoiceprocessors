#!/usr/bin/env python
"""
Quick test to verify Celery task queuing works.
Run this AFTER starting the Celery worker.
"""
from app import create_app
from app.services.invoices import process_invoice_job

# Create Flask app (initializes Celery)
app = create_app()

# Get Celery instance
celery_app = app.extensions["celery"]

print("=" * 60)
print("Celery Task Queue Test")
print("=" * 60)
print(f"Broker URL: {celery_app.conf.broker_url}")
print(f"Result backend: {celery_app.conf.result_backend}")
print()

# Try to queue a dummy task
print("Attempting to inspect Celery connection...")
try:
    # Check if broker is reachable
    inspect = celery_app.control.inspect()
    active = inspect.active()

    if active is None:
        print("❌ ERROR: Cannot connect to broker or no workers running")
        print("   Make sure:")
        print("   1. Redis is running on port 6380")
        print("   2. Celery worker is running: celery -A make_celery.celery_app worker --loglevel=info")
    else:
        print(f"✅ Connected! Found {len(active)} worker(s)")
        for worker_name, tasks in active.items():
            print(f"   Worker: {worker_name}")
            print(f"   Active tasks: {len(tasks)}")

        # Check registered tasks
        registered = inspect.registered()
        if registered:
            print("\n✅ Registered tasks:")
            for worker_name, tasks in registered.items():
                if 'app.services.invoices.process_invoice_job' in tasks:
                    print(f"   ✅ process_invoice_job is registered on {worker_name}")
                else:
                    print(f"   ❌ process_invoice_job NOT found on {worker_name}")
                    print(f"   Available tasks: {tasks}")

except Exception as e:
    print(f"❌ ERROR: {e}")
    print(f"   Error type: {type(e).__name__}")
    import traceback
    traceback.print_exc()

print("=" * 60)
