@echo off
echo ========================================
echo   SmartRAG - Quick Test
echo ========================================
echo.

cd /d "%~dp0"

:: Activate venv
if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) else (
    echo No venv found. Using system Python.
)

:: Initialize database if not exists
if not exist "data\smartrag.db" (
    echo Initializing database...
    python -m app.db
)

:: Create .env if not exists
if not exist ".env" (
    copy .env.example .env
    echo Created .env from .env.example. Please add your ANTHROPIC_API_KEY.
)

echo.
echo Starting SmartRAG server in background...
start /b uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

:: Wait for server to start
timeout /t 5 /nobreak >nul

echo.
echo Testing health endpoint...
curl -s http://localhost:8000/health
echo.
echo.

echo Testing collection creation...
curl -s -X POST http://localhost:8000/collections -d "collection_id=c1"
echo.
echo.

echo ========================================
echo   Server is running on http://localhost:8000
echo   Open http://localhost:8000/docs for API docs
echo   Press any key to stop the server
echo ========================================
pause

:: Kill the background server
taskkill /f /im uvicorn.exe >nul 2>&1
taskkill /f /im python.exe /fi "WINDOWTITLE eq uvicorn*" >nul 2>&1
