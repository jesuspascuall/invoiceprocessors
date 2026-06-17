@echo off
REM Script para gestionar Redis en Docker para desarrollo

if "%1"=="" goto usage
if "%1"=="start" goto start
if "%1"=="stop" goto stop
if "%1"=="restart" goto restart
if "%1"=="status" goto status
if "%1"=="logs" goto logs
if "%1"=="install" goto install
if "%1"=="uninstall" goto uninstall
goto usage

:usage
echo ====================================
echo  Redis Docker Manager
echo ====================================
echo.
echo Uso: redis-docker.bat [comando]
echo.
echo Comandos disponibles:
echo   install    - Crear e iniciar contenedor Redis (primera vez)
echo   start      - Iniciar contenedor existente
echo   stop       - Detener contenedor
echo   restart    - Reiniciar contenedor
echo   status     - Ver estado del contenedor
echo   logs       - Ver logs de Redis
echo   uninstall  - Eliminar contenedor completamente
echo.
goto end

:install
echo Instalando Redis en Docker...
docker run -d --name redis-dev -p 6380:6379 redis:latest
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis instalado y corriendo en puerto 6380
    docker exec redis-dev redis-cli ping
) else (
    echo [ERROR] Fallo al instalar Redis
)
goto end

:start
echo Iniciando Redis...
docker start redis-dev
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis iniciado
    timeout /t 1 /nobreak >nul
    docker exec redis-dev redis-cli ping
) else (
    echo [ERROR] No se pudo iniciar Redis
    echo Intenta: redis-docker.bat install
)
goto end

:stop
echo Deteniendo Redis...
docker stop redis-dev
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis detenido
) else (
    echo [ERROR] No se pudo detener Redis
)
goto end

:restart
echo Reiniciando Redis...
docker restart redis-dev
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis reiniciado
    timeout /t 1 /nobreak >nul
    docker exec redis-dev redis-cli ping
) else (
    echo [ERROR] No se pudo reiniciar Redis
)
goto end

:status
echo Estado de Redis:
docker ps -a --filter name=redis-dev --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
echo.
echo Probando conexion...
docker exec redis-dev redis-cli ping 2>nul
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis esta respondiendo
) else (
    echo [X] Redis no esta respondiendo
)
goto end

:logs
echo Logs de Redis (ultimas 50 lineas):
echo ====================================
docker logs --tail 50 redis-dev
goto end

:uninstall
echo [ADVERTENCIA] Esto eliminara el contenedor Redis completamente
set /p confirm="Estas seguro? (s/n): "
if /i "%confirm%"=="s" (
    echo Eliminando Redis...
    docker rm -f redis-dev
    echo [OK] Redis eliminado
) else (
    echo Operacion cancelada
)
goto end

:end
