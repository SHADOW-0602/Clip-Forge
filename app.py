from __future__ import annotations

import html
import shutil
import sys
import tempfile
from pathlib import Path

import streamlit as st

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import (  # noqa: E402
    OUTPUT_AUDIO_ONLY,
    OUTPUT_COMBINED,
    OUTPUT_VIDEO_ONLY,
    SUPPORTED_BROWSERS,
    SUPPORTED_QUALITIES,
    DownloaderError,
    MediaDownloader,
    human_bytes,
    human_duration,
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
    placeholder="Paste a YouTube video, Short, or reel URL…",
    label_visibility="collapsed",
)

settings_col, auth_col = st.columns([1.05, 0.95], gap="large")
with settings_col:
    st.markdown("#### Output")
    output_type = st.segmented_control(
        "Format",
        ["Video + Audio", "Video only", "Audio only"],
        default="Video + Audio",
        label_visibility="collapsed",
    )
    output_modes = {
        "Video + Audio": OUTPUT_COMBINED,
        "Video only": OUTPUT_VIDEO_ONLY,
        "Audio only": OUTPUT_AUDIO_ONLY,
    }
    output_mode = output_modes[output_type]
    quality = st.selectbox(
        "Video quality",
        list(SUPPORTED_QUALITIES),
        disabled=output_mode == OUTPUT_AUDIO_ONLY,
    )
    if output_mode == OUTPUT_COMBINED:
        st.caption("Video and audio are merged automatically into one MP4 file.")
    elif output_mode == OUTPUT_VIDEO_ONLY:
        st.caption("Creates a silent MP4 containing the video track only.")
    else:
        st.caption("Extracts the audio track as a 192 kbps MP3.")

with auth_col:
    st.markdown("#### Access")
    access_mode = st.selectbox(
        "Session",
        ["Public media", "Use browser session", "Upload cookies.txt"],
        help="Use your own authenticated session for media your account can view.",
        index=1,
    )
    browser = None
    uploaded_cookies = None
    if access_mode == "Use browser session":
        # Allow user to choose between Chrome and Edge for cookie extraction.
        browser_label = st.selectbox("Browser for cookies", ["Chrome", "Edge"], index=0)
        browser = SUPPORTED_BROWSERS[browser_label]
    elif access_mode == "Upload cookies.txt":
        uploaded_cookies = st.file_uploader(
            "Netscape-format cookies.txt",
            type=["txt"],
            help="The file is used only for this request and is not committed.",
        )

inspect_col, download_col = st.columns(2)
inspect_clicked = inspect_col.button(
    "Inspect link", use_container_width=True, disabled=not url
)
download_clicked = download_col.button(
    "Download now",
    type="primary",
    use_container_width=True,
    disabled=not url,
)

cookie_path = None
try:
    if inspect_clicked or download_clicked:
        cookie_path = save_cookie_upload(uploaded_cookies)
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

    if download_clicked:
        if st.session_state.media_info.is_live:
            st.warning("Live streams are not downloaded until they have ended.")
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
except DownloaderError as exc:
    st.error(str(exc))
except Exception as exc:
    st.error(f"Something unexpected happened: {exc}")
finally:
    if cookie_path:
        shutil.rmtree(cookie_path.parent, ignore_errors=True)

st.write("")
st.caption(
    "Only download media you own or have permission to save. ClipForge does not "
    "decrypt DRM or bypass account permissions; authenticated access uses your own session."
)
