# ClipForge

A local Streamlit app for downloading YouTube videos, Shorts, and supported
reels in the best quality provided by the source. Video and audio streams are
merged with the included FFmpeg runtime, enabling resolutions up to 4K when
available.

## Features

- Best available, 2160p, 1440p, 1080p, 720p, and 480p presets
- Combined video and audio in one MP4 file
- Video-only MP4 and MP3 audio-only modes
- Link inspection with title, creator, duration, thumbnail, and maximum quality
- User-authorized browser-cookie or `cookies.txt` access for login-gated media
- Isolated temporary downloads and visible progress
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

## Access-controlled reels

For a reel your account is allowed to view, select **Use browser session** or
upload a Netscape-format `cookies.txt`. Close the selected browser first if
Windows prevents its cookie database from being read.

The app does not bypass account permissions, paywalls, or DRM. Only download
media you own or have permission to save, and follow the platform's terms.
