# Development Scripts

This directory contains convenience scripts to spin up the local development
environment. **They are not required for the application to work**, they only
make it easier to start the services (Redis, Celery, Flask) locally.

## Quick Start of Services

### Windows
```bash
.\scripts\start_dev_services.bat
```

### Linux/Mac
```bash
chmod +x scripts/start_dev_services.sh
./scripts/start_dev_services.sh
```

This script:
- ✅ Checks that Redis is running
- ✅ Checks the virtual environment
- ✅ Starts the Celery Worker with all configured queues
- ✅ Starts the Flask App

## Available Scripts

### `start_dev_services.bat / .sh`
Starts all services required for local development:
- Celery Worker (with queues: manual_queue, email_queue, celery)
- Flask Application (port 5000)

**Prerequisites**:
- Redis running (see `redis-docker.bat` below, options):
  - **Docker** (recommended): `docker run -d --name redis-dev -p 6380:6379 redis:latest`
  - Native: `redis-server --port 6380`
- Virtual environment created at the project root (`.venv`)

### `redis-docker.bat` (Windows)
Manages the development Redis container in Docker.

**Usage**:
```bash
.\scripts\redis-docker.bat [command]
```

**Available commands**:
- `install`   - Create and start Redis container (first time)
- `start`     - Start existing container
- `stop`      - Stop container
- `restart`   - Restart container
- `status`    - View container status
- `logs`      - View Redis logs
- `uninstall` - Remove container completely

## Local Startup Flow

1. **Start Redis**:

   **Option A - Docker (recommended)**:
   ```bash
   # First time
   .\scripts\redis-docker.bat install

   # Later days (if the container already exists)
   .\scripts\redis-docker.bat start

   # Verify
   .\scripts\redis-docker.bat status
   ```

   **Option B - Native**:
   ```bash
   redis-server --port 6380
   ```

2. **Start services** (Celery + Flask):
   ```bash
   # Windows
   .\scripts\start_dev_services.bat

   # Linux/Mac
   ./scripts/start_dev_services.sh
   ```

## Troubleshooting

### Redis won't connect
```bash
# Check that Redis is running (Docker)
docker exec redis-dev redis-cli ping
# Should return: PONG

# If it's not running (Docker):
.\scripts\redis-docker.bat start

# Or create a new container:
.\scripts\redis-docker.bat install

# Check logs:
.\scripts\redis-docker.bat logs
```

### Celery doesn't process tasks
```bash
# Check queues in Redis
redis-cli -p 6380
> KEYS *
> LLEN manual_queue
> LLEN email_queue
```

### Worker won't start

**Error: AttributeError: Can't get local object 'celery_init_app.<locals>.FlaskTask'**

This is a known Celery issue on Windows. Solution: use `--pool=solo`

```bash
# Check that you are in the correct directory
cd webapp

# Activate virtual environment
.venv\Scripts\activate  # Windows
source .venv/bin/activate  # Linux/Mac

# Start manually with debug
# Windows (MUST use --pool=solo)
celery -A make_celery.celery_app worker --loglevel=debug -Q manual_queue,email_queue,celery --pool=solo

# Linux/Mac (can use the default pool)
celery -A make_celery.celery_app worker --loglevel=debug -Q manual_queue,email_queue,celery
```

**Note about Windows**: The `solo` pool processes tasks one at a time (single worker). For local development this is more than enough. On production Linux you can use `prefork` (multiple workers) without issues.
