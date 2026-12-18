# Nocturne worker v2 (no Docker build)

Runs on a stock public image, e.g. ghcr.io/saladtechnologies/comfyui-api:latest (ComfyUI 0.35.0, ~4.1 GB compressed, public).

Boot sequence on SaladCloud:
1. Container command downloads worker-v2.tar.gz from the relay:
   bash -c "curl -fsSL -H "Authorization: Bearer $BOOTSTRAP_TOKEN" "$WORKER_BUNDLE_URL" -o /tmp/nocturne-worker.tgz && tar -xzf /tmp/nocturne-worker.tgz -C /opt && exec bash /opt/worker/bootstrap.sh"
2. bootstrap.sh finds ComfyUI, installs fastapi/uvicorn/httpx/pillow if missing, installs ffmpeg if missing, downloads salad-http-job-queue-worker v0.7.0 (sha256 checked), then runs run.sh.
3. run.sh starts ComfyUI, the worker API on port 80 and the Salad queue worker. No model is downloaded at boot, so /health passes quickly.
4. app/models.py downloads only the files the requested model needs, on the first job that needs them, and caches them under <COMFYUI_DIR>/models. GET /models shows what is ready.

Download size per mode: chroma1-hd ~14.7 GB, wai-illustrious ~6.9 GB, wan22-5b ~18.1 GB, wan22-14b ~39.4 GB.
Optional: PREFETCH_MODELS=chroma1-hd warms a mode in the background after startup.

Changes from v1:
- Wan 2.2 LightX2V LoRAs: v1.1 files no longer exist (404); workflow now uses the v1 files.
- WAI-Illustrious checkpoint downloaded from a public Hugging Face mirror and saved as waiIllustriousSDXL.safetensors (override with WAI_CHECKPOINT_URL).
- ComfyUI output dir follows COMFYUI_DIR.
