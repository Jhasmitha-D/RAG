#!/usr/bin/env bash
cd "$(dirname "$0")"

echo "==================================================="
echo "Starting the RAG app"
echo "==================================================="

# 0. Python environment: always use the project's venv
if [ ! -x ".venv/bin/python" ]; then
    echo "[ERROR] .venv not found. Create it first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
    exit 1
fi
# shellcheck disable=SC1091
source .venv/bin/activate
PY="$(pwd)/.venv/bin/python"
echo "Using Python from .venv"

# 1. Configuration checks (warnings only)
if [ ! -f .env ]; then
    echo "[WARNING] .env is missing. Copy .env.example to .env and fill in your settings."
else
    grep -Eq '^GROQ_API_KEY *= *[^ ]' .env || echo "[WARNING] GROQ_API_KEY is empty in .env: tags, summaries and transcription will use local models only."
    grep -Eq '^OPENROUTER_API_KEY *= *[^ ]' .env || echo "[INFO] OPENROUTER_API_KEY not set: no online fallback for image descriptions."
fi
command -v ffmpeg >/dev/null 2>&1 || echo "[WARNING] ffmpeg not found on PATH: audio and video files can't be converted."

# 2. PostgreSQL
echo "Checking PostgreSQL..."
if ! pg_isready >/dev/null 2>&1; then
    echo "PostgreSQL is not responding. Starting it..."
    if command -v systemctl >/dev/null 2>&1; then
        sudo systemctl start postgresql
    elif command -v service >/dev/null 2>&1; then
        sudo service postgresql start
    elif command -v brew >/dev/null 2>&1; then
        brew services start postgresql
    else
        echo "[ERROR] Could not start PostgreSQL automatically. Please start it manually."
        exit 1
    fi
    sleep 3
    pg_isready >/dev/null 2>&1 || { echo "[ERROR] PostgreSQL failed to start."; exit 1; }
fi
echo "PostgreSQL is running."

# 3. LM Studio (chat answers until Phase 7; vision / tag fallback)
: > .rag_pids
LMS="$(command -v lms || true)"
[ -z "$LMS" ] && [ -x "$HOME/.lmstudio/bin/lms" ] && LMS="$HOME/.lmstudio/bin/lms"
lm_up() { [ "$(curl -s -o /dev/null -w "%{http_code}" http://localhost:1234/v1/models || true)" = "200" ]; }
if lm_up; then
    echo "LM Studio is running. (Embeddings no longer need it.)"
elif [ -n "$LMS" ]; then
    echo "LM Studio server is not running. Starting it with $LMS..."
    "$LMS" server start
    for _ in $(seq 1 15); do lm_up && break; sleep 2; done
    lm_up && echo "LM Studio server started." || echo "[WARNING] LM Studio did not answer within 30 s. Check Developer -> Local Server in LM Studio."
else
    echo "[WARNING] LM Studio is not running and its CLI (lms) was not found."
    echo "          Open LM Studio once and run: ~/.lmstudio/bin/lms bootstrap (or start the server in LM Studio)."
fi

# 4. Database and tables
echo "Setting up the database..."
"$PY" db.py || { echo "[ERROR] Database setup failed. Check the DB settings."; exit 1; }

# 5. App
echo "Starting the Streamlit app..."
"$PY" -m streamlit run app.py &
echo "$! python" >> .rag_pids
echo "The app should open in your browser. Run ./stop.sh to close it."
exit 0
