"""Grabbit: lightweight GUI video downloader, yt-dlp + ffmpeg. Takes site URLs or raw HLS (.m3u8) / DASH (.mpd) links."""
import contextlib
import gc
import glob
import hashlib
import json
import os
import re
import sys
import tempfile
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import webview
import yt_dlp
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

import provenance

if sys.platform == "win32":
    import winreg
try:
    from grabbit_version import VERSION  # written by build.bat / build.sh for release builds
except ImportError:
    VERSION = ""  # source checkout or local build: no version, no update check

UI = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "ui"  # the window: ui/index.html, after silosilosilo.com

HINTS = {  # any of these substrings in an error -> what the user should do, and the page's button that does it (or None)
    ("--cookies",): ("This video needs you to be logged in. Export a cookies.txt from your browser and choose it.", "cookies"),
    ("Unsupported URL",): ("No video found on this page: the site isn't supported, or it hides the video behind a bot check. "
                           "Grab it from your browser instead, and play the video in the window that opens.", "grab"),
    ("HTTP Error 403",): ("The site refused the download. Grab it from your browser, or set the video page under Show options.",
                          "grab"),
    ("HTTP Error 404",): ("The video wasn't found. The link may have expired: copy it again from the page.", None),
    ("DRM",): ("This video is DRM-protected, so it can't be downloaded.", None),
    ("Errno 28", "No space left"): ("Your disk is full. Free up space, or choose another folder.", "folder"),
    ("Errno 13", "Permission denied"): ("Grabbit can't write to that folder. Choose another one.", "folder"),
    ("getaddrinfo", "Name or service not known", "nodename nor servname", "timed out"):
        ("Couldn't reach the site. Check your internet connection and try again.", None),
}
TITLE = f"Grabbit {VERSION}".strip()  # the window's; a download puts its percentage in front
RELEASES = "https://github.com/aryanaim/grabbit/releases/latest"
HELP = "https://github.com/aryanaim/grabbit#videos-that-need-a-login"
GRAB_COOKIES = Path(tempfile.gettempdir()) / "grabbit_cookies.txt"  # the grabbed site's login cookies: deleted after use
# Save to, Quality and Format, kept between launches: %APPDATA%\Grabbit on Windows, ~/Library/Application Support/Grabbit on macOS
SETTINGS = Path(os.environ.get("APPDATA") or Path.home() / "Library" / "Application Support") / "Grabbit" / "settings.json"
QUALITIES = ("best", "2160", "1440", "1080", "720", "480", "360")  # the page's Quality list, same order
VIDEO_FORMATS = ("mp4", "mkv", "webm", "mov", "avi", "flv")  # the page's Format list, same order
AUDIO_FORMATS = ("m4a", "mp3", "opus", "vorbis", "flac", "wav")  # yt-dlp's codec names: vorbis is saved as .ogg
FORMATS = VIDEO_FORMATS + AUDIO_FORMATS
# the streams these containers hold as they are. Video is never re-encoded (slow, and Cancel can't stop FFmpeg), so they
# take the best streams that fit, else the best of any, which FFmpeg then refuses. MP4 and MKV hold any common codec
FITS = {"webm": ("[vcodec~='^(vp0?[89]|av0?1)']", "[acodec~='^(opus|vorbis)']"),
        **dict.fromkeys(("mov", "avi", "flv"), ("[vcodec~='^(avc|h264)']", "[acodec~='^(mp4a|aac|mp3)']"))}


