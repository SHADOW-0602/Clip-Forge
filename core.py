from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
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
