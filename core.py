from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse


SUPPORTED_QUALITIES = {
    "Best available": None,
    "4K (2160p)": 2160,
    "2K (1440p)": 1440,
    "Full HD (1080p)": 1080,
    "HD (720p)": 720,
    "SD (480p)": 480,
}

SUPPORTED_BROWSERS = {
    "Chrome": "chrome",
    "Edge": "edge",
    "Firefox": "firefox",
    "Brave": "brave",
    "Opera": "opera",
}

OUTPUT_COMBINED = "combined"
OUTPUT_VIDEO_ONLY = "video_only"
OUTPUT_AUDIO_ONLY = "audio_only"
OUTPUT_MODES = {OUTPUT_COMBINED, OUTPUT_VIDEO_ONLY, OUTPUT_AUDIO_ONLY}

# UI-only mode: download the audio track, then split it into six stems.
OUTPUT_STEMS = "stems"

# UI-only mode: upload a video, then save its audio and silent video separately.
OUTPUT_SPLIT_AV = "split_av"

STEM_MODEL = "htdemucs_6s"
STEM_ORDER = ("vocals", "drums", "bass", "guitar", "piano", "other")
UPLOAD_AUDIO_SUFFIXES = (
    ".mp3",
    ".wav",
    ".flac",
    ".m4a",
    ".ogg",
    ".opus",
    ".aac",
    ".wma",
)
UPLOAD_VIDEO_SUFFIXES = (
    ".mp4",
    ".mkv",
    ".mov",
    ".webm",
    ".avi",
    ".m4v",
    ".mpg",
    ".mpeg",
    ".ts",
    ".flv",
    ".wmv",
)
STEM_LABELS = {
    "vocals": "Vocals",
    "drums": "Drums",
    "bass": "Bass",
    "guitar": "Guitar",
    "piano": "Piano",
    "other": "Other",
}


class DownloaderError(RuntimeError):
    """A user-facing media downloader error."""


@dataclass(frozen=True)
class MediaInfo:
    title: str
    uploader: str
    duration: int | None
    thumbnail: str | None
    webpage_url: str
    extractor: str
    max_height: int | None
    is_live: bool


@dataclass(frozen=True)
class StemSet:
    track_name: str
    stems: dict[str, Path]
    directory: Path


@dataclass(frozen=True)
class SplitMedia:
    title: str
    audio: Path
    video: Path
    directory: Path


def validate_url(value: str) -> str:
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise DownloaderError("Enter a complete http:// or https:// media URL.")
    return url


def safe_filename(value: str, fallback: str = "download") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    return cleaned[:180] or fallback


def format_selector(quality: str, output_mode: str) -> str:
    if output_mode not in OUTPUT_MODES:
        raise DownloaderError(f"Unknown output mode: {output_mode}")
    if output_mode == OUTPUT_AUDIO_ONLY:
        return "bestaudio[ext=m4a]/bestaudio/best"

    max_height = SUPPORTED_QUALITIES.get(quality)
    height_filter = f"[height<={max_height}]" if max_height else ""

    if output_mode == OUTPUT_VIDEO_ONLY:
        return (
            f"bestvideo[ext=mp4]{height_filter}/"
            f"bestvideo{height_filter}/"
            f"best{height_filter}"
        )

    return (
        f"bestvideo[ext=mp4]{height_filter}+bestaudio[ext=m4a]/"
        f"bestvideo{height_filter}+bestaudio/"
        f"best[ext=mp4]{height_filter}/"
        f"best{height_filter}/best"
    )