def build_opts(folder, cookies="none", referer="", hook=None, user_agent="", quality="best", fmt="mp4"):
    opts = {
        "outtmpl": str(Path(folder) / "%(title).150B [%(grab_id,id)s].%(ext)s"),  # cap title: Windows path limit
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "concurrent_fragment_downloads": 4,
        "color": {"stdout": "never", "stderr": "never"},  # error text is shown in the GUI
        "progress_hooks": [hook] if hook else [],
        "match_filter": reject_live,
    }
    if fmt in AUDIO_FORMATS:  # audio already in that codec is copied (most sites' AAC for m4a, YouTube's Opus), else converted
        opts["format"] = "ba/b"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": fmt}]
        if fmt == "mp3":
            opts["postprocessors"][0]["preferredquality"] = "0"
        quality = "best"  # Quality is for video only
    elif fmt != "mp4":  # mp4 as before Format existed; the others also remux a video that comes as one file
        opts["merge_output_format"] = fmt
        opts["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": fmt}]
        if fmt in FITS:
            v, a = FITS[fmt]
            opts["format"] = f"bv*{v}+ba{a}/b{v}{a}/bv*+ba/b"
    if quality != "best":  # a height from Show options > Quality: the largest at or below it, else the smallest above it
        opts["format_sort"] = [f"res:{int(quality)}"]
    if ffmpeg := bundled_ffmpeg():
        opts["ffmpeg_location"] = ffmpeg
    if node := bundled_node():
        opts["js_runtimes"] = {"node": {"path": node}}  # YouTube's JS challenges (yt-dlp-ejs); yt-dlp only looks for deno
    if cookies != "none":
        opts["cookiefile"] = cookies  # exported cookies.txt: age-gated / members-only videos
    headers = {}
    if referer.strip():
        headers["Referer"] = referer.strip()  # CDNs often reject raw .m3u8 without it
    if user_agent:
        headers["User-Agent"] = user_agent  # bot-check cookies are usually tied to the browser that earned them
    if headers:
        opts["http_headers"] = headers
    return opts


def reject_live(info, *, incomplete):
    # yt-dlp records live streams with an ffmpeg that never reports progress, so Cancel couldn't stop it
    if info.get("is_live"):
        if info.get("playlist_index"):  # one live entry in a playlist: skip it, keep the rest
            return "Skipping a live stream"
        raise yt_dlp.utils.DownloadError("This is a live stream. Grabbit can only download videos that have finished airing.")


def with_scheme(url):
    """'example.com/v' -> 'https://example.com/v': without a scheme yt-dlp and the browser reject it with cryptic errors."""
    return url if re.match(r"[a-z][a-z0-9+.-]*://", url, re.I) else "https://" + url


def version_key(tag):
    return tuple(int(n) for n in re.findall(r"\d+", tag))


def newer_release(current):
    """The latest release's tag if it's newer than current, else None (also when GitHub can't be reached)."""
    api = "https://api.github.com/repos/aryanaim/grabbit/releases/latest"
    try:  # through yt-dlp: its HTTPS setup uses the bundled certifi, which a frozen macOS app needs
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "socket_timeout": 10}) as ydl:
            tag = json.loads(ydl.urlopen(api).read())["tag_name"]
        return tag if version_key(tag) > version_key(current) else None
    except Exception:  # offline, rate-limited, no releases: just don't offer an update
        return None


def load_settings():
    try:
        saved = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):  # first launch, or a damaged file: defaults
        return {}


