@echo off
setlocal enabledelayedexpansion

echo ===================================================
echo Stopping Simple RAG System Components
echo ===================================================

if not exist .rag_pids (
    echo No active process IDs found in .rag_pids. Nothing to stop.
    exit /b 0
)

for /f "usebackq tokens=*" %%a in (.rag_pids) do (
    set PID=%%a
    set PID=!PID: =!
    if not "!PID!"=="" (
        echo Stopping process with PID !PID!...
        taskkill /PID !PID! /F >nul 2>&1
        if !errorlevel! eq 0 (
            echo Process !PID! stopped successfully.
        ) else (
            echo Process !PID! was not running or could not be stopped.
        )
    )
)

del .rag_pids
echo Cleanup complete.
exit /b 0
