#!/bin/bash
# Nocturne worker bootstrap for a stock public ComfyUI image (no custom Docker build).
#
# SaladCloud container command:
#   bash -c "curl -fsSL -H \"Authorization: Bearer $BOOTSTRAP_TOKEN\" \"$WORKER_BUNDLE_URL\" -o /tmp/nocturne-worker.tgz && tar -xzf /tmp/nocturne-worker.tgz -C /opt && exec bash /opt/worker/bootstrap.sh"
#
# Environment:
#   WORKER_BUNDLE_URL   relay URL that serves worker-v2.tar.gz
#   WORKER_BUNDLE_B64   optional: the bundle itself, base64, if passed directly
#   BOOTSTRAP_TOKEN     token for the relay bundle endpoint
#   COMFYUI_DIR         optional; auto-detected (/opt/ComfyUI, /root/ComfyUI, /workspace/ComfyUI, /home/*/ComfyUI)
#   PREFETCH_MODELS     optional comma list, e.g. "chroma1-hd", warmed in the background
set -euo pipefail

log() { echo "[bootstrap] $*"; }

WORKER_DIR=/opt/worker
mkdir -p "$WORKER_DIR"

if [ ! -f "$WORKER_DIR/app/server.py" ]; then
  if [ -n "${WORKER_BUNDLE_B64:-}" ]; then
    echo "$WORKER_BUNDLE_B64" | base64 -d > /tmp/nocturne-worker.tgz
  elif [ -n "${WORKER_BUNDLE_URL:-}" ]; then
    log "fetching worker bundle"
    curl -fsSL --retry 5 --retry-delay 3 -H "Authorization: Bearer ${BOOTSTRAP_TOKEN:-}" \
      "$WORKER_BUNDLE_URL" -o /tmp/nocturne-worker.tgz
  else
    log "no worker bundle: set WORKER_BUNDLE_URL or WORKER_BUNDLE_B64"; exit 1
  fi
  mkdir -p /opt
  tar -xzf /tmp/nocturne-worker.tgz -C /opt
fi

if [ -z "${COMFYUI_DIR:-}" ]; then
  for d in /opt/ComfyUI /root/ComfyUI /workspace/ComfyUI /home/*/ComfyUI /ComfyUI; do
    if [ -f "$d/main.py" ]; then COMFYUI_DIR="$d"; break; fi
  done
fi
if [ -z "${COMFYUI_DIR:-}" ] || [ ! -f "$COMFYUI_DIR/main.py" ]; then
  log "ComfyUI not found; cloning"
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git /opt/ComfyUI
  pip install --no-cache-dir -r /opt/ComfyUI/requirements.txt
  COMFYUI_DIR=/opt/ComfyUI
fi
export COMFYUI_DIR
log "ComfyUI at $COMFYUI_DIR"
mkdir -p "$COMFYUI_DIR/models" "$COMFYUI_DIR/output" "$COMFYUI_DIR/input"

PY=python
command -v python >/dev/null 2>&1 || PY=python3

missing=()
$PY -c "import fastapi" 2>/dev/null || missing+=(fastapi)
$PY -c "import uvicorn" 2>/dev/null || missing+=(uvicorn)
$PY -c "import httpx" 2>/dev/null || missing+=(httpx)
$PY -c "import PIL" 2>/dev/null || missing+=(pillow)
if [ ${#missing[@]} -gt 0 ]; then
  log "installing python packages: ${missing[*]}"
  $PY -m pip install --no-cache-dir "${missing[@]}" || uv pip install --system "${missing[@]}"
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  log "ffmpeg missing; installing static build"
  mkdir -p /opt/ffmpeg
  if curl -fsSL --retry 3 https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz -o /tmp/ffmpeg.tar.xz \
    && $PY -c "import tarfile; tarfile.open('/tmp/ffmpeg.tar.xz').extractall('/opt/ffmpeg')"; then
    inner=$(find /opt/ffmpeg -mindepth 1 -maxdepth 1 -type d | head -1)
    [ -n "$inner" ] && mv "$inner"/bin/* /opt/ffmpeg/ && rm -rf "$inner"
    ln -sf /opt/ffmpeg/ffmpeg /usr/local/bin/ffmpeg
    ln -sf /opt/ffmpeg/ffprobe /usr/local/bin/ffprobe
  else
    (apt-get update && apt-get install -y --no-install-recommends ffmpeg) || log "could not install ffmpeg"
  fi
fi
command -v ffmpeg >/dev/null 2>&1 && log "ffmpeg: $(command -v ffmpeg)"

QW=/usr/local/bin/salad-http-job-queue-worker
if [ ! -x "$QW" ]; then
  log "fetching salad-http-job-queue-worker v0.7.0"
  curl -fsSL --retry 5 https://github.com/SaladTechnologies/salad-cloud-job-queue-worker/releases/download/v0.7.0/salad-http-job-queue-worker_x86_64.tar.gz -o /tmp/qw.tgz
  echo "074a329cf6462e77fc7b72100f59d8a690831456d9420186a834a8f30634c9e4  /tmp/qw.tgz" | sha256sum -c -
  mkdir -p /tmp/qw && tar -xzf /tmp/qw.tgz -C /tmp/qw
  find /tmp/qw -type f -name salad-http-job-queue-worker -exec cp {} "$QW" \;
  chmod 755 "$QW"
  rm -rf /tmp/qw /tmp/qw.tgz
fi

exec bash "$WORKER_DIR/run.sh"