def bundled_ffmpeg():
    """The ffmpeg inside the PyInstaller exe (recipients have none on PATH), or None from a source checkout."""
    if getattr(sys, "frozen", False):
        return str(Path(sys._MEIPASS) / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"))
    return None


def bundled_node():
    """The Node.js inside Playwright's driver, which ships with the app anyway."""
    import playwright
    exe = Path(playwright.__file__).parent / "driver" / ("node.exe" if sys.platform == "win32" else "node")
    return str(exe) if exe.is_file() else None


def is_manifest(url):
    return bool(re.search(r"\.(m3u8|mpd)$", urlsplit(url).path, re.I))


def is_stream(url, resource_type):
    """True for requests that carry the video: HLS/DASH manifests, or what a <video> element fetches (progressive mp4)."""
    if url.startswith(("blob:", "data:")):
        return False
    return is_manifest(url) or resource_type == "media"


def target_info(stream, title):
    """What to hand yt-dlp for a grabbed stream."""
    # stream ids are often just "master" or "index": a hash of the URL keeps two pages with the same title apart
    grab_id = hashlib.sha1(stream.encode()).hexdigest()[:8]
    if is_manifest(stream):  # let yt-dlp parse it (quality selection), but name the file after the page
        return {"_type": "url_transparent", "url": stream, "title": title, "grab_id": grab_id}
    # direct file: yt-dlp's generic extractor takes the extension from the URL (remote_control.php -> "php") and refuses it
    vid = Path(urlsplit(stream).path.rstrip("/")).stem or "video"
    # shortcut: assumes mp4 (what <video> almost always gets); a webm would save fine but with the wrong extension
    return {"id": vid, "title": title or vid, "url": stream, "ext": "mp4", "grab_id": grab_id}


def cookies_txt(cookies):
    """Playwright cookies -> Netscape cookies.txt text that yt-dlp loads."""
    lines = ["# Netscape HTTP Cookie File"]
    for c in cookies:
        flags = [str(c["domain"].startswith(".")).upper(), c["path"], str(c["secure"]).upper(), str(max(int(c["expires"]), 0))]
        lines.append("\t".join([c["domain"], *flags, c["name"], c["value"]]))
    return "\n".join(lines) + "\n"


def find_browser():
    """Installed Brave or Chrome (Windows App Paths, macOS Applications folders). None makes Playwright use its own Chromium."""
    if sys.platform == "darwin":
        for app in ("Brave Browser", "Google Chrome"):
            for folder in (Path("/Applications"), Path.home() / "Applications"):
                if (exe := folder / f"{app}.app" / "Contents" / "MacOS" / app).is_file():
                    return str(exe)
        return None
    for exe in ("brave.exe", "chrome.exe"):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            with contextlib.suppress(OSError):
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")
                if Path(path).is_file():  # an uninstalled browser can leave its App Paths entry behind
                    return path
    return None


def grab(page_url):
    """Open page_url in a real browser window and wait for the user to play the video.
    Returns (yt-dlp target, referer, user_agent, cookies) for the first video stream the page requests."""
    from playwright.sync_api import sync_playwright  # lazy: only grabbing needs it

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=find_browser(), headless=False)  # fresh throwaway profile
        try:
            page = browser.new_page()
            # shortcut: takes the first stream requested, which can be a pre-roll ad; add a picker if that bites
            with page.expect_request(lambda r: is_stream(r.url, r.resource_type), timeout=0) as req:
                page.goto(page_url, wait_until="commit")
            headers = req.value.all_headers()
            info = target_info(req.value.url, page.title())
            return info, headers.get("referer") or page.url, headers.get("user-agent", ""), page.context.cookies()
        finally:
            browser.close()


