@echo off
REM Script para iniciar todos los servicios necesarios para desarrollo local
REM Requiere: Redis, Python virtual environment

echo ====================================
echo  Invoice Processor - Dev Services
echo ====================================
echo.

REM Verificar si Redis está corriendo (Docker)
echo [1/3] Verificando Redis...
docker exec redis-dev redis-cli ping >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Redis no esta corriendo
    echo.
    echo Opciones para iniciar Redis:
    echo   1. Docker: docker start redis-dev
    echo   2. Primera vez: docker run -d --name redis-dev -p 6380:6379 redis:latest
    echo.
    pause
    exit /b 1
)
echo [OK] Redis esta corriendo en Docker
echo.

REM Verificar entorno virtual
echo [2/3] Verificando entorno virtual...
if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Entorno virtual no encontrado en .venv
    echo Por favor ejecuta: python -m venv .venv
    echo.
    pause
    exit /b 1
)
echo [OK] Entorno virtual encontrado
echo.

REM Iniciar servicios en nuevas ventanas
echo [3/3] Iniciando servicios...
echo.

REM Celery Worker
echo Iniciando Celery Worker en nueva ventana...
start "Celery Worker" cmd /k ".venv\Scripts\activate && cd webapp && celery -A make_celery.celery_app worker --loglevel=info -Q manual_queue,email_queue,celery --pool=solo"

REM Esperar 2 segundos para que Celery se inicie
timeout /t 2 /nobreak >nul

REM Flask App
echo Iniciando Flask App en nueva ventana...
start "Flask App" cmd /k ".venv\Scripts\activate && cd webapp && python app.py"

echo.
echo ====================================
echo  Servicios iniciados correctamente
echo ====================================
echo.
echo Servicios corriendo:
echo  - Redis:        redis://localhost:6380
echo  - Celery:       Worker con 3 colas (manual_queue, email_queue, celery)
echo  - Flask:        http://localhost:5000
echo.
echo Para testear email import:
echo  python scripts\test_email_import.py ^<processor_id^> ^<archivo.pdf^>
echo.
echo Presiona cualquier tecla para cerrar esta ventana (los servicios seguiran corriendo)...
pause >nul
