"""HTTP endpoint the Salad job-queue worker calls on port 80."""

from __future__ import annotations

import base64
import io
import os
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image

from app.chain import ChainError, concat_videos, extract_last_frame, fit_mp4, run_ffmpeg
from app.comfy import ComfyClient, ComfyJobError
from app.models import ModelError, ensure_models, model_status, prefetch_default
from app.workflows import WorkflowError, prepare

app = FastAPI(title="Nocturne worker")
WORK = Path(os.environ.get("NOCTURNE_WORK", "/tmp/nocturne"))
OUTPUT_LIMIT = 8_500_000
SEGMENT_LIMIT = 2_400_000


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode(value: str) -> bytes:
    if value.startswith("data:"):
        value = value.split(",", 1)[1]
    return base64.b64decode(value)


def _mock_still() -> bytes:
    path = WORK / "mock.jpg"
    if not path.exists():
        WORK.mkdir(parents=True, exist_ok=True)
        run_ffmpeg(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x1c1915:s=64x64:d=1", "-frames:v", "1", str(path)]
        )
    return path.read_bytes()


def _mock_clip() -> bytes:
    path = WORK / "mock.mp4"
    if not path.exists():
        WORK.mkdir(parents=True, exist_ok=True)
        run_ffmpeg(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x1c1915:s=160x96:d=1",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                str(path),
            ]
        )
    return path.read_bytes()


def _video_payload(data: bytes, job: dict, last_frame: bytes | None = None) -> dict:
    body = {
        "ok": True,
        "kind": "video",
        "mime": "video/mp4",
        "data": _b64(data),
        "width": int(job.get("width") or 0),
        "height": int(job.get("height") or 0),
        "seed": int(job.get("seed") or 0),
    }
    if last_frame:
        body["lastFrame"] = _b64(last_frame)
    return body


def _fail(message: str, status: int = 200) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status)


@app.get("/health")
def health() -> JSONResponse:
    if os.environ.get("LOCAL_MOCK") == "1" or ComfyClient().healthy():
        return JSONResponse({"ok": True})
    return JSONResponse({"ok": False}, status_code=503)


@app.get("/models")
def models() -> JSONResponse:
    return JSONResponse(model_status())


@app.on_event("startup")
def _startup() -> None:
    prefetch_default()


@app.post("/generate")
async def generate(request: Request) -> JSONResponse:
    payload = await request.json()
    if isinstance(payload, dict) and "input" in payload and "task" not in payload:
        payload = payload["input"]
    if not isinstance(payload, dict):
        return _fail("ジョブの形式が違います")
    try:
        if os.environ.get("LOCAL_MOCK") == "1":
            return JSONResponse(_mock(payload))
        ensure_models(payload)
        return JSONResponse(run_job(payload))
    except (ComfyJobError, WorkflowError, ChainError, ModelError, ValueError) as exc:
        return _fail(str(exc))
    except Exception:
        return _fail("生成に失敗しました", status=500)


def _mock(job: dict) -> dict:
    if job.get("task") == "t2i":
        return {
            "ok": True,
            "kind": "image",
            "mime": "image/jpeg",
            "data": _b64(_mock_still()),
            "width": int(job.get("width") or 64),
            "height": int(job.get("height") or 64),
            "seed": int(job.get("seed") or 0),
        }
    frame = _mock_still() if job.get("returnLastFrame") else None
    return _video_payload(_mock_clip(), job, frame)


def run_job(job: dict) -> dict:
    task = job.get("task")
    if task == "concat":
        return _concat(job)
    if task == "t2i":
        return _still(job)
    if task == "i2v" and job.get("chain") and int(job.get("segments") or 1) > 1:
        return _chain_in_one_job(job)
    if task == "i2v":
        return _segment_response(job)
    raise WorkflowError("未知のタスクです")


def _still(job: dict) -> dict:
    client = ComfyClient()
    started = time.time()
    prompt_id = client.submit(prepare(job))
    client.wait(prompt_id)
    path = client.newest_output(started)
    try:
        image = Image.open(path).convert("RGB")
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=90)
        data = buffer.getvalue()
    finally:
        path.unlink(missing_ok=True)
    return {
        "ok": True,
        "kind": "image",
        "mime": "image/jpeg",
        "data": _b64(data),
        "width": int(job["width"]),
        "height": int(job["height"]),
        "seed": int(job["seed"]),
    }


def _render_segment(job: dict, image_bytes: bytes) -> Path:
    if not image_bytes:
        raise WorkflowError("動画にする画像がありません")
    client = ComfyClient()
    name = f"nocturne-{uuid.uuid4().hex}.png"
    client.upload_image(image_bytes, name)
    started = time.time()
    prompt_id = client.submit(prepare(job, name))
    client.wait(prompt_id)
    produced = client.newest_output(started)
    WORK.mkdir(parents=True, exist_ok=True)
    local = WORK / f"{uuid.uuid4().hex}.mp4"
    try:
        local.write_bytes(fit_mp4(produced, SEGMENT_LIMIT))
    finally:
        produced.unlink(missing_ok=True)
    return local


def _segment_response(job: dict) -> dict:
    local = _render_segment(job, _decode(job.get("imageBase64") or ""))
    try:
        frame = None
        if job.get("returnLastFrame"):
            jpeg = local.with_suffix(".jpg")
            extract_last_frame(local, jpeg)
            frame = jpeg.read_bytes()
            jpeg.unlink(missing_ok=True)
        return _video_payload(local.read_bytes(), job, frame)
    finally:
        local.unlink(missing_ok=True)


def _concat(job: dict) -> dict:
    clips = job.get("clips") or []
    if not isinstance(clips, list) or len(clips) < 2 or len(clips) > 3:
        raise WorkflowError("結合するクリップは2本か3本です")
    WORK.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    dest: Path | None = None
    try:
        for clip in clips:
            raw = _decode(clip)
            if len(raw) > 8_000_000:
                raise WorkflowError("クリップが大きすぎます")
            path = WORK / f"{uuid.uuid4().hex}.mp4"
            path.write_bytes(raw)
            paths.append(path)
        dest = WORK / f"{uuid.uuid4().hex}-joined.mp4"
        concat_videos(paths, dest)
        return _video_payload(fit_mp4(dest, OUTPUT_LIMIT), job)
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
        if dest:
            dest.unlink(missing_ok=True)


def _chain_in_one_job(job: dict) -> dict:
    """One queue job: 5s clip, last frame, next 5s clip, then ffmpeg concat."""
    segments = int(job.get("segments") or 1)
    image = _decode(job.get("imageBase64") or "")
    paths: list[Path] = []
    dest: Path | None = None
    try:
        for index in range(1, segments + 1):
            piece = dict(job)
            piece.update(
                {
                    "segmentIndex": index,
                    "segmentCount": segments,
                    "segmentSeconds": 5,
                    "segments": 1,
                    "chain": False,
                    "seed": int(job.get("seed") or 0) + index - 1,
                }
            )
            local = _render_segment(piece, image)
            paths.append(local)
            if index < segments:
                frame = local.with_suffix(".jpg")
                extract_last_frame(local, frame)
                image = frame.read_bytes()
                frame.unlink(missing_ok=True)
        if len(paths) == 1:
            return _video_payload(paths[0].read_bytes(), job)
        dest = WORK / f"{uuid.uuid4().hex}-joined.mp4"
        concat_videos(paths, dest)
        return _video_payload(fit_mp4(dest, OUTPUT_LIMIT), job)
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
        if dest:
            dest.unlink(missing_ok=True)