class App:
    """The window's backend. pywebview gives the page every public method as window.pywebview.api and walks
    public attributes too, so all state is _private. Updates go to the page through _ui()."""

    def __init__(self):
        self._window = None  # set by main()
        saved = load_settings()
        folder = saved.get("folder")  # gone (unplugged drive, deleted folder): back to Downloads
        self._folder = folder if isinstance(folder, str) and Path(folder).is_dir() else str(Path.home() / "Downloads")
        self._quality = saved.get("quality") if saved.get("quality") in QUALITIES else "best"
        self._format = saved.get("format") if saved.get("format") in FORMATS else (
            "m4a" if saved.get("quality") == "audio" else "mp4")  # before Format existed, audio only was a quality
        self._cookies = "none"  # or the path of an exported cookies.txt
        self._referer = ""
        self._user_agent = ""  # set by Grab from browser
        self._busy = threading.Lock()  # held by the worker thread while a grab or download runs
        self._downloading = False
        self._stop = threading.Event()  # Cancel: the progress hook and urlopen raise once set
        self._partials = set()  # files the current download is writing
        self._last_file = ""  # the last finished file, for Show in folder
        self._ready = threading.Event()  # the page has loaded and called ready()
        self._last_push = 0.0

    # called by the page (ui/index.html)

    def ready(self):
        self._ready.set()
        if VERSION:
            threading.Thread(target=self._check_update, daemon=True).start()
        return {"folder": self._folder, "quality": self._quality, "format": self._format}

    def download(self, url, referer=""):
        if not url.strip():
            return self._ui(status="Paste a link first.")
        if self._busy.acquire(blocking=False):  # one at a time: Enter and the button can race
            self._referer = referer.strip()
            threading.Thread(target=self._work, args=(self._download, with_scheme(url.strip())), daemon=True).start()

    def grab(self, url):
        if not url.strip():
            return self._ui(status="Paste the link of the video's page first.")
        if not find_browser():
            return self._ui(status="Grab from browser needs Brave or Google Chrome installed.")
        if self._busy.acquire(blocking=False):
            self._ui(busy=True, status="A browser window is opening.\nPlay the video there. The window closes by itself once "
                                       "it finds the video; close it yourself to stop.")
            threading.Thread(target=self._work, args=(self._grab, with_scheme(url.strip())), daemon=True).start()

    def cancel(self):
        self._stop.set()

    def pick_folder(self):
        if chosen := self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=self._folder):
            self._folder = chosen[0]
            self._ui(folder=self._folder)
            self._save()

    def set_quality(self, quality):
        if quality in QUALITIES:
            self._quality = quality
            self._save()

    def set_format(self, fmt):
        if fmt in FORMATS:
            self._format = fmt
            self._save()

    def pick_cookies(self):
        if chosen := self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Cookies file (*.txt)", "All files (*.*)")):
            self._cookies = chosen[0]
            self._ui(cookies=self._cookies)

    def clear_cookies(self):
        self._cookies = "none"
        self._ui(cookies="none")

    def show_file(self):
        """Opens the last download's folder with the file selected."""
        if not self._last_file:
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", self._last_file])
        else:  # the path comes from yt-dlp, never from the page, and a Windows path can't contain a quote
            subprocess.Popen(f'explorer /select,"{self._last_file}"')

    def trace(self):
        """Trace a video: picks a file and returns where it has been, for the page to show."""
        chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=self._folder, file_types=(
            "Videos (*.mp4;*.mov;*.m4v;*.mkv;*.webm;*.3gp)", "All files (*.*)"))
        if not chosen:
            return None
        try:
            rows = provenance.trace(chosen[0], bundled_ffmpeg() or "ffmpeg")
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            return self._ui(status=f"Couldn't trace {Path(chosen[0]).name}.", error=str(e))
        return {"file": Path(chosen[0]).name, "rows": rows}

    def open_releases(self):
        webbrowser.open(RELEASES)

    def open_help(self):
        webbrowser.open(HELP)

    def clipboard(self):
        """Text on the clipboard, for the right-click Paste: a web page can't read it without a permission prompt."""
        if sys.platform == "darwin":
            return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
        import ctypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.GetClipboardData.restype = kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        if not user32.OpenClipboard(None):
            return ""
        try:
            handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
            if not handle:
                return ""
            try:
                return ctypes.wstring_at(kernel32.GlobalLock(handle))
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    # everything else runs in Python only

    def _ui(self, **state):  # any thread
        if self._window:
            self._window.run_js(f"ui.update({json.dumps(state)})")

    def _save(self):
        with contextlib.suppress(OSError):  # a read-only profile just means the settings aren't remembered
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            settings = {"folder": self._folder, "quality": self._quality, "format": self._format}
            SETTINGS.write_text(json.dumps(settings), encoding="utf-8")

    def _check_update(self):
        if tag := newer_release(VERSION):
            self._ui(update=tag)

    def _work(self, job, arg):  # worker thread; the caller took self._busy
        try:
            job(arg)
        except Exception as e:  # nothing may leave the window stuck busy
            self._ui(status="Something went wrong.", error=f"Unexpected error: {e!r}")
        finally:
            self._downloading = False
            self._busy.release()
            self._window.set_title(TITLE)
            self._ui(busy=False)

    def _grab(self, url):
        try:
            info, referer, ua, cookies = grab(url)
            GRAB_COOKIES.write_text(cookies_txt(cookies), encoding="utf-8")
        except Exception as e:
            msg = (str(e).strip() or type(e).__name__).splitlines()[0]
            if "has been closed" in msg:
                return self._ui(status="Grab cancelled: the browser window was closed.")
            return self._ui(status="Couldn't grab the video from the browser.", error=msg)
        self._cookies, self._referer, self._user_agent = str(GRAB_COOKIES), referer, ua
        # the field keeps the page's link, which works again later; the stream's own link usually expires
        self._ui(referer=referer, cookies="browser")
        self._download(info)

    def _check_cancel(self):  # worker thread
        if self._stop.is_set():
            raise yt_dlp.utils.DownloadCancelled()  # yt-dlp lets this through to _download()

    def _hook(self, d):  # worker thread
        if d["status"] == "downloading":
            self._partials.add(d["filename"])
            self._check_cancel()
            if time.monotonic() - self._last_push < 0.1:  # yt-dlp reports many times a second
                return
            self._last_push = time.monotonic()
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            pct = 100 * d.get("downloaded_bytes", 0) / total if total else 0
            eta = f"  ETA {int(d['eta'])}s" if d.get("eta") else ""
            info = d.get("info_dict") or {}  # the format being downloaded: video and audio come one after the other
            part = "Audio · " if info.get("vcodec") == "none" else "Video · " if info.get("acodec") == "none" else ""
            title = info.get("title") or Path(d.get("filename", "")).name
            self._window.set_title(f"{pct:.0f}% · {TITLE}")
            self._ui(pct=pct, status=f"{title}\n{part}{pct:.1f}%  {(d.get('speed') or 0) / 1e6:.2f} MB/s{eta}")
        elif d["status"] == "finished":  # a part is done; the merge of video and audio, if any, follows
            self._ui(pct=100, status="Finishing…")

    def _finished(self, path):  # yt-dlp's post hook: a video is complete, merged and converted
        self._partials.clear()  # its files must never be deleted by a later Cancel (playlists, channels)
        self._last_file = path

    def _download(self, target):  # worker thread; target: a URL, or a yt-dlp info dict from Grab from browser
        opts = build_opts(self._folder, self._cookies, self._referer, self._hook, self._user_agent, self._quality, self._format)
        folder = Path(opts["outtmpl"]).parent  # read first: YoutubeDL rewrites opts["outtmpl"] into a dict
        opts["post_hooks"] = [self._finished]
        self._stop.clear()
        self._partials = set()
        self._last_file = ""
        self._downloading = True
        self._ui(busy=True, downloading=True, pct=0, status="Starting…")
        cancelled = False
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                def urlopen(req, _urlopen=ydl.urlopen):  # after Cancel, yt-dlp still runs every queued HLS fragment:
                    self._check_cancel()                 # fail them here, before each sends a request
                    return _urlopen(req)
                ydl.urlopen = urlopen
                if isinstance(target, dict):
                    ydl.process_ie_result(target, download=True)
                else:
                    ydl.download([target])
            if self._last_file:
                self._ui(pct=100, status=f"Saved: {Path(self._last_file).name}\nIn {folder}", saved=True)
            else:  # nothing new finished: already downloaded, or skipped
                self._ui(pct=100, status=f"Done. Saved to {folder}", saved=False)
        except yt_dlp.utils.DownloadCancelled:
            cancelled = True
        except Exception as e:
            found = [hint for keys, hint in HINTS.items() if any(k in str(e) for k in keys)]
            if "Conversion failed" in str(e) and self._format in FITS:  # the site has no streams that fit
                found.append(("This video doesn't come in a form that fits this format. Choose MP4 or MKV under Show options.",
                              None))
            error = re.sub(r"\s*Use --cookies.*", "", str(e).removeprefix("ERROR: "), flags=re.S)  # CLI advice: no such options here
            self._ui(pct=0, status="".join(["Couldn't download this video."] + [f"\n{h}" for h, _ in found]), error=error,
                     fix=next((fix for _, fix in found if fix), None))
        if cancelled:
            gc.collect()  # yt-dlp leaves the .part files open in the cancelled frames, and Windows won't delete open files
            # X.part, X.part-FragN, X.ytdl and finished-but-unmerged formats; the merged file has another name
            for name in self._partials:
                for f in glob.glob(glob.escape(name) + "*"):
                    with contextlib.suppress(OSError):  # a file left behind beats a window stuck on "Cancelling"
                        os.remove(f)
            self._ui(pct=0, status="Cancelled.")
        if opts.get("cookiefile") == str(GRAB_COOKIES):  # after the with block: YoutubeDL rewrites the file on close
            with contextlib.suppress(OSError):  # still locked: the unlink at exit gets it
                GRAB_COOKIES.unlink(missing_ok=True)
            # the grab's cookies, Referer and browser User-Agent were for that download only
            self._cookies, self._referer, self._user_agent = "none", "", ""
            self._ui(cookies="none", referer="")

    def _closing(self):
        # closing mid-download: cancel first, so the download deletes its partial files, then close. Gives up
        # after 30 s, e.g. during the ffmpeg merge, which Cancel can't interrupt
        if not self._downloading:
            return True
        self._stop.set()
        self._window.hide()
        threading.Thread(target=self._close_after_cleanup, daemon=True).start()
        return False  # not yet

    def _close_after_cleanup(self):
        self._busy.acquire(timeout=30)  # the worker releases it once the partial files are gone
        self._downloading = False
        self._window.destroy()


