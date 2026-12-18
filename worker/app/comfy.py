"""Talk to the ComfyUI HTTP API running beside this process."""

from __future__ import annotations

import os
import time
from pathlib import Path

import httpx

COMFY = "http://127.0.0.1:8188"
OUTPUT_DIR = Path(os.environ.get("COMFYUI_DIR", "/opt/ComfyUI")) / "output"


class ComfyJobError(RuntimeError):
    pass


class ComfyClient:
    def __init__(self, base: str = COMFY, output_dir: Path = OUTPUT_DIR) -> None:
        self.base = base.rstrip("/")
        self.output_dir = output_dir

    def healthy(self) -> bool:
        try:
            response = httpx.get(f"{self.base}/system_stats", timeout=3)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    def upload_image(self, data: bytes, filename: str) -> str:
        response = httpx.post(
            f"{self.base}/upload/image",
            files={"image": (filename, data, "image/png")},
            data={"overwrite": "true", "type": "input"},
            timeout=60,
        )
        if response.status_code >= 400:
            raise ComfyJobError(f"入力画像を渡せませんでした ({response.status_code})")
        body = response.json()
        return body.get("name") or filename

    def submit(self, prompt: dict) -> str:
        response = httpx.post(f"{self.base}/prompt", json={"prompt": prompt}, timeout=60)
        body = response.json() if response.content else {}
        if response.status_code >= 400 or "error" in body:
            raise ComfyJobError(_format_error(body) or "ComfyUI がワークフローを受け取れませんでした")
        prompt_id = body.get("prompt_id")
        if not prompt_id:
            raise ComfyJobError("ComfyUI が prompt_id を返しませんでした")
        return prompt_id

    def wait(self, prompt_id: str, timeout_s: int = 1500) -> None:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            history = httpx.get(f"{self.base}/history/{prompt_id}", timeout=30).json()
            entry = history.get(prompt_id)
            if entry:
                status = entry.get("status") or {}
                if status.get("status_str") == "error":
                    raise ComfyJobError(_format_error(status) or "ComfyUI の生成に失敗しました")
                if status.get("completed") or entry.get("outputs"):
                    return
            time.sleep(2)
        raise ComfyJobError("ComfyUI が時間内に終わりませんでした")

    def newest_output(self, since: float) -> Path:
        files = [path for path in self.output_dir.rglob("*") if path.is_file() and path.stat().st_mtime >= since - 1]
        if not files:
            raise ComfyJobError("出力ファイルが見つかりません")
        files.sort(key=lambda path: path.stat().st_mtime)
        return files[-1]


def _format_error(body: dict) -> str:
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("type") or "")
    if isinstance(error, str):
        return error
    messages = body.get("messages")
    if isinstance(messages, list) and messages:
        return str(messages[-1])
    return ""