def human_duration(seconds: int | None) -> str:
    if not seconds:
        return "Unknown"
    hours, remainder = divmod(int(seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def human_bytes(value: float | int | None) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def discover_stems(directory: Path) -> dict[str, Path]:
    """Map Demucs output files in ``directory`` onto the six stem names."""
    found: dict[str, Path] = {}
    for path in sorted(Path(directory).rglob("*.mp3")):
        if path.stem.lower() in STEM_ORDER and path.stem.lower() not in found:
            found[path.stem.lower()] = path
    missing = [stem for stem in STEM_ORDER if stem not in found]
    if missing:
        raise DownloaderError(
            "Stem separation finished without these stems: "
            f"{', '.join(missing)}."
        )
    return {stem: found[stem] for stem in STEM_ORDER}


def stems_zip_bytes(stems: dict[str, Path], *, prefix: str = "") -> bytes:
    """Build an in-memory ZIP of the stem files, ordered by ``STEM_ORDER``."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for stem in STEM_ORDER:
            path = stems.get(stem)
            if path is None:
                continue
            archive.write(path, f"{prefix}{path.stem}{path.suffix}")
    return buffer.getvalue()


def cleanup_dir(path: Path | None) -> None:
    """Best-effort removal of a temporary job directory."""
    if path is None:
        return
    shutil.rmtree(Path(path), ignore_errors=True)


def _save_upload(
    data: bytes,
    filename: str,
    suffixes: tuple[str, ...],
    suffix_message: str,
) -> Path:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in suffixes:
        raise DownloaderError(suffix_message)
    if not data:
        raise DownloaderError("The uploaded file is empty.")
    job_dir = Path(tempfile.mkdtemp(prefix="clipforge-upload-"))
    name = safe_filename(Path(filename).stem, fallback="upload")
    path = job_dir / f"{name}{suffix}"
    path.write_bytes(data)
    return path


def save_uploaded_audio(data: bytes, filename: str) -> Path:
    """Write an uploaded audio file to a temporary job directory."""
    return _save_upload(
        data,
        filename,
        UPLOAD_AUDIO_SUFFIXES,
        "Upload an audio file: MP3, WAV, FLAC, M4A, OGG, OPUS, AAC or WMA.",
    )


def save_uploaded_media(data: bytes, filename: str) -> Path:
    """Write an uploaded video file to a temporary job directory."""
    return _save_upload(
        data,
        filename,
        UPLOAD_VIDEO_SUFFIXES,
        "Upload a video file: MP4, MKV, MOV, WEBM, AVI, M4V, MPG, TS, FLV or WMV.",
    )


def ffmpeg_binary() -> str:
    """Return a usable FFmpeg executable, preferring the system install."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError) as exc:
        raise DownloaderError(
            "FFmpeg is required to separate audio and video. Install FFmpeg "
            "and make sure it is available on PATH."
        ) from exc


def _run_ffmpeg(arguments: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [ffmpeg_binary(), "-hide_banner", "-y", *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise DownloaderError(f"FFmpeg could not be started: {exc}") from exc


# Video codecs that FFmpeg can put in MP4 without re-encoding and that browsers
# play from an <video> tag. Anything else (VP8/VP9 in WebM, Theora, …) is
# transcoded to H.264 instead, because a VP9-in-MP4 file is not portable.
MP4_COPY_VIDEO_CODECS = frozenset(
    {"h264", "hevc", "mpeg4", "mpeg2video", "mjpeg", "av1"}
)


def _probe_media(source: Path) -> tuple[bool, bool, str | None]:
    """Return ``(has_video, has_audio, video_codec)`` for ``source``."""
    details = _run_ffmpeg(["-i", str(source)]).stderr or ""
    match = re.search(r"Stream #.*?Video: ([A-Za-z0-9_]+)", details)
    video_codec = match.group(1).lower() if match else None
    return "Video:" in details, "Audio:" in details, video_codec


def split_audio_video(source: Path) -> SplitMedia:
    """Save the audio track and the silent video track of ``source`` separately."""
    source = Path(source)
    if not source.is_file():
        raise DownloaderError("The uploaded video file could not be found.")

    has_video, has_audio, video_codec = _probe_media(source)
    if not has_video and not has_audio:
        raise DownloaderError(
            "FFmpeg could not read an audio or video track from that file. "
            f"Details: {details[-250:]}"
        )
    if not has_video:
        raise DownloaderError(
            "That file has no video track. Upload a video file to separate its "
            "audio and video."
        )
    if not has_audio:
        raise DownloaderError("That file has no audio track to separate.")

    name = safe_filename(source.stem, fallback="upload")
    audio_path = source.with_name(f"{name} - audio.mp3")
    video_path = source.with_name(f"{name} - video only.mp4")

    audio_result = _run_ffmpeg(
        [
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(audio_path),
        ]
    )
    if audio_result.returncode != 0 or not audio_path.exists():
        audio_path.unlink(missing_ok=True)
        raise DownloaderError(
            "FFmpeg could not extract the audio track. "
            f"Details: {audio_result.stderr[-350:]}"
        )

    video_result = None
    if video_codec in MP4_COPY_VIDEO_CODECS:
        video_result = _run_ffmpeg(
            [
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                "-an",
                "-movflags",
                "+faststart",
                str(video_path),
            ]
        )
    if video_result is None or video_result.returncode != 0 or not video_path.exists():
        # Non-MP4 codecs (VP8/VP9 in WebM, Theora, …) are transcoded to H.264.
        # `-pix_fmt yuv420p` keeps 4:4:4/GBRP sources playable in browsers.
        video_path.unlink(missing_ok=True)
        video_result = _run_ffmpeg(
            [
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-an",
                "-movflags",
                "+faststart",
                str(video_path),
            ]
        )
    if video_result.returncode != 0 or not video_path.exists():
        audio_path.unlink(missing_ok=True)
        raise DownloaderError(
            "FFmpeg could not export the video track. "
            f"Details: {video_result.stderr[-350:]}"
        )

    return SplitMedia(
        title=source.stem,
        audio=audio_path,
        video=video_path,
        directory=source.parent,
    )


def _ffmpeg_command_dir(job_dir: Path) -> Path | None:
    """Return a directory with an ``ffmpeg`` command, if the system lacks one."""
    if shutil.which("ffmpeg"):
        return None
    try:
        import imageio_ffmpeg

        binary = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        return None
    if not binary.is_file():
        return None
    shim_dir = Path(job_dir) / "ffmpeg-bin"
    shim_dir.mkdir(parents=True, exist_ok=True)
    shim = shim_dir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if not shim.exists():
        shutil.copy2(binary, shim)
    return shim_dir


DEMUCS_MISSING_MESSAGE = (
    "Demucs is not installed. Run: pip install -r requirements.txt"
)


def _interpreter_has_demucs(executable: str) -> bool:
    probe = (
        "import importlib.util, sys; "
        "sys.exit(0 if importlib.util.find_spec('demucs') else 1)"
    )
    try:
        result = subprocess.run(
            [executable, "-c", probe],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _venv_python_relative_path() -> Path:
    return Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")


def _demucs_environment(job_dir: Path) -> dict[str, str]:
    """Build the subprocess environment used to run Demucs.

    On Windows a piped stdout/stderr falls back to the ANSI code page (cp1252),
    which raises ``UnicodeEncodeError`` for characters that are common in media
    titles (curly quotes, emoji, CJK). Force UTF-8 for the child's streams.
    """
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONUNBUFFERED"] = "1"
    shim_dir = _ffmpeg_command_dir(job_dir)
    if shim_dir:
        environment["PATH"] = f"{shim_dir}{os.pathsep}{environment.get('PATH', '')}"
    return environment


def demucs_python() -> str:
    """Return an interpreter that has Demucs importable.

    Streamlit can re-launch its server under a base interpreter that lacks the
    project venv, so fall back to the venv's own interpreter before giving up.
    """
    candidates = [sys.executable]
    venv_root = os.environ.get("VIRTUAL_ENV")
    if venv_root:
        candidates.append(str(Path(venv_root) / _venv_python_relative_path()))
    candidates.append(str(Path(__file__).resolve().parent / ".venv" / _venv_python_relative_path()))

    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if Path(candidate).is_file() and _interpreter_has_demucs(candidate):
            return candidate
    raise DownloaderError(DEMUCS_MISSING_MESSAGE)


def separate_stems(
    source: Path,
    *,
    progress: Callable[[str], None] | None = None,
) -> StemSet:
    """Split a local audio file into six stems with Demucs (``htdemucs_6s``)."""
    source = Path(source)
    if not source.is_file():
        raise DownloaderError("The audio file to separate was not found.")

    python = demucs_python()

    job_dir = Path(tempfile.mkdtemp(prefix="clipforge-stems-"))
    environment = _demucs_environment(job_dir)

    command = [
        python,
        "-m",
        "demucs.separate",
        "--mp3",
        "--mp3-bitrate",
        "320",
        "-n",
        STEM_MODEL,
        "-o",
        str(job_dir),
        str(source),
    ]
    tail: deque[str] = deque(maxlen=40)
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            cwd=str(job_dir),
        )
        assert process.stdout is not None
        for line in iter(process.stdout.readline, ""):
            line = line.strip()
            if not line:
                continue
            tail.append(line)
            if progress:
                progress(line)
        process.stdout.close()
        returncode = process.wait()
    except OSError as exc:
        cleanup_dir(job_dir)
        raise DownloaderError(
            f"Demucs could not be started: {exc}"
        ) from exc

    output = " ".join(tail).lower()
    if returncode != 0 or "no module named" in output:
        cleanup_dir(job_dir)
        if "no module named" in output:
            raise DownloaderError(DEMUCS_MISSING_MESSAGE)
        if "unicodeencodeerror" in output or "unicodeencode" in output:
            raise DownloaderError(
                "Stem separation failed while Demucs printed progress for a "
                "track name with unsupported characters. Details: "
                + " ".join(tail)[-350:]
            )
        raise DownloaderError(
            "Stem separation failed. Details: " + " ".join(tail)[-350:]
        )

    try:
        stems = discover_stems(job_dir)
    except DownloaderError:
        cleanup_dir(job_dir)
        raise
    return StemSet(
        track_name=next(iter(stems.values())).parent.name,
        stems=stems,
        directory=job_dir,
    )


class MediaDownloader:
    def __init__(
        self,
        *,
        cookies_file: Path | None = None,
        browser: str | None = None,
    ) -> None:
        self.cookies_file = cookies_file
        self.browser = browser

        # Dynamically add Deno bin path if installed but not on system PATH
        import os
        deno_bin = Path.home() / ".deno" / "bin"
        if deno_bin.exists() and str(deno_bin) not in os.environ.get("PATH", ""):
            os.environ["PATH"] = f"{deno_bin}{os.pathsep}{os.environ.get('PATH', '')}"

    @staticmethod
    def _yt_dlp() -> Any:
        try:
            import yt_dlp
        except ImportError as exc:
            raise DownloaderError(
                "yt-dlp is not installed. Run: pip install -r "
                "requirements.txt"
            ) from exc
        return yt_dlp

    def _auth_options(self) -> dict[str, Any]:
        if self.cookies_file:
            return {"cookiefile": str(self.cookies_file)}
        if self.browser:
            return {"cookiesfrombrowser": (self.browser,)}
        return {}

    @staticmethod
    def _ffmpeg_location() -> str | None:
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            return None

    def inspect(self, url: str) -> MediaInfo:
        yt_dlp = self._yt_dlp()
        validated_url = validate_url(url)
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            **self._auth_options(),
        }
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(validated_url, download=False)
        except Exception as exc:
            raise self._friendly_error(exc) from exc

        if not info:
            raise DownloaderError("No downloadable media was found at that URL.")

        formats = info.get("formats") or []
        heights = [
            item.get("height")
            for item in formats
            if item.get("height") and item.get("vcodec") != "none"
        ]
        return MediaInfo(
            title=info.get("title") or "Untitled media",
            uploader=info.get("uploader") or info.get("channel") or "Unknown creator",
            duration=info.get("duration"),
            thumbnail=info.get("thumbnail"),
            webpage_url=info.get("webpage_url") or url,
            extractor=info.get("extractor_key") or info.get("extractor") or "Web",
            max_height=max(heights) if heights else None,
            is_live=bool(info.get("is_live")),
        )

    def download(
        self,
        url: str,
        *,
        quality: str,
        output_mode: str = OUTPUT_COMBINED,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> Path:
        yt_dlp = self._yt_dlp()
        validated_url = validate_url(url)
        job_dir = Path(tempfile.mkdtemp(prefix="clipforge-"))
        output_template = str(job_dir / "%(title).180B [%(id)s].%(ext)s")

        def hook(status: dict[str, Any]) -> None:
            if progress:
                progress(status)

        options: dict[str, Any] = {
            "format": format_selector(quality, output_mode),
            "outtmpl": output_template,
            "noplaylist": True,
            "progress_hooks": [hook],
            "restrictfilenames": False,
            "windowsfilenames": True,
            "continuedl": True,
            "retries": 5,
            "fragment_retries": 5,
            "concurrent_fragment_downloads": 4,
            "quiet": True,
            "no_warnings": True,
            **self._auth_options(),
        }
        ffmpeg_location = self._ffmpeg_location()
        if ffmpeg_location:
            options["ffmpeg_location"] = ffmpeg_location

        if output_mode == OUTPUT_AUDIO_ONLY:
            options["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
        else:
            options.update(
                {
                    "merge_output_format": "mp4",
                    "postprocessors": [
                        {
                            "key": "FFmpegVideoRemuxer",
                            "preferedformat": "mp4",
                        }
                    ],
                }
            )

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(validated_url, download=True)
                prepared = Path(ydl.prepare_filename(info))
                possible = (
                    prepared.with_suffix(".mp3")
                    if output_mode == OUTPUT_AUDIO_ONLY
                    else prepared.with_suffix(".mp4")
                )
                if possible.exists():
                    output_path = possible
                else:
                    files = [
                        path
                        for path in job_dir.iterdir()
                        if path.is_file()
                        and path.suffix not in {".part", ".ytdl", ".temp"}
                    ]
                    if not files:
                        raise DownloaderError(
                            "The download finished, but its output file was not found."
                        )
                    output_path = max(files, key=lambda path: path.stat().st_mtime)

                if output_mode == OUTPUT_VIDEO_ONLY:
                    return self._strip_audio(output_path)
                return output_path
        except Exception as exc:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise self._friendly_error(exc) from exc

    def download_audio_for_separation(
        self,
        url: str,
        *,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> Path:
        """Download the best audio stream as 44.1 kHz stereo WAV for separation."""
        yt_dlp = self._yt_dlp()
        validated_url = validate_url(url)
        job_dir = Path(tempfile.mkdtemp(prefix="clipforge-audio-"))
        output_template = str(job_dir / "%(title).180B [%(id)s].%(ext)s")

        def hook(status: dict[str, Any]) -> None:
            if progress:
                progress(status)

        options: dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": output_template,
            "noplaylist": True,
            "progress_hooks": [hook],
            "restrictfilenames": False,
            "windowsfilenames": True,
            "continuedl": True,
            "retries": 5,
            "fragment_retries": 5,
            "concurrent_fragment_downloads": 4,
            "quiet": True,
            "no_warnings": True,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "wav",
                    "preferredquality": "0",
                }
            ],
            "postprocessor_args": {"extractaudio": ["-ar", "44100", "-ac", "2"]},
            **self._auth_options(),
        }
        ffmpeg_location = self._ffmpeg_location()
        if ffmpeg_location:
            options["ffmpeg_location"] = ffmpeg_location

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(validated_url, download=True)
                prepared = Path(ydl.prepare_filename(info)).with_suffix(".wav")
                if prepared.exists():
                    return prepared
                files = [
                    path
                    for path in job_dir.iterdir()
                    if path.is_file() and path.suffix.lower() == ".wav"
                ]
                if not files:
                    raise DownloaderError(
                        "The audio track could not be prepared for separation."
                    )
                return max(files, key=lambda path: path.stat().st_mtime)
        except Exception as exc:
            cleanup_dir(job_dir)
            raise self._friendly_error(exc) from exc

    def _strip_audio(self, source: Path) -> Path:
        ffmpeg = self._ffmpeg_location()
        if not ffmpeg:
            raise DownloaderError("FFmpeg is required to create a video-only file.")
        output = source.with_name(f"{source.stem} - video only.mp4")
        result = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                "-an",
                str(output),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not output.exists():
            raise DownloaderError(
                "FFmpeg could not create the video-only file. "
                f"Details: {result.stderr[-250:]}"
            )
        if output != source:
            source.unlink(missing_ok=True)
        return output

    @staticmethod
    def _friendly_error(exc: Exception) -> DownloaderError:
        if isinstance(exc, DownloaderError):
            return exc
        message = str(exc)
        lower = message.lower()
        if "ffmpeg" in lower:
            return DownloaderError(
                "FFmpeg is required to merge 4K video and audio. Install FFmpeg "
                "and make sure it is available on PATH."
            )
        if any(term in lower for term in ("login", "cookies", "sign in", "private", "forbidden", "403")):
            # Provide clearer guidance when Chrome cookie extraction fails.
            if "chrome cookie database" in lower:
                return DownloaderError(
                    "Failed to copy Chrome cookie database. "
                    "Try selecting Edge in the 'Use browser session' option or upload a cookies.txt file."
                )
            return DownloaderError(
                "This media needs an authenticated session or was blocked (HTTP 403 Forbidden). "
                "Try choosing your browser (Chrome or Edge) or uploading a cookies.txt exported from an account that can view it."
            )
        if any(term in lower for term in ("drm", "encrypted")):
            return DownloaderError("DRM-protected media is not supported.")
        if "unsupported url" in lower:
            return DownloaderError("That website or URL is not supported.")
        return DownloaderError(
            "The site refused or could not complete the request. Details: "
            f"{message[-350:]}"
        )