def check_window():
    """Smoke test: the page loads in the system web view, reaches Python, and uses the bundled font."""
    app = App()
    window = app._window = webview.create_window("Grabbit", str(UI / "index.html"), js_api=app)
    result = {}

    def probe():
        result["ready"] = app._ready.wait(60)
        # ready()'s answer must reach the page (it shows the folder) before the window goes: destroying it first strands
        # pywebview's reply thread, and on macOS the exit then waits for that thread forever
        for _ in range(100):
            if window.evaluate_js('document.getElementById("folder").textContent'):
                break
            time.sleep(0.1)
        result["fonts"] = window.evaluate_js(
            '[...document.fonts].filter(f => f.family.includes("Kantumruy") && f.status === "loaded").length')
        window.destroy()
    webview.start(probe)
    assert result.get("ready"), "the page didn't load, or couldn't reach Python"
    assert result.get("fonts") == 2, f"the bundled Kantumruy Pro didn't load: {result.get('fonts')} of 2 weights"


def main():
    app = App()
    app._window = webview.create_window(TITLE, str(UI / "index.html"), js_api=app,
                                        width=600, height=500, min_size=(480, 400))
    app._window.events.closing += app._closing
    webview.start()
    GRAB_COOKIES.unlink(missing_ok=True)  # closed mid-download

