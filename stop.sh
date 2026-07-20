#!/usr/bin/env bash

echo "==================================================="
echo "Stopping Simple RAG System Components"
echo "==================================================="

if [ ! -f .rag_pids ]; then
    echo "No active process IDs found in .rag_pids. Nothing to stop."
    exit 0
fi

while read -r pid; do
    if [ -n "$pid" ]; then
        echo "Stopping process with PID $pid..."
        kill "$pid" >/dev/null 2>&1 || true
    fi
done < .rag_pids

rm -f .rag_pids
echo "Cleanup complete."
exit 0
