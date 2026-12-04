from __future__ import annotations

import html
import shutil
import sys
import tempfile
import time
from pathlib import Path

import streamlit as st

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import (  # noqa: E402
    OUTPUT_AUDIO_ONLY,
    OUTPUT_COMBINED,
    OUTPUT_SPLIT_AV,
    OUTPUT_STEMS,
    OUTPUT_VIDEO_ONLY,
    SUPPORTED_BROWSERS,
    STEM_LABELS,
    STEM_ORDER,
    SUPPORTED_QUALITIES,
    UPLOAD_AUDIO_SUFFIXES,
    UPLOAD_VIDEO_SUFFIXES,
    DownloaderError,
    MediaDownloader,
    SplitMedia,
    StemSet,
    cleanup_dir,
    human_bytes,
    human_duration,
    safe_filename,
    save_uploaded_audio,
    save_uploaded_media,
    separate_stems,
    split_audio_video,
    stems_zip_bytes,
)


st.set_page_config(
    page_title="ClipForge — 4K Video Downloader",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
      .stApp {
        background:
          radial-gradient(circle at 15% 0%, rgba(125, 71, 255, .18), transparent 28rem),
          radial-gradient(circle at 85% 15%, rgba(0, 212, 255, .12), transparent 25rem),
          #090b12;
        color: #f7f7fb;
      }
      .block-container { max-width: 1080px; padding-top: 3rem; }
      h1 { letter-spacing: -0.05em; font-size: clamp(2.8rem, 7vw, 5.3rem) !important; }
      .eyebrow {
        color: #a99aff; font-weight: 750; text-transform: uppercase;
        letter-spacing: .18em; font-size: .78rem;
      }
      .hero-copy { color: #a7abb8; max-width: 680px; font-size: 1.08rem; }
      .glass {
        border: 1px solid rgba(255,255,255,.11);
        background: rgba(18, 20, 31, .72);
        backdrop-filter: blur(18px);
        border-radius: 22px;
        padding: 1.4rem 1.5rem;
        box-shadow: 0 24px 70px rgba(0,0,0,.28);
      }
      .media-title { font-size: 1.28rem; font-weight: 750; margin-bottom: .25rem; }
      .muted { color: #9398a8; }
      .pill {
        display: inline-block; padding: .28rem .6rem; border-radius: 999px;
        background: rgba(169,154,255,.12); color: #c8beff; margin: .4rem .3rem 0 0;
        font-size: .78rem; border: 1px solid rgba(169,154,255,.2);
      }
      div.stButton > button, div.stDownloadButton > button {
        border-radius: 13px; min-height: 3rem; font-weight: 720;
      }
      div.stButton > button[kind="primary"], div.stDownloadButton > button[kind="primary"] {
        background: linear-gradient(100deg, #7657ff, #a445ff);
        border: 0;
      }
      [data-testid="stFileUploaderDropzone"] {
        background: rgba(255,255,255,.035);
        border-color: rgba(255,255,255,.12);
      }
      footer { visibility: hidden; }
    </style>
    """,
    unsafe_allow_html=True,
)





def save_cookie_upload(uploaded_file) -> Path | None:
    if uploaded_file is None:
        return None
    cookie_dir = Path(tempfile.mkdtemp(prefix="clipforge-cookies-"))
    cookie_path = cookie_dir / "cookies.txt"
    cookie_path.write_bytes(uploaded_file.getvalue())
    return cookie_path


def progress_callback(status: dict) -> None:
    if status.get("status") == "downloading":
        total = status.get("total_bytes") or status.get("total_bytes_estimate")
        downloaded = status.get("downloaded_bytes", 0)
        fraction = min(downloaded / total, 1.0) if total else 0.0
        st.session_state.progress_bar.progress(
            fraction,
            text=(
                f"Downloading {human_bytes(downloaded)} / {human_bytes(total)}"
                f"  •  {status.get('_speed_str', 'calculating speed')}"
            ),
        )
    elif status.get("status") == "finished":
        st.session_state.progress_bar.progress(
            1.0, text="Download complete — preparing your file…"
        )


def render_stem_grid(stem_set: StemSet, title: str) -> None:
    prefix = safe_filename(title, fallback="clipforge")
    st.write("")
    st.markdown("#### Stems")
    for start in range(0, len(STEM_ORDER), 3):
        columns = st.columns(3)
        for column, stem in zip(columns, STEM_ORDER[start : start + 3]):
            path = stem_set.stems.get(stem)
            if path is None:
                continue
            with column:
                st.markdown(f"**{STEM_LABELS[stem]}**")
                st.audio(str(path), format="audio/mpeg")
                st.download_button(
                    f"Download {STEM_LABELS[stem]}",
                    data=path.read_bytes(),
                    file_name=f"{prefix} - {stem}.mp3",
                    mime="audio/mpeg",
                    key=f"stem-download-{stem}",
                    use_container_width=True,
                )
    st.write("")
    st.download_button(
        "Download all 6 stems (.zip)",
        data=stems_zip_bytes(stem_set.stems, prefix=f"{prefix} - "),
        file_name=f"{prefix} - 6 stems.zip",
        mime="application/zip",
        type="primary",
        use_container_width=True,
        key="stem-download-zip",
    )


def render_split_media(split: SplitMedia) -> None:
    prefix = safe_filename(split.title, fallback="clipforge")
    st.write("")
    audio_col, video_col = st.columns(2, gap="large")
    with audio_col:
        st.markdown("#### Audio track")
        st.audio(str(split.audio), format="audio/mpeg")
        st.download_button(
            "Download audio (.mp3)",
            data=split.audio.read_bytes(),
            file_name=f"{prefix} - audio.mp3",
            mime="audio/mpeg",
            type="primary",
            use_container_width=True,
            key="split-audio-download",
        )
    with video_col:
        st.markdown("#### Video track")
        st.video(str(split.video))
        st.download_button(
            "Download video (.mp4, no audio)",
            data=split.video.read_bytes(),
            file_name=f"{prefix} - video only.mp4",
            mime="video/mp4",
            type="primary",
            use_container_width=True,
            key="split-video-download",
        )


st.markdown('<div class="eyebrow">Fast · private · no watermark added</div>', unsafe_allow_html=True)
st.title("Save the moment.\nKeep every pixel.")
st.markdown(
    """
    <div class="hero-copy">
      Download videos, YouTube Shorts, and reels in the best available quality—
      including 4K when the source provides it.
    </div>
    """,
    unsafe_allow_html=True,
)

st.write("")
url = st.text_input(
    "Media URL",
    placeholder="Paste a YouTube, Instagram, or reel URL…",
    label_visibility="collapsed",
)

access_mode = st.selectbox(
    "Access",
    ["Public media", "Use browser session", "Upload cookies.txt"],
    help="Use your own authenticated session for media your account can view (needed for most Instagram posts).",
)
browser = None
uploaded_cookies = None
if access_mode == "Use browser session":
    browser_label = st.selectbox("Browser for cookies", list(SUPPORTED_BROWSERS), index=0)
    browser = SUPPORTED_BROWSERS[browser_label]
elif access_mode == "Upload cookies.txt":
    uploaded_cookies = st.file_uploader(
        "Netscape-format cookies.txt",
        type=["txt"],
        help="The file is used only for this request and is not committed.",
    )

st.markdown("#### Output")
output_type = st.segmented_control(
    "Format",
    [
        "Video + Audio",
        "Video only",
        "Audio only",
        "Split into 6 stems",
        "Separate audio & video",
    ],
    default="Video + Audio",
    label_visibility="collapsed",
)
output_modes = {
    "Video + Audio": OUTPUT_COMBINED,
    "Video only": OUTPUT_VIDEO_ONLY,
    "Audio only": OUTPUT_AUDIO_ONLY,
    "Split into 6 stems": OUTPUT_STEMS,
    "Separate audio & video": OUTPUT_SPLIT_AV,
}
output_mode = output_modes[output_type]
quality = st.selectbox(
    "Video quality",
    list(SUPPORTED_QUALITIES),
    disabled=output_mode in {OUTPUT_AUDIO_ONLY, OUTPUT_STEMS, OUTPUT_SPLIT_AV},
)
if output_mode == OUTPUT_COMBINED:
    st.caption("Video and audio are merged automatically into one MP4 file.")
elif output_mode == OUTPUT_VIDEO_ONLY:
    st.caption("Creates a silent MP4 containing the video track only.")
elif output_mode == OUTPUT_STEMS:
    st.caption(
        "Separates vocals, drums, bass, guitar, piano and other. Runs locally, "
        "roughly 2–4× the track length on CPU; the first run downloads the "
        "model (~50 MB)."
    )
elif output_mode == OUTPUT_SPLIT_AV:
    st.caption(
        "Upload a video and get its audio track as an MP3 plus the same video "
        "as a silent MP4, each playable and downloadable on its own."
    )
else:
    st.caption("Extracts the audio track as a 192 kbps MP3.")

split_av_mode = output_mode == OUTPUT_SPLIT_AV
inspect_col, download_col = st.columns(2)
inspect_clicked = inspect_col.button(
    "Inspect link",
    use_container_width=True,
    disabled=not url or split_av_mode,
)
download_clicked = download_col.button(
    "Download now",
    type="primary",
    use_container_width=True,
    disabled=not url or split_av_mode,
)

uploaded_audio = None
split_upload_clicked = False
uploaded_media = None
split_av_clicked = False
if output_mode == OUTPUT_STEMS:
    st.write("")
    st.markdown("#### Or split a file from this computer")
    uploaded_audio = st.file_uploader(
        "Audio file",
        type=[suffix.lstrip(".") for suffix in UPLOAD_AUDIO_SUFFIXES],
        label_visibility="collapsed",
        help=(
            "MP3, WAV, FLAC, M4A, OGG, OPUS, AAC or WMA. The file stays on this "
            "computer and is deleted once the stems are ready."
        ),
    )
    split_upload_clicked = st.button(
        "Split uploaded file",
        type="primary",
        use_container_width=True,
        disabled=uploaded_audio is None,
        key="split-upload",
    )
elif output_mode == OUTPUT_SPLIT_AV:
    st.write("")
    st.markdown("#### Upload a video file")
    uploaded_media = st.file_uploader(
        "Video file",
        type=[suffix.lstrip(".") for suffix in UPLOAD_VIDEO_SUFFIXES],
        label_visibility="collapsed",
        help=(
            "MP4, MKV, MOV, WEBM, AVI, M4V, MPG, TS, FLV or WMV. The file stays "
            "on this computer and is deleted once both tracks are ready."
        ),
    )
    split_av_clicked = st.button(
        "Separate audio and video",
        type="primary",
        use_container_width=True,
        disabled=uploaded_media is None,
        key="split-audio-video",
    )

cookie_path = save_cookie_upload(uploaded_cookies)
try:
    if inspect_clicked or download_clicked:
        downloader = MediaDownloader(cookies_file=cookie_path, browser=browser)
        with st.spinner("Reading media details…"):
            info = downloader.inspect(url)
        st.session_state.media_info = info

    info = st.session_state.get("media_info")
    if info:
        st.write("")
        preview, details = st.columns([0.38, 0.62], gap="large")
        with preview:
            if info.thumbnail:
                st.image(info.thumbnail, use_container_width=True)
        with details:
            safe_title = html.escape(info.title)
            safe_uploader = html.escape(info.uploader)
            safe_extractor = html.escape(info.extractor)
            st.markdown(
                f"""
                <div class="glass">
                  <div class="media-title">{safe_title}</div>
                  <div class="muted">{safe_uploader}</div>
                  <span class="pill">{safe_extractor}</span>
                  <span class="pill">{human_duration(info.duration)}</span>
                  <span class="pill">Up to {info.max_height or "?"}p</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if split_av_clicked and uploaded_media is not None:
        previous_split = st.session_state.get("split_media")
        if previous_split is not None:
            cleanup_dir(previous_split.directory)
            st.session_state.pop("split_media", None)
        source_path = save_uploaded_media(
            uploaded_media.getvalue(), uploaded_media.name
        )
        try:
            with st.spinner("Separating the audio and video tracks…"):
                split_media = split_audio_video(source_path)
        except Exception:
            cleanup_dir(source_path.parent)
            raise
        st.session_state.split_media = split_media
        st.success("Both tracks are ready — preview or download each one below.")

    if download_clicked or split_upload_clicked:
        if download_clicked and info is not None and info.is_live:
            st.warning("Live streams are not downloaded until they have ended.")
        elif output_mode == OUTPUT_STEMS:
            if split_upload_clicked and uploaded_audio is not None:
                source_key = f"upload:{uploaded_audio.name}:{uploaded_audio.size}"
                stem_title = Path(uploaded_audio.name).stem or "Upload"
                audio_path = save_uploaded_audio(
                    uploaded_audio.getvalue(), uploaded_audio.name
                )
            else:
                source_key = url
                stem_title = info.title if info else None
                if info and info.duration and info.duration > 900:
                    st.warning(
                        "This track is longer than 15 minutes — separating six "
                        "stems on CPU can take a long time."
                    )
                st.session_state.progress_bar = st.progress(
                    0, text="Fetching audio…"
                )
                downloader = MediaDownloader(cookies_file=cookie_path, browser=browser)
                audio_path = downloader.download_audio_for_separation(
                    url, progress=progress_callback
                )
            previous = st.session_state.get("stem_set")
            if previous is not None:
                cleanup_dir(previous.directory)
                st.session_state.pop("stem_set", None)
            status = st.status("Separating stems…", expanded=False)
            started = time.monotonic()

            def report_progress(_line: str) -> None:
                status.update(
                    label=f"Separating stems… {time.monotonic() - started:.0f}s"
                )

            try:
                separated = separate_stems(audio_path, progress=report_progress)
            finally:
                cleanup_dir(audio_path.parent)
            st.session_state.stem_set = separated
            st.session_state.stem_source = source_key
            st.session_state.stem_title = stem_title
            status.update(
                label=f"Stems ready in {time.monotonic() - started:.0f}s",
                state="complete",
            )
            st.success("Six stems ready — preview or download each one below.")
        else:
            st.session_state.progress_bar = st.progress(0, text="Starting download…")
            downloader = MediaDownloader(cookies_file=cookie_path, browser=browser)
            output_path = downloader.download(
                url,
                quality=quality,
                output_mode=output_mode,
                progress=progress_callback,
            )
            st.success(f"Ready: {output_path.name}")
            with output_path.open("rb") as media_file:
                st.download_button(
                    "Save file",
                    data=media_file,
                    file_name=output_path.name,
                    mime=(
                        "audio/mpeg"
                        if output_path.suffix.lower() == ".mp3"
                        else "video/mp4"
                    ),
                    type="primary",
                    use_container_width=True,
                )

    stem_set = st.session_state.get("stem_set")
    upload_key = (
        f"upload:{uploaded_audio.name}:{uploaded_audio.size}"
        if uploaded_audio is not None
        else None
    )
    active_sources = {key for key in (url, upload_key) if key}
    if (
        stem_set is not None
        and output_mode == OUTPUT_STEMS
        and st.session_state.get("stem_source") in active_sources
    ):
        render_stem_grid(
            stem_set,
            st.session_state.get("stem_title") or stem_set.track_name,
        )

    split_media = st.session_state.get("split_media")
    if split_media is not None and split_av_mode:
        render_split_media(split_media)
except DownloaderError as exc:
    st.error(str(exc))
except Exception as exc:
    st.error(f"Something unexpected happened: {exc}")
finally:
    if cookie_path is not None:
        shutil.rmtree(cookie_path.parent, ignore_errors=True)

st.write("")
st.caption(
    "Only download media you own or have permission to save. ClipForge does not "
    "decrypt DRM or bypass account permissions; authenticated access uses your own session."
)
