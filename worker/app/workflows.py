"""Load ComfyUI API workflows and fill in the job."""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "workflows"

TEMPLATES = {
    "z-image-turbo": "z_image_turbo.json",
    "chroma1-hd": "chroma1_hd.json",
    "wai-illustrious": "wai_illustrious_sdxl.json",
    "wan22-5b": "wan22_5b_i2v.json",
    "wan22-14b": "wan22_14b_lightning_upscale.json",
}


class WorkflowError(RuntimeError):
    pass


def load_template(model: str) -> dict:
    name = TEMPLATES.get(model)
    if not name:
        raise WorkflowError(f"未対応のモデルです: {model}")
    data = json.loads((ROOT / name).read_text(encoding="utf-8"))
    return {key: value for key, value in data.items() if isinstance(value, dict) and "class_type" in value}


def frames_for(model: str, seconds: int = 5) -> tuple[int, int]:
    fps = 24 if model == "wan22-5b" else 16
    raw = round(seconds * fps)
    count = max(1, round((raw - 1) / 4))
    return count * 4 + 1, fps


def half_size(width: int, height: int) -> tuple[int, int]:
    return max(16, width // 2 // 16 * 16), max(16, height // 2 // 16 * 16)


def wan14_base_size(width: int, height: int, max_pixels: int = 420_000) -> tuple[int, int]:
    if width * height <= max_pixels:
        return max(16, width // 16 * 16), max(16, height // 16 * 16)
    scale = math.sqrt(max_pixels / (width * height))
    bw = max(16, round(width * scale / 16) * 16)
    bh = max(16, round(height * scale / 16) * 16)
    return bw, bh


def motion_prompt(job: dict) -> str:
    prompt = (job.get("prompt") or "").strip() or "natural motion, subtle camera"
    index = int(job.get("segmentIndex") or 1)
    if index > 1:
        return (
            prompt
            + ", seamless continuation from the previous moment, same subject, lighting, and framing"
        )
    return prompt


def prepare(job: dict, image_name: str | None = None) -> dict:
    model = job.get("model") or "z-image-turbo"
    graph = load_template(model)
    prompt = graph
    if model == "z-image-turbo":
        _patch_z_image(prompt, job)
    elif model == "wai-illustrious":
        _patch_wai(prompt, job)
    elif model == "chroma1-hd":
        _patch_chroma(prompt, job, realism_lora=True)
    elif model == "wan22-5b":
        _patch_wan5(prompt, job, image_name or "input.png")
    elif model == "wan22-14b":
        _patch_wan14(prompt, job, image_name or "input.png")
    else:
        raise WorkflowError(f"未対応のモデルです: {model}")
    _require_links(prompt)
    return prompt


def _lora_name(job: dict) -> str:
    return (job.get("lora") or "").strip()


def _patch_z_image(prompt: dict, job: dict) -> None:
    prompt["4"]["inputs"]["text"] = job.get("prompt") or ""
    prompt["6"]["inputs"]["width"] = int(job["width"])
    prompt["6"]["inputs"]["height"] = int(job["height"])
    prompt["8"]["inputs"]["seed"] = int(job["seed"])
    prompt["8"]["inputs"]["steps"] = int(job.get("steps") or 8)
    if _lora_name(job):
        prompt["12"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["1", 0],
                "lora_name": _lora_name(job),
                "strength_model": float(job.get("loraStrength") or 0.8),
            },
        }
        prompt["7"]["inputs"]["model"] = ["12", 0]


def _patch_wai(prompt: dict, job: dict) -> None:
    prompt["3"]["inputs"]["text"] = job.get("prompt") or ""
    prompt["4"]["inputs"]["text"] = job.get("negativePrompt") or ""
    prompt["5"]["inputs"]["width"] = int(job["width"])
    prompt["5"]["inputs"]["height"] = int(job["height"])
    prompt["6"]["inputs"]["seed"] = int(job["seed"])
    prompt["6"]["inputs"]["steps"] = int(job.get("steps") or 28)
    if _lora_name(job):
        prompt["2"] = {
            "class_type": "LoraLoader",
            "inputs": {
                "model": ["1", 0],
                "clip": ["1", 1],
                "lora_name": _lora_name(job),
                "strength_model": float(job.get("loraStrength") or 0.8),
                "strength_clip": float(job.get("loraStrength") or 0.8),
            },
        }
        prompt["3"]["inputs"]["clip"] = ["2", 1]
        prompt["4"]["inputs"]["clip"] = ["2", 1]
        prompt["6"]["inputs"]["model"] = ["2", 0]


# Default realism LoRA for Chroma1-HD high-detail photo jobs (author recommended strength 1.0).
REALISM_LORA = "chroma_ultrareal.safetensors"
REALISM_LORA_STRENGTH = 1.0


def _patch_chroma(prompt: dict, job: dict, realism_lora: bool = False) -> None:
    prompt["4"]["inputs"]["text"] = job.get("prompt") or ""
    prompt["6"]["inputs"]["text"] = job.get("negativePrompt") or ""
    prompt["7"]["inputs"]["width"] = int(job["width"])
    prompt["7"]["inputs"]["height"] = int(job["height"])
    prompt["9"]["inputs"]["seed"] = int(job["seed"])
    prompt["9"]["inputs"]["steps"] = int(job.get("steps") or 36)
    model_src = ["1", 0]
    if realism_lora:
        prompt["13"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": model_src,
                "lora_name": REALISM_LORA,
                "strength_model": REALISM_LORA_STRENGTH,
            },
        }
        model_src = ["13", 0]
        prompt["8"]["inputs"]["model"] = model_src
    if _lora_name(job):
        prompt["12"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": model_src,
                "lora_name": _lora_name(job),
                "strength_model": float(job.get("loraStrength") or 0.8),
            },
        }
        prompt["8"]["inputs"]["model"] = ["12", 0]


