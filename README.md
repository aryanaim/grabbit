# Grabbit

A small Windows app for saving videos from the web. It is built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [FFmpeg](https://ffmpeg.org), so it handles every site yt-dlp supports, plus direct HLS (`.m3u8`) and DASH (`.mpd`) stream links. For pages yt-dlp can't read, **Grab from browser** opens the page in a real browser window and picks up the video stream when you press play.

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
   - **Cookies**: a `cookies.txt` file exported from your browser, for videos you have to be logged in to watch. See [Videos that need a login](#videos-that-need-a-login).
   - **Referer**: the page a raw stream link came from. Some servers refuse stream links without it.

If something fails, **Copy** puts the full error message on the clipboard.

## Videos that need a login

Age-restricted, members-only and private videos only download if Grabbit can use your login for that site. **Grab from browser** can't help with these: its window is a fresh browser profile that isn't logged in to anything. Instead, export your cookies for the site to a `cookies.txt` file and give Grabbit that file.

1. Install a cookie export extension: [Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) for Chrome, Edge or Brave, or [cookies.txt](https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/) for Firefox. Don't confuse the first with "Get cookies.txt" (without LOCALLY), which was removed from the Chrome Web Store as malware.
2. Log in to the site in that browser and open the video's page.
3. Click the extension and export the cookies for the current site. It saves a `.txt` file.
4. In Grabbit, click **Show options**, set **Cookies** to **cookies.txt…** and pick the file. Then paste the video link and click **Download**.

**YouTube needs an extra step.** YouTube keeps replacing the login cookies of any tab that has it open, so a file exported from your normal window soon stops working. Export from a private window instead:

1. Allow the extension in private windows. In its details page this is **Allow in Incognito** (Chrome), **Allow in InPrivate** (Edge), **Allow in Private** (Brave) or **Run in Private Windows** (Firefox).
2. Open a private window and log in to YouTube.
3. In the same tab, go to `https://www.youtube.com/robots.txt` and export the cookies there.
4. Close the private window and don't reopen that session.

Using your account with a download tool risks YouTube banning it, temporarily or permanently, so consider a spare account.

The file holds your login for that site: anyone who has it can use your account, so don't share it, and delete it when you're done. When logged-in downloads start failing again, your login in the file has expired; export a new one.

## Limits

- DRM-protected video (Widevine and similar) can't be downloaded.
- Sites change often. When downloads start failing, a newer yt-dlp usually fixes it. A new Grabbit release is built automatically each week that yt-dlp has a new version, so download the latest release, or rebuild (`build.bat` pulls the newest yt-dlp).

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
