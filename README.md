# Grabbit

A small Windows app for saving videos from the web. It is built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [FFmpeg](https://ffmpeg.org), so it handles every site yt-dlp supports, plus direct HLS (`.m3u8`) and DASH (`.mpd`) stream links. For pages yt-dlp can't read, **Grab from browser** opens the page in a real browser window and picks up the video stream when you press play.

![Grabbit in dark mode](docs/screenshot.png)

## Download

Get `Grabbit.exe` from the [Releases](../../releases) page. It is a single file with nothing to install; FFmpeg is included.

The exe is not code-signed, so Windows SmartScreen will show "Windows protected your PC" the first time. Click **More info**, then **Run anyway**. If you'd rather not trust a prebuilt exe, [build it yourself](#build-from-source).

## How to use it

1. Paste a video link and click **Download**. Files are saved to your Downloads folder in the best available quality, merged into an mp4.
2. If you get **Unsupported URL**, the site isn't supported by yt-dlp or is hiding the video behind a bot check. Click **Grab from browser** with the page link in the box. A separate browser window opens with a fresh profile. Play the video there; the window closes once the stream is found and the download starts.
   - This needs **Brave** or **Google Chrome** installed.
   - It takes the first video the page loads. If that turns out to be an ad, grab again.
3. **Show options** has three settings:
   - **Save to**: where files go.
   - **Cookies**: for age-restricted or members-only videos. Firefox works directly. Current versions of Chrome, Edge and Brave encrypt their cookies in a way yt-dlp can't read, so export a `cookies.txt` with an extension such as *Get cookies.txt LOCALLY* and choose **cookies.txt…**.
   - **Referer**: the page a raw stream link came from. Some servers refuse stream links without it.

If something fails, **Copy** puts the full error message on the clipboard.

## Limits

- DRM-protected video (Widevine and similar) can't be downloaded.
- Sites change often. When downloads start failing, a newer yt-dlp usually fixes it: download the latest release, or rebuild (`build.bat` pulls the newest yt-dlp).

## Build from source

You need Windows, Python 3.12 and FFmpeg on your `PATH`.

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

rem run the app
python downloader.py
rem run the tests (prints OK)
python test_downloader.py
rem build dist\Grabbit.exe
build.bat
```

With conda, activate the environment before running `build.bat`. PyInstaller needs the environment's `Library\bin` on `PATH` to find the Tcl/Tk DLLs; without it the exe builds but won't start.

To check a built exe without clicking through the UI, set `GRABBIT_SMOKE` to `page_url|output_folder` and run it. It grabs the first stream from the page, downloads it and exits with code 0. On failure it exits with 1 and writes `smoke_error.txt` to the output folder.

## Use it responsibly

Only download videos you have the right to download, and respect each site's terms of service and copyright. You are responsible for how you use this tool.

## License

The code in this repository is under the [MIT License](LICENSE). The release exe bundles third-party software under its own licenses, including FFmpeg under the GPL. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
