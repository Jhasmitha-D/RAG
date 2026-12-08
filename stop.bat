@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ===================================================
echo Stopping the RAG app
echo ===================================================

if not exist .rag_pids (
    echo Nothing to stop ^(no .rag_pids file^).
    exit /b 0
)

:: Each line is "PID ProcessName". Only stop a PID if it still belongs to that program,
:: so an old .rag_pids can't close an unrelated process that now has the same number.
for /f "usebackq tokens=1,2" %%a in (".rag_pids") do (
    set "PID=%%a"
    set "NAME=%%b"
    if not "!PID!"=="" (
        tasklist /FI "PID eq !PID!" /FI "IMAGENAME eq !NAME!.exe" /NH 2>nul | findstr /i "!NAME!" >nul
        if "!errorlevel!"=="0" (
            taskkill /PID !PID! /T /F >nul 2>&1
            if "!errorlevel!"=="0" (echo Stopped !NAME! ^(PID !PID!^).) else (echo Could not stop !NAME! ^(PID !PID!^).)
        ) else (
            echo !NAME! ^(PID !PID!^) is no longer running; skipped.
        )
    )
)

del .rag_pids
echo Done.
exit /b 0
