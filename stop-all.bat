@echo off
setlocal
echo Stopping all services...

REM Portable: project root = directory of this script (no hardcoded drive path)
set "ROOT=%~dp0"

echo [1/5] Stopping Frontend (Vite dev servers)...
taskkill /f /im node.exe 2>nul

echo [2/5] Stopping FastAPI...
taskkill /f /im uvicorn.exe 2>nul

echo [3/5] Stopping Celery Workers...
taskkill /f /im celery.exe 2>nul

echo [4/5] Stopping Nginx (if running)...
taskkill /f /im nginx.exe 2>nul

echo [5/5] Stopping Docker infrastructure...
cd /d "%ROOT%"
docker compose stop

echo.
echo All services stopped.
pause
endlocal
