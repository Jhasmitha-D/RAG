#!/usr/bin/env bash

echo "==================================================="
echo "Starting Simple RAG System"
echo "==================================================="

# 1. Verify/Start PostgreSQL Service
echo "Checking PostgreSQL status..."
if ! pg_isready >/dev/null 2>&1; then
    echo "PostgreSQL is not responding. Attempting to start service..."
    if command -v systemctl >/dev/null 2>&1; then
        sudo systemctl start postgresql
    elif command -v service >/dev/null 2>&1; then
        sudo service postgresql start
    else
        echo "[ERROR] Could not determine service manager to start PostgreSQL. Please start it manually."
        exit 1
    fi
    
    # Wait a bit for PG to wake up
    sleep 3
    if ! pg_isready >/dev/null 2>&1; then
        echo "[ERROR] PostgreSQL failed to start."
        exit 1
    fi
    echo "PostgreSQL started successfully."
else
    echo "PostgreSQL is already running."
fi

# 2. Verify LM Studio Local Server
echo "Checking LM Studio server..."
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:1234/v1/models || true)

if [ "$HTTP_CODE" != "200" ]; then
    echo "LM Studio server is not responding on http://localhost:1234/v1"
    
    if command -v lms >/dev/null 2>&1; then
        echo "Attempting to start LM Studio local server via CLI..."
        lms server start &
        LMS_PID=$!
        echo $LMS_PID > .rag_pids
        echo "LM Studio server started (PID $LMS_PID). Waiting 5 seconds for initialization..."
        sleep 5
    else
        echo "[ERROR] LM Studio CLI (lms) not found."
        echo "Please open LM Studio manually, enable the local server at http://localhost:1234, and load your embedding and chat models."
        exit 1
    fi
else
    echo "LM Studio server is running and reachable."
fi

# 3 & 4. Initialize Database and Schemas
echo "Setting up database and running idempotent schema setup..."
python3 db.py
if [ $? -ne 0 ]; then
    echo "[ERROR] Failed to initialize PostgreSQL database/schemas."
    exit 1
fi

echo "Database schema is up to date."

# 5. Launch Streamlit UI
echo "Starting Streamlit UI..."
python3 -m streamlit run app.py &
STREAMLIT_PID=$!
echo $STREAMLIT_PID >> .rag_pids
echo "UI launch triggered. It should open in your default browser."

echo "Startup completed successfully."
exit 0
