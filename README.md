# Grabbit

A small app for Windows and macOS for saving videos from the web. It is built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [FFmpeg](https://ffmpeg.org), so it handles every site yt-dlp supports, plus direct HLS (`.m3u8`) and DASH (`.mpd`) stream links. For pages yt-dlp can't read, **Grab from browser** opens the page in a real browser window and picks up the video stream when you press play.

## Download

Get it from the [Releases](../../releases) page. There is nothing else to install; FFmpeg is included. If you'd rather not trust a prebuilt app, [build it yourself](#build-from-source).

- **Windows:** download `Grabbit.exe` and run it. It is not code-signed, so Windows SmartScreen shows "Windows protected your PC" the first time. Click **More info**, then **Run anyway**. The window uses Microsoft's WebView2, which Windows 10 and 11 include; if Grabbit opens blank, install the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).
- **macOS** (Apple Silicon, M1 or newer): download `Grabbit.dmg`, open it and drag Grabbit into Applications. It is not signed by Apple, so the first time you open it macOS says it can't verify the app. Click **Done**, then open **System Settings → Privacy & Security**, scroll down to the message about Grabbit and click **Open Anyway**.

## How to use it

1. Paste a video link and click **Download**. Files are saved to your Downloads folder in the best available quality, as an mp4 unless you choose another format. When it's done, **Show in folder** opens the folder with the file selected.
2. If it can't download the link and says **Unsupported URL**, the site isn't supported by yt-dlp or is hiding the video behind a bot check. Click **Grab from browser**, under the link box or in the error, with the page link in the box. A separate browser window opens with a fresh profile. Play the video there; the window closes once the stream is found and the download starts.
   - This needs **Brave** or **Google Chrome** installed.
   - It takes the first video the page loads. If that turns out to be an ad, grab again.
3. **Show options** has five settings:
   - **Save to**: where files go.
   - **Format**: the kind of file to save.
     - Video: **MP4** (the default) opens in most players, and **MKV** holds any video. **WebM**, **MOV**, **AVI** and **FLV** use the site's streams that fit them. Video is never converted, which would be slow, so when a site has none that fit, the download stops and says so: WebM needs VP9 or AV1 video, which YouTube has, and MOV and AVI need H.264. Choose MP4 or MKV for those videos.
     - Audio only: **M4A (AAC)**, **MP3**, **Opus**, **OGG (Vorbis)**, **FLAC** and **WAV**. Sound already in that format is copied, otherwise it's converted, which takes a moment. FLAC and WAV are lossless, but they can't sound better than the site's audio: they're only bigger.
   - **Quality**: the highest resolution to download, such as 1080p or 720p (a video that only comes larger is saved at its smallest size). It doesn't apply to the audio formats.
   - **Cookies**: a `cookies.txt` file exported from your browser, for videos you have to be logged in to watch. See [Videos that need a login](#videos-that-need-a-login).
   - **Video page**: the page a raw stream link came from, sent as the Referer. Some servers refuse stream links without it.

If something fails, **Copy** puts the full error message on the clipboard.

Save to, Format and Quality are remembered between launches, in `settings.json` in `%APPDATA%\Grabbit` (Windows) or `~/Library/Application Support/Grabbit` (macOS). Delete that folder to reset them.

Grabbit has no accounts, tracking or analytics. Apart from the videos you download, the only request it makes is a check with GitHub for a newer release when the app starts.

## Where has this video been?

**Trace a video** reads the traces that platforms, apps and phones leave inside a video file and lists them. It works offline and changes nothing. Pick any video, such as one you downloaded or one someone sent you:

- **Seen on**: platforms whose fingerprints are in the file. A clip reposted to Telegram can still show it came from X, for example.
- **Device**: the phone that recorded it, with the time and GPS position when the phone saved them.
- **Encoder**, **Encoded** and **Written by**: the software that encoded the video (and whether it was a hardware encoder, such as Intel Quick Sync) and the software that last wrote the file. When that's Grabbit's own FFmpeg, saving a download, it says so.
- For TikTok videos, TikTok's AI-generated content label and its internal video ID.

It knows YouTube, TikTok and X (Twitter) so far; each was checked against real files from that site. Container tags are lost when a file is re-saved, but the encoder strings inside the video usually survive, so a downloaded copy still shows where it came from.

When all of that has been stripped, it compares the encoder's settings in the video itself (reference frames, B-frames, keyframe spacing and dozens more) with those of nearly 800 sample files from about 110 videos, and names a platform only when its videos are clearly the closest: *Seen on: X (Twitter): its H.264 encoder settings (58 of 58 match)*. It knows YouTube, TikTok, X and Facebook or Instagram this way (the two share one encoder, so they can't be told apart). In a check where each sample video was left out in turn, it named the right platform for 64–94% of the files, depending on the platform, and never the wrong one; 3 of 106 files from other sites and local encoders were wrongly matched to one. That's an early result from 13–26 videos per platform, measured on the same samples its thresholds were tuned on, so expect less on videos it has never seen. These settings survive re-saving and metadata stripping, but not re-encoding, so they name the last platform that encoded the video, which isn't always where it started.

A file that was re-encoded can show nothing. "No trace" doesn't prove a video is original.

## Videos that need a login

Age-restricted, members-only and private videos only download if Grabbit can use your login for that site. **Grab from browser** can't help with these: its window is a fresh browser profile that isn't logged in to anything. Instead, export your cookies for the site to a `cookies.txt` file and give Grabbit that file.

1. Install a cookie export extension: [Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) for Chrome, Edge or Brave, or [cookies.txt](https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/) for Firefox. Don't confuse the first with "Get cookies.txt" (without LOCALLY), which was removed from the Chrome Web Store as malware.
2. Log in to the site in that browser and open the video's page.
3. Click the extension and export the cookies for the current site. It saves a `.txt` file.
4. In Grabbit, click **Show options**, then **Choose** next to **Cookies**, and pick the file. Then paste the video link and click **Download**.

**YouTube needs an extra step.** YouTube keeps replacing the login cookies of any tab that has it open, so a file exported from your normal window soon stops working. Export from a private window instead:

1. Allow the extension in private windows. In its details page this is **Allow in Incognito** (Chrome), **Allow in InPrivate** (Edge), **Allow in Private** (Brave) or **Run in Private Windows** (Firefox).
2. Open a private window and log in to YouTube.
3. In the same tab, go to `https://www.youtube.com/robots.txt` and export the cookies there.
4. Close the private window and don't reopen that session.

Using your account with a download tool risks YouTube banning it, temporarily or permanently, so consider a spare account.

The file holds your login for that site: anyone who has it can use your account, so don't share it, and delete it when you're done. When logged-in downloads start failing again, your login in the file has expired; export a new one.

## Limits

- DRM-protected video (Widevine and similar) can't be downloaded.
- Sites change often. When downloads start failing, a newer yt-dlp usually fixes it. A new Grabbit release is built automatically each week that yt-dlp has a new version, and the app shows **Update available** under its title when one is out. Download it from the link, or rebuild (the build scripts pull the newest yt-dlp).

## Build from source

You need Python 3.12 and FFmpeg on your `PATH`. On Windows:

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

On an Apple Silicon Mac, set up the same way (`python3 -m venv .venv`, `source .venv/bin/activate`, `pip install -r requirements.txt`) with a static FFmpeg build on your `PATH`, such as the one from [ffmpeg.martin-riedl.de](https://ffmpeg.martin-riedl.de), then run `sh build.sh`. It builds `dist/Grabbit.dmg`.

The window is a web page, `ui/index.html`, shown by [pywebview](https://pywebview.flowrl.com) in the system's web view: WebView2 on Windows, WebKit on macOS. The Python side is `App` in `downloader.py`; **Trace a video** is `provenance.py`, where each platform's fingerprints are listed. Its encoder-settings table, `fingerprints.py`, is generated: `python learn_fingerprints.py SAMPLES` rebuilds it from a folder of sample videos (one subfolder per platform, any other folder for videos no platform made) and first prints how well it identifies each video when that video is left out.

To check a build without clicking through the UI, set `GRABBIT_SMOKE` to `page_url|output_folder` and run it (on macOS, run `Grabbit.app/Contents/MacOS/Grabbit`). It grabs the first stream from the page, downloads it, traces the file and exits with code 0. On failure it exits with 1 and writes `smoke_error.txt` to the output folder. If it's still running after 150 seconds, it prints where each thread is stuck to the terminal and exits with 1 (macOS; the Windows exe has no console).

## Use it responsibly

Only download videos you have the right to download, and respect each site's terms of service and copyright. You are responsible for how you use this tool.

## License

The code in this repository is under the [MIT License](LICENSE). The release builds bundle third-party software under its own licenses, including FFmpeg under the GPL. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); each release also attaches the notices for its macOS build.