def _patch_wan5(prompt: dict, job: dict, image_name: str) -> None:
    frames, fps = frames_for("wan22-5b", int(job.get("segmentSeconds") or 5))
    prompt["4"]["inputs"]["text"] = motion_prompt(job)
    prompt["5"]["inputs"]["text"] = job.get("negativePrompt") or "static, blurry, flicker, watermark"
    prompt["7"]["inputs"]["image"] = image_name
    prompt["8"]["inputs"]["width"] = int(job["width"])
    prompt["8"]["inputs"]["height"] = int(job["height"])
    prompt["8"]["inputs"]["length"] = frames
    prompt["9"]["inputs"]["seed"] = int(job["seed"])
    prompt["11"]["inputs"]["fps"] = fps


def _patch_wan14(prompt: dict, job: dict, image_name: str) -> None:
    frames, fps = frames_for("wan22-14b", int(job.get("segmentSeconds") or 5))
    target_w, target_h = int(job["width"]), int(job["height"])
    width, height = wan14_base_size(target_w, target_h)
    seed = int(job["seed"])
    prompt["10"]["inputs"]["image"] = image_name
    prompt["12"]["inputs"]["text"] = motion_prompt(job)
    prompt["13"]["inputs"]["text"] = job.get("negativePrompt") or "static, blurry, flicker, watermark"
    prompt["14"]["inputs"]["width"] = width
    prompt["14"]["inputs"]["height"] = height
    prompt["14"]["inputs"]["length"] = frames
    prompt["15"]["inputs"]["noise_seed"] = seed
    prompt["26"]["inputs"]["noise_seed"] = seed
    prompt["16"]["inputs"]["noise_seed"] = seed
    prompt["21"]["inputs"]["fps"] = fps
    if width == target_w and height == target_h:
        prompt["21"]["inputs"]["images"] = ["17", 0]
        for k in ("18", "19", "20"):
            prompt.pop(k, None)
    else:
        prompt["20"]["inputs"]["width"] = target_w
        prompt["20"]["inputs"]["height"] = target_h
    if _lora_name(job):
        strength = float(job.get("loraStrength") or 0.8)
        prompt["30"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": ["2", 0], "lora_name": _lora_name(job), "strength_model": strength},
        }
        prompt["31"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": ["5", 0], "lora_name": _lora_name(job), "strength_model": strength},
        }
        prompt["32"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": ["1", 0], "lora_name": _lora_name(job), "strength_model": strength},
        }
        prompt["3"]["inputs"]["model"] = ["30", 0]
        prompt["6"]["inputs"]["model"] = ["31", 0]
        prompt["25"]["inputs"]["model"] = ["32", 0]


def _require_links(prompt: dict) -> None:
    for node_id, node in prompt.items():
        for value in node.get("inputs", {}).values():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                if value[0] not in prompt:
                    raise WorkflowError(f"ノード {node_id} の接続先 {value[0]} がありません")
