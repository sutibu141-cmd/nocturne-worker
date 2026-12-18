import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.chain import concat_videos, extract_last_frame


def _clip(folder: Path, name: str, color: str) -> Path:
    dest = folder / name
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=160x96:d=1",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(dest),
        ],
        check=True,
        capture_output=True,
    )
    return dest


class ChainTests(unittest.TestCase):
    def setUp(self) -> None:
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg is required")
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_last_frame_then_concat_three_segments(self) -> None:
        clips = [
            _clip(self.folder, "a.mp4", "red"),
            _clip(self.folder, "b.mp4", "green"),
            _clip(self.folder, "c.mp4", "blue"),
        ]
        frame = self.folder / "last.jpg"
        extract_last_frame(clips[0], frame)
        self.assertGreater(frame.stat().st_size, 100)

        joined = self.folder / "joined.mp4"
        concat_videos(clips, joined)
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(joined),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        duration = float(probe.stdout.strip())
        self.assertGreater(duration, 2.5)
        self.assertLess(duration, 3.6)


if __name__ == "__main__":
    unittest.main()
