@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ===================================================
echo Starting the RAG app
echo ===================================================

:: 0. Python environment: always use the project's venv, not the system Python
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Create it first:
    echo         python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
set "PY=%~dp0.venv\Scripts\python.exe"
echo Using Python from .venv

:: 1. Configuration checks (warnings only)
if not exist ".env" (
    echo [WARNING] .env is missing. Copy .env.example to .env and fill in your settings.
) else (
    findstr /r /c:"^GROQ_API_KEY *= *[^ ]" .env >nul || echo [WARNING] GROQ_API_KEY is empty in .env: tags, summaries and transcription will use local models only.
    findstr /r /c:"^OPENROUTER_API_KEY *= *[^ ]" .env >nul || echo [INFO] OPENROUTER_API_KEY not set: no online fallback for image descriptions.
)
where ffmpeg >nul 2>&1 || echo [WARNING] ffmpeg not found on PATH: audio and video files can't be converted. Install: winget install Gyan.FFmpeg

:: 2. PostgreSQL service (name can be overridden with PG_SERVICE)
if "%PG_SERVICE%"=="" set "PG_SERVICE=postgresql-x64-18"
echo Checking PostgreSQL (%PG_SERVICE%)...
sc query "%PG_SERVICE%" | findstr "RUNNING" >nul
if not "%errorlevel%"=="0" (
    echo PostgreSQL is not running. Starting it...
    net start "%PG_SERVICE%" >nul 2>&1
    if not "!errorlevel!"=="0" (
        echo [ERROR] Could not start PostgreSQL. Run this script as Administrator, or start the service manually.
        pause
        exit /b 1
    )
    echo PostgreSQL started.
) else (
    echo PostgreSQL is running.
)

:: 3. LM Studio (needed for chat answers until Phase 7, and as the vision / tag fallback)
type nul > .rag_pids
set "LMS="
where lms >nul 2>&1 && set "LMS=lms"
if not defined LMS if exist "%USERPROFILE%\.lmstudio\bin\lms.exe" set "LMS=%USERPROFILE%\.lmstudio\bin\lms.exe"
call :lmstudio_up
if "%LM_UP%"=="1" (
    echo LM Studio is running. ^(Embeddings no longer need it.^)
) else if defined LMS (
    echo LM Studio server is not running. Starting it with "%LMS%"...
    "%LMS%" server start
    rem Wait up to 30 s for the server to answer
    for /l %%i in (1,1,15) do (
        call :lmstudio_up
        if "!LM_UP!"=="1" goto :lm_ready
        timeout /t 2 >nul
    )
    echo [WARNING] LM Studio did not answer within 30 s. Open LM Studio and check Developer -^> Local Server.
    goto :lm_done
) else (
    echo [WARNING] LM Studio is not running and its command-line tool ^(lms^) was not found.
    echo           Open LM Studio once and run: "%USERPROFILE%\.lmstudio\bin\lms.exe" bootstrap
    echo           ^(or just start the server in LM Studio: Developer -^> Local Server^).
    goto :lm_done
)
goto :lm_done
:lm_ready
echo LM Studio server started.
:lm_done

:: 4. Database and tables
echo Setting up the database...
"%PY%" db.py
if not "%errorlevel%"=="0" (
    echo [ERROR] Database setup failed. Check the DB settings in .env / the app's settings.
    pause
    exit /b 1
)

:: 5. App
echo Starting the Streamlit app...
powershell -NoProfile -Command "$p = Start-Process '%PY%' -ArgumentList '-m streamlit run app.py' -PassThru; '{0} {1}' -f $p.Id,$p.ProcessName | Out-File -Append -Encoding ascii .rag_pids"
echo The app should open in your browser. Run stop.bat to close it.
timeout /t 3 >nul
exit /b 0

:lmstudio_up
set "LM_UP=0"
set "HTTP_CODE=000"
for /f %%c in ('curl.exe -s -o NUL -w "%%{http_code}" http://localhost:1234/v1/models') do set "HTTP_CODE=%%c"
if "%HTTP_CODE%"=="200" set "LM_UP=1"
exit /b 0
