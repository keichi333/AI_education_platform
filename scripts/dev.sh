#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
if [[ ! -f "$root/backend/.env" ]]; then
  echo 'Copy backend/.env.example to backend/.env and set LLM_API_KEY before starting.' >&2
  exit 1
fi
command -v uv >/dev/null || { echo 'Install uv first.' >&2; exit 1; }
command -v pnpm >/dev/null || { echo 'Install pnpm first.' >&2; exit 1; }

# Separate job groups let us stop the wrappers and their descendants together.
set -m
api=''
web=''
cleanup() {
  trap - EXIT
  trap '' INT TERM
  for pid in $api $web; do
    kill -TERM -- "-$pid" 2>/dev/null || true
  done
  for ((i=0; i<30; i++)); do
    local alive=0
    for pid in $api $web; do
      if kill -0 -- "-$pid" 2>/dev/null; then alive=1; fi
    done
    if (( ! alive )); then break; fi
    sleep 0.1
  done
  for pid in $api $web; do
    kill -KILL -- "-$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(cd "$root/backend" && exec uv run uvicorn app.main:app --host 127.0.0.1 --port 8000) &
api=$!
# The frontend dev script pins Next.js to 127.0.0.1.
(cd "$root/frontend" && exec pnpm dev --port 3000) &
web=$!
echo 'Open http://127.0.0.1:3000 when ready. Press Ctrl+C to stop both services.'
while kill -0 "$api" 2>/dev/null && kill -0 "$web" 2>/dev/null; do
  sleep 0.5
done
echo 'A service exited. Stopping the other service.' >&2
exit 1
