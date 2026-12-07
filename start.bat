@echo off
setlocal enabledelayedexpansion

echo ===================================================
echo Starting Simple RAG System
echo ===================================================

:: 1. Verify/Start PostgreSQL Service
echo Checking PostgreSQL status...
sc query "postgresql-x64-18" | findstr "RUNNING" >nul
if not "%errorlevel%"=="0" (
    echo PostgreSQL service is not running. Attempting to start...
    net start "postgresql-x64-18" >nul 2>&1
    if not "!errorlevel!"=="0" (
        echo [ERROR] Failed to start PostgreSQL service. Please run this script as Administrator, or start the service manually.
        pause
        exit /b 1
    )
    echo PostgreSQL service started successfully.
) else (
    echo PostgreSQL service is already running.
)

:: 2. Verify LM Studio Local Server
echo Checking LM Studio server...
curl.exe -s -o NUL -w "%%{http_code}" http://localhost:1234/v1/models > temp_http_code.txt
set /p HTTP_CODE=<temp_http_code.txt
del temp_http_code.txt

if not "%HTTP_CODE%"=="200" (
    echo LM Studio server is not responding on http://localhost:1234/v1
    echo Attempting to start LM Studio local server via CLI...
    
    where lms >nul 2>&1
    if not "!errorlevel!"=="0" (
        echo [ERROR] LM Studio CLI lms not found.
        echo Please open LM Studio manually, enable the local server at http://localhost:1234, and load your embedding and chat models.
        pause
        exit /b 1
    ) else (
        :: Start lms server in background and get PID
        powershell -Command "$p = Start-Process lms -ArgumentList 'server start' -PassThru -NoNewWindow; $p.Id | Out-File -Encoding ascii .rag_pids"
        echo LM Studio server started. Waiting 5 seconds for initialization...
        timeout /t 5 >nul
    )
) else (
    echo LM Studio server is running and reachable.
)

:: 3 & 4. Initialize Database and Schemas
echo Setting up database and running idempotent schema setup...
python db.py
if not "%errorlevel%"=="0" (
    echo [ERROR] Failed to initialize PostgreSQL database/schemas.
    pause
    exit /b 1
)

echo Database schema is up to date.

:: 5. Launch Streamlit UI
echo Starting Streamlit UI...
powershell -Command "$p = Start-Process python -ArgumentList '-m streamlit run app.py' -PassThru; $p.Id | Out-File -Append -Encoding ascii .rag_pids"
echo UI launch triggered. It should open in your default browser.

echo Startup completed successfully.
timeout /t 3 >nul
exit /b 0
