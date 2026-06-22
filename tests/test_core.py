import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import unittest

from core import (
    DownloaderError,
    OUTPUT_AUDIO_ONLY,
    OUTPUT_COMBINED,
    OUTPUT_VIDEO_ONLY,
    format_selector,
    human_bytes,
    human_duration,
    safe_filename,
    validate_url,
)


class CoreTests(unittest.TestCase):
    def test_validate_url_accepts_https(self):
        self.assertEqual(
            validate_url(" https://youtu.be/example "),
            "https://youtu.be/example",
        )

    def test_validate_url_rejects_non_web_url(self):
        with self.assertRaises(DownloaderError):
            validate_url("file:///secret.txt")

    def test_validate_url_rejects_missing_host(self):
        with self.assertRaises(DownloaderError):
            validate_url("https://")

    def test_format_selector_limits_video_height(self):
        selector = format_selector("4K (2160p)", OUTPUT_COMBINED)
        self.assertIn("height<=2160", selector)
        self.assertIn("bestaudio", selector)

    def test_audio_selector(self):
        selector = format_selector("Best available", OUTPUT_AUDIO_ONLY)
        self.assertIn("bestaudio", selector)

    def test_video_only_selector_does_not_add_audio(self):
        selector = format_selector("Full HD (1080p)", OUTPUT_VIDEO_ONLY)
        self.assertIn("bestvideo", selector)
        self.assertNotIn("+bestaudio", selector)

    def test_display_helpers(self):
        self.assertEqual(human_duration(65), "1:05")
        self.assertEqual(human_bytes(1024), "1.0 KB")
        self.assertEqual(safe_filename('bad:name?.mp4'), "bad_name_.mp4")


if __name__ == "__main__":
    unittest.main()
