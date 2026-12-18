#!/bin/bash
set -euo pipefail

COMFY_DIR="${COMFYUI_DIR:-/opt/ComfyUI}"
export COMFYUI_DIR="$COMFY_DIR"
PY=python
command -v python >/dev/null 2>&1 || PY=python3

cd "$COMFY_DIR"
args=(--listen 127.0.0.1 --port 8188 --disable-auto-launch --preview-method none)
if [ "${COMFY_LOW_VRAM:-0}" = "1" ]; then
  args+=(--lowvram)
fi
$PY main.py "${args[@]}" &

$PY - <<'PYEOF'
import time, urllib.request
for _ in range(180):
    try:
        urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=2)
        break
    except Exception:
        time.sleep(2)
else:
    raise SystemExit("ComfyUI did not become ready")
PYEOF

cd /opt/worker
$PY -m uvicorn app.server:app --host 0.0.0.0 --port 80 &

$PY - <<'PYEOF'
import time, urllib.request
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:80/health", timeout=2)
        break
    except Exception:
        time.sleep(1)
else:
    raise SystemExit("Nocturne worker did not become ready")
PYEOF

if [ "${SKIP_QUEUE_WORKER:-0}" != "1" ]; then
  /usr/local/bin/salad-http-job-queue-worker &
fi

wait -n
exit $?
