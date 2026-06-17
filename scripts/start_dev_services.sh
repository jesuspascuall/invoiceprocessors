#!/bin/bash
# Script to start all services required for local development
# Requires: Redis, Python virtual environment

echo "===================================="
echo " Invoice Processor - Dev Services"
echo "===================================="
echo ""

# Check whether Redis is running
echo "[1/3] Checking Redis..."
if ! redis-cli -p 6380 ping &> /dev/null; then
    echo "[ERROR] Redis is not running on port 6380"
    echo "Please start Redis with: redis-server --port 6380"
    echo ""
    exit 1
fi
echo "[OK] Redis is running"
echo ""

# Check virtual environment
echo "[2/3] Checking virtual environment..."
if [ ! -f "webapp/.venv/bin/activate" ]; then
    echo "[ERROR] Virtual environment not found in webapp/.venv"
    echo "Please run: cd webapp && python -m venv .venv"
    echo ""
    exit 1
fi
echo "[OK] Virtual environment found"
echo ""

# Start services
echo "[3/3] Starting services..."
echo ""

# Celery Worker in background
echo "Starting Celery Worker..."
cd webapp
source .venv/bin/activate
celery -A make_celery.celery_app worker --loglevel=info -Q manual_queue,email_queue,celery &
CELERY_PID=$!
cd ..

# Wait 2 seconds for Celery to start
sleep 2

# Flask App in background
echo "Starting Flask App..."
cd webapp
python app.py &
FLASK_PID=$!
cd ..

echo ""
echo "===================================="
echo " Services started successfully"
echo "===================================="
echo ""
echo "Running services:"
echo "  - Redis:        redis://localhost:6380"
echo "  - Celery:       Worker with 3 queues (manual_queue, email_queue, celery) [PID: $CELERY_PID]"
echo "  - Flask:        http://localhost:5000 [PID: $FLASK_PID]"
echo ""
echo "To test email import:"
echo "  python scripts/test_email_import.py <processor_id> <file.pdf>"
echo ""
echo "To stop the services:"
echo "  kill $CELERY_PID $FLASK_PID"
echo ""

# Save PIDs to a file for easy cleanup
echo "$CELERY_PID" > .dev_services.pid
echo "$FLASK_PID" >> .dev_services.pid

# Wait until the user terminates
trap "kill $CELERY_PID $FLASK_PID 2>/dev/null; rm -f .dev_services.pid; echo 'Services stopped'; exit" INT TERM

echo "Press Ctrl+C to stop all services..."
wait
