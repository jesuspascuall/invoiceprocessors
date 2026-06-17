@echo off
REM Script to start all services required for local development
REM Requires: Redis, Python virtual environment

echo ====================================
echo  Invoice Processor - Dev Services
echo ====================================
echo.

REM Check whether Redis is running (Docker)
echo [1/3] Checking Redis...
docker exec redis-dev redis-cli ping >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Redis is not running
    echo.
    echo Options to start Redis:
    echo   1. Docker: docker start redis-dev
    echo   2. First time: docker run -d --name redis-dev -p 6380:6379 redis:latest
    echo.
    pause
    exit /b 1
)
echo [OK] Redis is running in Docker
echo.

REM Check virtual environment
echo [2/3] Checking virtual environment...
if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found in .venv
    echo Please run: python -m venv .venv
    echo.
    pause
    exit /b 1
)
echo [OK] Virtual environment found
echo.

REM Start services in new windows
echo [3/3] Starting services...
echo.

REM Celery Worker
echo Starting Celery Worker in a new window...
start "Celery Worker" cmd /k ".venv\Scripts\activate && cd webapp && celery -A make_celery.celery_app worker --loglevel=info -Q manual_queue,email_queue,celery --pool=solo"

REM Wait 2 seconds for Celery to start
timeout /t 2 /nobreak >nul

REM Flask App
echo Starting Flask App in a new window...
start "Flask App" cmd /k ".venv\Scripts\activate && cd webapp && python app.py"

echo.
echo ====================================
echo  Services started successfully
echo ====================================
echo.
echo Running services:
echo  - Redis:        redis://localhost:6380
echo  - Celery:       Worker with 3 queues (manual_queue, email_queue, celery)
echo  - Flask:        http://localhost:5000
echo.
echo To test email import:
echo  python scripts\test_email_import.py ^<processor_id^> ^<file.pdf^>
echo.
echo Press any key to close this window (the services will keep running)...
pause >nul
