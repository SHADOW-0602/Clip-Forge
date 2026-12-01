import io
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import (
    DownloaderError,
    OUTPUT_AUDIO_ONLY,
    OUTPUT_COMBINED,
    OUTPUT_STEMS,
    OUTPUT_VIDEO_ONLY,
    STEM_LABELS,
    STEM_MODEL,
    STEM_ORDER,
    _demucs_environment,
    cleanup_dir,
    discover_stems,
    ffmpeg_binary,
    format_selector,
    human_bytes,
    human_duration,
    safe_filename,
    save_uploaded_audio,
    save_uploaded_media,
    split_audio_video,
    stems_zip_bytes,
    validate_url,
)


def write_stems(root: Path, stems: tuple[str, ...] = STEM_ORDER) -> Path:
    track = root / "separated" / STEM_MODEL / "My Song"
    track.mkdir(parents=True)
    for stem in stems:
        (track / f"{stem}.mp3").write_bytes(b"audio")
    return track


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

    def test_stems_cover_six_sources(self):
        self.assertEqual(
            STEM_ORDER, ("vocals", "drums", "bass", "guitar", "piano", "other")
        )
        self.assertEqual(tuple(STEM_LABELS), STEM_ORDER)

    def test_format_selector_rejects_stems_mode(self):
        self.assertNotIn(OUTPUT_STEMS, {"combined", "video_only", "audio_only"})
        with self.assertRaises(DownloaderError):
            format_selector("Best available", OUTPUT_STEMS)

    def test_discover_stems_reads_demucs_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            track = write_stems(Path(tmp))
            stems = discover_stems(Path(tmp))
        self.assertEqual(tuple(stems), STEM_ORDER)
        self.assertEqual(stems["guitar"].name, "guitar.mp3")
        self.assertEqual(stems["guitar"].parent, track)

    def test_discover_stems_reports_missing_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_stems(Path(tmp), stems=("vocals", "drums"))
            with self.assertRaises(DownloaderError):
                discover_stems(Path(tmp))

    def test_save_uploaded_audio_writes_mp3(self):
        path = save_uploaded_audio(b"audio-bytes", "My Track.mp3")
        try:
            self.assertEqual(path.read_bytes(), b"audio-bytes")
            self.assertEqual(path.name, "My Track.mp3")
            self.assertEqual(path.suffix, ".mp3")
        finally:
            cleanup_dir(path.parent)

    def test_save_uploaded_audio_rejects_non_audio(self):
        with self.assertRaises(DownloaderError):
            save_uploaded_audio(b"data", "notes.txt")

    def test_save_uploaded_audio_rejects_empty_file(self):
        with self.assertRaises(DownloaderError):
            save_uploaded_audio(b"", "empty.mp3")

    def test_demucs_environment_forces_utf8_streams(self):
        with tempfile.TemporaryDirectory() as tmp:
            environment = _demucs_environment(Path(tmp))
        self.assertEqual(environment["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(environment["PYTHONUTF8"], "1")

    def test_save_uploaded_media_writes_video(self):
        path = save_uploaded_media(b"video-bytes", "My Clip.MP4")
        try:
            self.assertEqual(path.read_bytes(), b"video-bytes")
            self.assertEqual(path.name, "My Clip.mp4")
            self.assertEqual(path.suffix, ".mp4")
        finally:
            cleanup_dir(path.parent)

    def test_save_uploaded_media_rejects_audio_extension(self):
        with self.assertRaises(DownloaderError):
            save_uploaded_media(b"data", "song.mp3")

    def test_stems_zip_contains_six_tracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_stems(Path(tmp))
            payload = stems_zip_bytes(discover_stems(Path(tmp)), prefix="Track - ")
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertEqual(
                sorted(archive.namelist()),
                sorted(f"Track - {stem}.mp3" for stem in STEM_ORDER),
            )


def make_video(path: Path) -> None:
    subprocess.run(
        [
            ffmpeg_binary(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=10:duration=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        check=True,
    )


def make_audio(path: Path) -> None:
    subprocess.run(
        [
            ffmpeg_binary(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "libmp3lame",
            str(path),
        ],
        check=True,
    )


def make_webm(path: Path) -> None:
    subprocess.run(
        [
            ffmpeg_binary(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=10:duration=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:v",
            "libvpx-vp9",
            "-b:v",
            "200k",
            "-c:a",
            "libopus",
            "-shortest",
            str(path),
        ],
        check=True,
    )


def make_silent_video(path: Path) -> None:
    subprocess.run(
        [
            ffmpeg_binary(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=10:duration=1",
            "-c:v",
            "mpeg4",
            "-an",
            str(path),
        ],
        check=True,
    )


def stream_description(path: Path) -> str:
    result = subprocess.run(
        [ffmpeg_binary(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
    )
    return result.stderr


class SplitAudioVideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._fixtures = tempfile.TemporaryDirectory()
        fixtures = Path(cls._fixtures.name)
        cls.video = fixtures / "sample clip.mp4"
        make_video(cls.video)
        cls.audio = fixtures / "voice.mp3"
        make_audio(cls.audio)
        cls.webm = fixtures / "vp9 clip.webm"
        make_webm(cls.webm)
        cls.silent = fixtures / "silent clip.mp4"
        make_silent_video(cls.silent)

    @classmethod
    def tearDownClass(cls):
        cls._fixtures.cleanup()

    def test_split_writes_audio_and_silent_video(self):
        work = Path(tempfile.mkdtemp(prefix="clipforge-split-test-"))
        try:
            source = work / "sample clip.mp4"
            shutil.copy2(self.video, source)
            split = split_audio_video(source)
            self.assertEqual(split.directory, work)
            self.assertEqual(split.title, "sample clip")
            self.assertEqual(split.audio.name, "sample clip - audio.mp3")
            self.assertEqual(split.video.name, "sample clip - video only.mp4")
            self.assertGreater(split.audio.stat().st_size, 0)
            self.assertGreater(split.video.stat().st_size, 0)
            self.assertEqual(split.video.read_bytes()[4:8], b"ftyp")
        finally:
            cleanup_dir(work)

    def test_split_rejects_audio_only_file(self):
        work = Path(tempfile.mkdtemp(prefix="clipforge-split-test-"))
        try:
            source = work / "voice.mp3"
            shutil.copy2(self.audio, source)
            with self.assertRaises(DownloaderError):
                split_audio_video(source)
        finally:
            cleanup_dir(work)

    def test_split_reencodes_vp9_webm_to_h264(self):
        work = Path(tempfile.mkdtemp(prefix="clipforge-split-test-"))
        try:
            source = work / "vp9 clip.webm"
            shutil.copy2(self.webm, source)
            split = split_audio_video(source)
            description = stream_description(split.video)
            self.assertIn("Video: h264", description)
            self.assertNotIn("Video: vp9", description)
            self.assertNotIn("Audio:", description)
            self.assertGreater(split.audio.stat().st_size, 0)
            self.assertEqual(split.video.read_bytes()[4:8], b"ftyp")
        finally:
            cleanup_dir(work)

    def test_split_rejects_silent_video(self):
        work = Path(tempfile.mkdtemp(prefix="clipforge-split-test-"))
        try:
            source = work / "silent clip.mp4"
            shutil.copy2(self.silent, source)
            with self.assertRaises(DownloaderError) as raised:
                split_audio_video(source)
            self.assertIn("no audio track", str(raised.exception))
            self.assertEqual([p.name for p in work.iterdir()], ["silent clip.mp4"])
        finally:
            cleanup_dir(work)

    def test_split_rejects_missing_file(self):
        with self.assertRaises(DownloaderError):
            split_audio_video(Path("does-not-exist.mp4"))


if __name__ == "__main__":
    unittest.main()
