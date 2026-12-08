#!/usr/bin/env bash
cd "$(dirname "$0")"

echo "==================================================="
echo "Stopping the RAG app"
echo "==================================================="

if [ ! -f .rag_pids ]; then
    echo "Nothing to stop (no .rag_pids file)."
    exit 0
fi

# Each line is "PID name". Only stop a PID that still belongs to that program,
# so an old .rag_pids can't stop an unrelated process that reuses the number.
while read -r pid name; do
    [ -z "$pid" ] && continue
    if ps -p "$pid" -o comm= 2>/dev/null | grep -qi "${name:-.}"; then
        kill "$pid" 2>/dev/null && echo "Stopped $name (PID $pid)." || echo "Could not stop $name (PID $pid)."
    else
        echo "$name (PID $pid) is no longer running; skipped."
    fi
done < .rag_pids

rm -f .rag_pids
echo "Done."
exit 0
