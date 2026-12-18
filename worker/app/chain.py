"""FFmpeg steps that turn 5-second clips into one 10 or 15 second video."""

from __future__ import annotations

import subprocess
from pathlib import Path


class ChainError(RuntimeError):
    pass


def run_ffmpeg(args: list[str]) -> None:
    try:
        completed = subprocess.run(args, check=False, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise ChainError("ffmpeg が見つかりません") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else "ffmpeg が失敗しました"
        raise ChainError(tail)


def extract_last_frame(video: Path, dest: Path) -> None:
    """Overwrite one JPEG until the final frame remains."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video),
            "-update",
            "1",
            "-q:v",
            "2",
            str(dest),
        ]
    )
    if not dest.is_file() or dest.stat().st_size == 0:
        raise ChainError("末尾フレームを取り出せませんでした")


def concat_videos(paths: list[Path], dest: Path, crf: int = 28) -> None:
    if len(paths) < 2:
        raise ChainError("結合には2本以上のクリップが必要です")
    dest.parent.mkdir(parents=True, exist_ok=True)
    list_path = dest.with_suffix(".txt")
    lines = []
    for path in paths:
        escaped = path.resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            str(crf),
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            "-an",
            str(dest),
        ]
    )
    list_path.unlink(missing_ok=True)
    if not dest.is_file() or dest.stat().st_size == 0:
        raise ChainError("クリップを結合できませんでした")


def compress_mp4(src: Path, dest: Path, crf: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            str(crf),
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            "-an",
            str(dest),
        ]
    )


def fit_mp4(src: Path, limit_bytes: int) -> bytes:
    """Re-encode until the file fits Salad's JSON output cap, with room for base64."""
    best = src.read_bytes()
    if _encoded_size(best) <= limit_bytes:
        return best
    for crf in (30, 34, 38, 42):
        dest = src.with_name(f"{src.stem}-crf{crf}.mp4")
        compress_mp4(src, dest, crf)
        data = dest.read_bytes()
        dest.unlink(missing_ok=True)
        best = data
        if _encoded_size(data) <= limit_bytes:
            return data
    raise ChainError("出力が Salad の 10MB 制限を超えています。秒数を短くしてください。")


def _encoded_size(raw: bytes) -> int:
    return 4 * ((len(raw) + 2) // 3)
