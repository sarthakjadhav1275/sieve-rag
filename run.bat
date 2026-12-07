@echo off
echo ========================================
echo   SmartRAG - Starting Server
echo ========================================
echo.

cd /d "%~dp0"

:: Check if venv exists, create if not
if not exist ".venv" (
    echo Creating virtual environment...
    python -m venv .venv
    echo Virtual environment created.
)

:: Activate venv
call .venv\Scripts\activate.bat

:: Install dependencies if not already installed
pip show fastapi >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies...
    pip install -r requirements.txt
)

:: Initialize database if not exists
if not exist "data\smartrag.db" (
    echo Initializing database...
    python -m app.db
)

:: Create .env from .env.example if .env doesn't exist
if not exist ".env" (
    echo.
    echo WARNING: .env file not found!
    echo Please create .env from .env.example and add your ANTHROPIC_API_KEY.
    echo.
    copy .env.example .env
    echo Created .env from .env.example. Please edit it and add your API key.
    pause
    exit /b 1
)

:: Create data/uploads directory
if not exist "data\uploads" mkdir "data\uploads"

echo.
echo Starting SmartRAG server on http://localhost:8000
echo Press Ctrl+C to stop the server.
echo.
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

pause
