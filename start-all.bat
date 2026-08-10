@echo off
setlocal
echo ============================================
echo  Finance Report Assistant - System Startup
echo ============================================
echo.

REM Portable: project root = directory of this script (no hardcoded drive path)
set "ROOT=%~dp0"
cd /d "%ROOT%"

echo [1/7] Starting Docker infrastructure...
docker compose up -d
echo.

echo [2/7] Waiting for Redis (health check anchor)...
:wait_redis
timeout /t 1 >nul
docker exec finance-redis redis-cli ping >nul 2>&1
if errorlevel 1 goto wait_redis
echo Redis OK

echo [3/7] Waiting for Elasticsearch + Neo4j + Milvus...
:wait_services
timeout /t 2 >nul
curl -s http://localhost:9200 >nul 2>&1
if errorlevel 1 goto wait_services
curl -s http://localhost:7474 >nul 2>&1
if errorlevel 1 goto wait_services
curl -s http://localhost:9091/healthz >nul 2>&1
if errorlevel 1 goto wait_services
echo All storage services OK

echo [4/7] Loading GPU models (BGE-M3 + Reranker)...
call .\venv\Scripts\activate
python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('BAAI/bge-m3'); CrossEncoder('BAAI/bge-reranker-v2-m3'); print('GPU models loaded')"
echo.

echo [5/7] Starting Celery Workers...
REM /d sets the new window's working dir -> no nested quotes (safe even with spaces in path)
start "Celery-MinerU" /d "%ROOT%" cmd /k "venv\Scripts\activate && celery -A src.app:celery_app worker -Q celery --pool=solo -n worker1 --loglevel=INFO"
echo Celery Workers started
echo.

echo [6/7] Starting FastAPI...
start "FastAPI" /d "%ROOT%" cmd /k "venv\Scripts\activate && uvicorn src.app:fastapi_app --host 127.0.0.1 --port 8000"
timeout /t 3 >nul
echo.

echo [7/7] Starting Frontend (Vite)...
start "Frontend" /d "%ROOT%frontend" cmd /k "npm run dev"
timeout /t 3 >nul
echo.

echo Starting Nginx (optional, for production build serving)...
if not exist "%ROOT%conf\nginx.conf" goto nginx_skip
where nginx >nul 2>&1
if not errorlevel 1 (
    nginx
) else if exist "%SystemDrive%\nginx\nginx.exe" (
    "%SystemDrive%\nginx\nginx.exe"
) else (
    echo [SKIP] nginx not found in PATH or SystemDrive.
    goto nginx_done
)
echo Nginx started
goto nginx_done
:nginx_skip
echo [SKIP] no conf\nginx.conf in project. Dev mode does not need nginx. Vite proxies /api and /ws.
:nginx_done

echo.
echo ============================================
echo  All services started!
echo.
echo    Frontend:      http://127.0.0.1:5173
echo    FastAPI:       http://127.0.0.1:8000
echo    API Docs:      http://127.0.0.1:8000/docs
echo    Health Check:  http://127.0.0.1:8000/api/v1/admin/health
echo.
echo    Elasticsearch: http://localhost:9200
echo    Neo4j Browser: http://localhost:7474
echo    Milvus:        http://localhost:9091
echo    Redis:         localhost:6379
echo ============================================
pause
endlocal