if __name__ == "__main__":
    if smoke := os.environ.get("GRABBIT_SMOKE"):  # build check for the exe: "page_url|folder", grab + download, exit code
        page_url, folder = smoke.split("|")
        if sys.stderr:  # a hang prints where it is to the CI log before the workflow's 3-minute kill (the Windows exe has no stderr)
            import faulthandler
            faulthandler.dump_traceback_later(150, exit=True)
        try:
            check_window()
            assert VERSION == os.environ.get("GRABBIT_VERSION", VERSION), "release version missing from the build"
            info, referer, ua, _ = grab(page_url)
            with yt_dlp.YoutubeDL(build_opts(folder, referer=referer, user_agent=ua)) as ydl:
                # without ffmpeg yt-dlp only warns here, but real merged downloads (YouTube) would fail
                assert FFmpegPostProcessor(ydl).available, "bundled ffmpeg not found"
                ydl.process_ie_result(info, download=True)
                ydl.urlopen("https://pypi.org/simple/yt-dlp/").read()  # HTTPS works: the bundle can verify certificates
            rows = provenance.trace(next(Path(folder).glob("*.mp4")), bundled_ffmpeg())
            assert ["Encoder", "x264"] in [[k, v[:4]] for k, v in rows], rows  # the smoke video is libx264
        except BaseException:  # a --windowed exe has no console: leave the traceback next to the output
            import traceback
            Path(folder, "smoke_error.txt").write_text(traceback.format_exc())
            sys.exit(1)
        sys.exit(0)
    main()
