# ClipForge

A local Streamlit app for downloading YouTube and Instagram videos, Shorts,
and reels in the best quality provided by the source. Video and audio streams are
merged with the included FFmpeg runtime, enabling resolutions up to 4K when
available.

## Features

- Best available, 2160p, 1440p, 1080p, 720p, and 480p presets
- Instagram posts, reels, and stories via your own authenticated session
- Combined video and audio in one MP4 file
- Video-only MP4 and MP3 audio-only modes
- Link inspection with title, creator, duration, thumbnail, and maximum quality
- User-authorized browser-cookie or `cookies.txt` access for login-gated media
- Isolated temporary downloads and visible progress
- Six-stem audio separation (vocals, drums, bass, guitar, piano, other) with
  inline preview and a separate download for every stem
- Upload a video and save its audio track and its silent video track separately
- Clear handling for unsupported and DRM-protected media

## Install

1. Install Python 3.10 or newer.
2. From the repository root, install the app dependencies:

```powershell
py -m pip install -r requirements.txt
```

## Run

```powershell
py -m streamlit run app.py
```

Open the local URL printed by Streamlit.

The Python dependencies include an FFmpeg binary. If that binary is unavailable
on your platform, install [FFmpeg](https://ffmpeg.org/download.html) manually
and add it to `PATH`.

## Stem separation

Choose **Split into 6 stems** to cut a track into six sources with Demucs
`htdemucs_6s`: vocals, drums, bass, guitar, piano, and other. The audio comes
either from a pasted URL or from a file uploaded in the page (MP3, WAV, FLAC,
M4A, OGG, OPUS, AAC or WMA); an upload is written to a temp folder, split, and
then deleted. Every stem plays inline in the page, downloads as its own
320 kbps MP3, and **Download all 6 stems (.zip)** saves them together.

- The first run installs PyTorch (~250 MB) and downloads the model weights
  (~50 MB); later runs reuse them. `requirements.txt` pins `torch==2.5.1+cpu`
  and `lameenc==1.7.0`, because Windows Smart App Control blocks the newest
  unsigned builds of those DLLs with "An Application Control policy has blocked
  this file". If pip resolves newer versions, separation fails to start.
- Separation runs locally on the CPU and takes roughly 2–4× the track length,
  so a 4-minute song needs about 10–15 minutes.
- `piano` bleeds noticeably into the other stems and is the weakest of the six
  sources — a limitation of `htdemucs_6s` documented by Demucs itself.
- Separation needs FFmpeg; the bundled `imageio-ffmpeg` binary is used when
  `ffmpeg` is not on `PATH`.

## Separate audio and video from an upload

Choose **Separate audio & video** and upload a video file (MP4, MKV, MOV, WEBM,
AVI, M4V, MPG, TS, FLV or WMV). The page then shows the video's audio track as a
192 kbps MP3 and the same video as a silent MP4, each playable inline and
individually downloadable. The video track is copied without re-encoding when
its codec fits MP4, and re-encoded to H.264 otherwise. The upload is written to
a temp folder and deleted when the next file is separated. FFmpeg is required
(the bundled `imageio-ffmpeg` binary is used when `ffmpeg` is not on `PATH`).

## Access-controlled reels

For a reel your account is allowed to view, select **Use browser session** or
upload a Netscape-format `cookies.txt`. Close the selected browser first if
Windows prevents its cookie database from being read.

The app does not bypass account permissions, paywalls, or DRM. Only download
media you own or have permission to save, and follow the platform's terms.
