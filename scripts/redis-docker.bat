@echo off
REM Script to manage Redis in Docker for development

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
echo Usage: redis-docker.bat [command]
echo.
echo Available commands:
echo   install    - Create and start Redis container (first time)
echo   start      - Start existing container
echo   stop       - Stop container
echo   restart    - Restart container
echo   status     - View container status
echo   logs       - View Redis logs
echo   uninstall  - Remove container completely
echo.
goto end

:install
echo Installing Redis in Docker...
docker run -d --name redis-dev -p 6380:6379 redis:latest
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis installed and running on port 6380
    docker exec redis-dev redis-cli ping
) else (
    echo [ERROR] Failed to install Redis
)
goto end

:start
echo Starting Redis...
docker start redis-dev
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis started
    timeout /t 1 /nobreak >nul
    docker exec redis-dev redis-cli ping
) else (
    echo [ERROR] Could not start Redis
    echo Try: redis-docker.bat install
)
goto end

:stop
echo Stopping Redis...
docker stop redis-dev
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis stopped
) else (
    echo [ERROR] Could not stop Redis
)
goto end

:restart
echo Restarting Redis...
docker restart redis-dev
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis restarted
    timeout /t 1 /nobreak >nul
    docker exec redis-dev redis-cli ping
) else (
    echo [ERROR] Could not restart Redis
)
goto end

:status
echo Redis status:
docker ps -a --filter name=redis-dev --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
echo.
echo Testing connection...
docker exec redis-dev redis-cli ping 2>nul
if %ERRORLEVEL% EQU 0 (
    echo [OK] Redis is responding
) else (
    echo [X] Redis is not responding
)
goto end

:logs
echo Redis logs (last 50 lines):
echo ====================================
docker logs --tail 50 redis-dev
goto end

:uninstall
echo [WARNING] This will remove the Redis container completely
set /p confirm="Are you sure? (y/n): "
if /i "%confirm%"=="y" (
    echo Removing Redis...
    docker rm -f redis-dev
    echo [OK] Redis removed
) else (
    echo Operation cancelled
)
goto end

:end
