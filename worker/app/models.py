"""Download model weights on demand, the first time a job needs them.

Baked weights live under <COMFYUI_DIR>/models/<folder>/.
Runtime-only checkpoints (such as WAI-Illustrious SDXL) are downloaded on demand into
/tmp/models/<folder>/ and symlinked into <COMFYUI_DIR>/models/<folder>/ so they are
cached across jobs while the container stays warm without being baked into the image.
A download goes to a .part file and is renamed only when the byte count matches,
so a half-finished file is never mistaken for a finished one.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
import urllib.request
from pathlib import Path

COMFY_DIR = Path(os.environ.get("COMFYUI_DIR", "/opt/ComfyUI"))
MODELS_DIR = Path(os.environ.get("NOCTURNE_MODELS_DIR", str(COMFY_DIR / "models")))
RUNTIME_MODELS_DIR = Path(os.environ.get("NOCTURNE_RUNTIME_MODELS_DIR", "/tmp/models"))

HF = "https://huggingface.co"
WAN22 = f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files"
ZIMAGE = f"{HF}/Comfy-Org/z_image_turbo/resolve/main/split_files"

# Runtime-only models stored under RUNTIME_MODELS_DIR and symlinked into MODELS_DIR.
RUNTIME_ONLY = {
    "waiIllustriousSDXL.safetensors",
    "Chroma1-HD-fp8mixed.safetensors",
    "t5xxl_fp8_e4m3fn_scaled.safetensors",
    "chroma_ultrareal.safetensors",
    "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
    "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
    "Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors",
}

# name -> (folder, url, expected size in bytes or None)
FILES: dict[str, tuple[str, str, int | None]] = {
    "z_image_turbo_bf16.safetensors": (
        "diffusion_models",
        f"{ZIMAGE}/diffusion_models/z_image_turbo_bf16.safetensors",
        12309866400,
    ),
    "qwen_3_4b_fp8_mixed.safetensors": (
        "text_encoders",
        f"{ZIMAGE}/text_encoders/qwen_3_4b_fp8_mixed.safetensors",
        5631994051,
    ),
    "Chroma1-HD-fp8mixed.safetensors": (
        "diffusion_models",
        f"{HF}/Comfy-Org/Chroma1-HD_repackaged/resolve/main/split_files/diffusion_models/Chroma1-HD-fp8mixed.safetensors",
        9193379316,
    ),
    "t5xxl_fp8_e4m3fn_scaled.safetensors": (
        "text_encoders",
        f"{HF}/comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp8_e4m3fn_scaled.safetensors",
        5157348688,
    ),
    "chroma_ultrareal.safetensors": (
        "loras",
        f"{HF}/Danrisi/Lenovo_UltraReal_Chroma/resolve/main/lenovo_chroma.safetensors",
        112125552,
    ),
    "ae.safetensors": (
        "vae",
        f"{HF}/Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors",
        335304388,
    ),
    # Saved under /tmp/models/checkpoints and symlinked into ComfyUI models/checkpoints at runtime.
    "waiIllustriousSDXL.safetensors": (
        "checkpoints",
        os.environ.get(
            "WAI_CHECKPOINT_URL",
            f"{HF}/LyliaEngine/waiIllustriousSDXL_v170/resolve/main/waiIllustriousSDXL_v170.safetensors",
        ),
        6938040682,
    ),
    "wan2.2_ti2v_5B_fp16.safetensors": (
        "diffusion_models",
        f"{WAN22}/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors",
        9999658848,
    ),
    "Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors": (
        "diffusion_models",
        f"{HF}/Kijai/WanVideo_comfy_fp8_scaled/resolve/main/TI2V/Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors",
        5277255650,
    ),
    "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors": (
        "diffusion_models",
        f"{WAN22}/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        14294742832,
    ),
    "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors": (
        "diffusion_models",
        f"{WAN22}/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        14294742832,
    ),
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": (
        "text_encoders",
        f"{WAN22}/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        6735906897,
    ),
    "wan2.2_vae.safetensors": ("vae", f"{WAN22}/vae/wan2.2_vae.safetensors", 1409400960),
    "wan_2.1_vae.safetensors": ("vae", f"{WAN22}/vae/wan_2.1_vae.safetensors", 253815318),
    "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors": (
        "loras",
        f"{WAN22}/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        1226977424,
    ),
    "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors": (
        "loras",
        f"{WAN22}/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        1226977424,
    ),
    "clip_vision_h.safetensors": (
        "clip_vision",
        f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/clip_vision/clip_vision_h.safetensors",
        1264219396,
    ),
    "RealESRGAN_x2plus.pth": (
        "upscale_models",
        "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
        67061725,
    ),
}

WAN_TEXT = ["umt5_xxl_fp8_e4m3fn_scaled.safetensors"]

REQUIRED: dict[str, list[str]] = {
    "z-image-turbo": [
        "z_image_turbo_bf16.safetensors",
        "qwen_3_4b_fp8_mixed.safetensors",
        "ae.safetensors",
    ],
    "chroma1-hd": [
        "Chroma1-HD-fp8mixed.safetensors",
        "t5xxl_fp8_e4m3fn_scaled.safetensors",
        "chroma_ultrareal.safetensors",
        "ae.safetensors",
    ],
    "wai-illustrious": [
        "waiIllustriousSDXL.safetensors",
    ],
    "wan22-5b": ["Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors", *WAN_TEXT, "wan2.2_vae.safetensors"],
    "wan22-14b": [
        "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        *WAN_TEXT,
        "wan_2.1_vae.safetensors",
        "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        "RealESRGAN_x2plus.pth",
    ],
}

_locks: dict[str, threading.Lock] = {name: threading.Lock() for name in FILES}
_state: dict[str, str] = {}


class ModelError(RuntimeError):
    pass


def path_for(name: str) -> Path:
    folder = FILES[name][0]
    if name in RUNTIME_ONLY:
        return RUNTIME_MODELS_DIR / folder / name
    return MODELS_DIR / folder / name


def comfy_path_for(name: str) -> Path:
    folder = FILES[name][0]
    return MODELS_DIR / folder / name


def _ensure_symlink(name: str) -> None:
    if name not in RUNTIME_ONLY:
        return
    src = path_for(name)
    link = comfy_path_for(name)
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() and link.resolve() == src.resolve():
        return
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(src)


def is_ready(name: str) -> bool:
    path = path_for(name)
    if not path.is_file() or path.stat().st_size == 0:
        return False
    expected = FILES[name][2]
    if expected is not None and path.stat().st_size != expected:
        return False
    if name in RUNTIME_ONLY:
        _ensure_symlink(name)
    return True


def _download(name: str) -> None:
    folder, url, expected = FILES[name]
    dest = path_for(name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    free = shutil.disk_usage(dest.parent).free
    if expected and free < expected + 2_000_000_000:
        raise ModelError(f"ディスクの空きが足りません: {name}")
    _state[name] = "downloading"
    started = time.time()
    print(f"[models] downloading {name} -> {dest}", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "nocturne-worker/3"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response, open(part, "wb") as out:
            shutil.copyfileobj(response, out, length=8 * 1024 * 1024)
    except Exception as exc:  # network errors, 404, timeouts
        part.unlink(missing_ok=True)
        _state[name] = "error"
        raise ModelError(f"モデルを取得できませんでした: {name} ({exc})") from exc
    size = part.stat().st_size
    if expected and size != expected:
        part.unlink(missing_ok=True)
        _state[name] = "error"
        raise ModelError(f"モデルのサイズが合いません: {name} ({size} != {expected})")
    part.replace(dest)
    _ensure_symlink(name)
    _state[name] = "ready"
    print(f"[models] ready {name} ({size} bytes, {time.time() - started:.0f}s)", flush=True)


def ensure_file(name: str) -> None:
    with _locks[name]:
        if is_ready(name):
            return
        _download(name)


def needed_for(job: dict) -> list[str]:
    if job.get("task") == "concat":
        return []
    model = str(job.get("model") or "z-image-turbo")
    return list(REQUIRED.get(model, []))


def ensure_models(job: dict) -> None:
    if os.environ.get("NOCTURNE_SKIP_MODEL_DOWNLOAD") == "1":
        return
    names = needed_for(job)
    missing = [n for n in names if not is_ready(n)]
    if not missing:
        return
    errors: list[str] = []

    def run(n: str) -> None:
        try:
            ensure_file(n)
        except ModelError as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=run, args=(n,), daemon=True) for n in missing]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise ModelError("; ".join(errors))


def model_status() -> dict:
    return {
        model: {
            "ready": all(is_ready(n) for n in names),
            "files": {n: ("ready" if is_ready(n) else _state.get(n, "missing")) for n in names},
        }
        for model, names in REQUIRED.items()
    }


def prefetch_default() -> None:
    """Optionally warm one model in the background (PREFETCH_MODELS=z-image-turbo,chroma1-hd)."""
    wanted = [m.strip() for m in os.environ.get("PREFETCH_MODELS", "").split(",") if m.strip()]
    names = [n for m in wanted for n in REQUIRED.get(m, [])]
    if not names:
        return

    def run_one(n: str) -> None:
        try:
            ensure_file(n)
        except ModelError as exc:
            print(f"[models] prefetch failed: {exc}", flush=True)

    for n in dict.fromkeys(names):
        if not is_ready(n):
            threading.Thread(target=run_one, args=(n,), daemon=True).start()
