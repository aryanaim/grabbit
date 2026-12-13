import hashlib
import json
import re
import tempfile
import time
from pathlib import Path

import yt_dlp
from webview.util import parse_file_type

from downloader import (GRAB_COOKIES, QUALITIES, VERSION, App, build_opts, cookies_txt, find_browser, is_stream, newer_release,
                        reject_live, target_info, with_scheme)
from downloader import version_key as downloader_version_key

assert is_stream("https://cdn.x/hls/master.m3u8?token=1", "fetch")
assert is_stream("https://cdn.x/v/manifest.mpd", "xhr")
assert is_stream("https://cdn.x/get_file/1/abc.mp4/?br=1", "media")  # progressive mp4 played by <video>
assert not is_stream("https://cdn.x/seg-1.ts", "xhr")
assert not is_stream("https://ads.x/track?src=a.m3u8", "image")  # .m3u8 only in the query string
assert not is_stream("blob:https://x/123", "media")

# manifests go through yt-dlp's extractor (keeps quality selection) with the page title
sha = lambda u: hashlib.sha1(u.encode()).hexdigest()[:8]
assert target_info("https://cdn.x/hls/master.m3u8?t=1", "Page") == {"_type": "url_transparent", "url": "https://cdn.x/hls/master.m3u8?t=1", "title": "Page", "grab_id": sha("https://cdn.x/hls/master.m3u8?t=1")}
# direct files skip it: it would take the extension from the URL (remote_control.php -> "php") and refuse to save
assert target_info("https://x/get_video/1/243608_720p.mp4/?v=1", "") == {"id": "243608_720p", "title": "243608_720p", "url": "https://x/get_video/1/243608_720p.mp4/?v=1", "ext": "mp4", "grab_id": sha("https://x/get_video/1/243608_720p.mp4/?v=1")}
# two pages with the same title whose streams are both "master": different files, not a silent "already downloaded"
a, b = (target_info(f"https://cdn.x/{n}/master.m3u8", "Same title") for n in (1, 2))
with yt_dlp.YoutubeDL(build_opts("C:/out")) as ydl:
    assert ydl.prepare_filename({**a, "id": "master", "ext": "mp4"}) != ydl.prepare_filename({**b, "id": "master", "ext": "mp4"})
    assert ydl.prepare_filename({"id": "abc", "title": "T", "ext": "mp4"}).endswith("T [abc].mp4")  # normal downloads unchanged

# live streams are refused up front: yt-dlp records them with an ffmpeg that Cancel can't stop
live = Path(tempfile.mkdtemp())
try:
    with yt_dlp.YoutubeDL(build_opts(str(live)) | {"quiet": True}) as ydl:
        ydl.process_ie_result({"id": "l", "title": "l", "url": "https://x/l.m3u8", "ext": "mp4", "is_live": True}, download=True)
    raise AssertionError("a live stream must not start downloading")
except yt_dlp.utils.DownloadError as e:
    assert "live stream" in str(e) and not list(live.iterdir())
assert reject_live({"is_live": False}, incomplete=False) is None
assert reject_live({"is_live": True, "playlist_index": 3}, incomplete=True)  # skipped, the playlist goes on
assert downloader_version_key("v1.0.10") > downloader_version_key("v1.0.9") > downloader_version_key("1.0.0")
assert newer_release("v999.0.0") is None  # newest already, or offline: no update offered
assert with_scheme("example.com/v") == "https://example.com/v" and with_scheme("HTTP://x/v") == "HTTP://x/v"

# grabbed browser cookies must load in yt-dlp, session cookies (expires -1) included
txt = cookies_txt([{"domain": ".site.example", "path": "/", "secure": True, "expires": -1, "name": "shield", "value": "ok"},
                   {"domain": "cdn.example", "path": "/", "secure": False, "expires": 2000000000.5, "name": "t", "value": "1"}])
f = Path(tempfile.mkdtemp()) / "c.txt"
f.write_text(txt)
with yt_dlp.YoutubeDL(build_opts("C:/out", cookies=str(f))) as ydl:
    assert {(c.domain, c.name) for c in ydl.cookiejar} == {(".site.example", "shield"), ("cdn.example", "t")}

assert build_opts("C:/out", user_agent="UA/1")["http_headers"] == {"User-Agent": "UA/1"}

import sys
assert "ffmpeg_location" not in build_opts("C:/out")  # dev run: ffmpeg from PATH
sys.frozen, sys._MEIPASS = True, "C:/bundle"  # inside the PyInstaller exe: use the bundled ffmpeg
assert build_opts("C:/out")["ffmpeg_location"] == str(Path("C:/bundle", "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"))
del sys.frozen, sys._MEIPASS
assert find_browser() is None or Path(find_browser()).is_file()

assert Path(build_opts("C:/out")["js_runtimes"]["node"]["path"]).is_file()  # YouTube needs a JS runtime

o = build_opts("C:/out")
assert o["outtmpl"].startswith(str(Path("C:/out")))
assert "cookiefile" not in o and "http_headers" not in o

o = build_opts("C:/out", referer="  https://site.example/page  ")
assert o["http_headers"] == {"Referer": "https://site.example/page"}

o = build_opts("C:/out", cookies="C:/x/cookies.txt")
assert o["cookiefile"] == "C:/x/cookies.txt"

# Quality: the largest height at or below the choice, else the smallest above it; "best" leaves yt-dlp's own pick
fmts = [{"format_id": str(h), "url": f"https://x/{h}.mp4", "ext": "mp4", "height": h, "vcodec": "avc1", "acodec": "mp4a"}
        for h in (360, 720, 1080)]
def picked(quality):
    with yt_dlp.YoutubeDL(build_opts("C:/out", quality=quality) | {"quiet": True}) as ydl:
        return ydl.process_ie_result({"id": "q", "title": "q", "formats": fmts}, download=False)["format_id"]
assert [picked(q) for q in ("best", "1080", "720", "480", "240")] == ["1080", "1080", "720", "360", "360"]
assert "format_sort" not in build_opts("C:/out")
# Audio only: the best audio-only track, converted to m4a; a site without one gives its best file, whose audio is kept
o = build_opts("C:/out", quality="audio")
assert o["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}] and "format_sort" not in o
with yt_dlp.YoutubeDL(o | {"quiet": True}) as ydl:
    tracks = fmts + [{"format_id": "a", "url": "https://x/a.m4a", "ext": "m4a", "vcodec": "none", "acodec": "mp4a"}]
    assert ydl.process_ie_result({"id": "q", "title": "q", "formats": tracks}, download=False)["format_id"] == "a"
assert picked("audio") == "1080"
# the page's Quality list is the one Python accepts
assert re.findall(r'<option value="([^"]+)"', (Path(__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")) == list(QUALITIES)

# The window: a stand-in records what Python sends the page (ui.update), so this runs without a display
class FakeWindow:
    def __init__(self):
        self.pushed, self.hidden, self.destroyed, self.dialog = [], False, False, None

    def run_js(self, script):
        assert script.startswith("ui.update(") and script.endswith(")")
        self.pushed.append(json.loads(script[len("ui.update("):-1]))

    def create_file_dialog(self, *args, file_types=(), **kwargs):
        for f in file_types:
            parse_file_type(f)  # pywebview's own check: a bad filter raises before the dialog opens
        return self.dialog

    def hide(self):
        self.hidden = True

    def destroy(self):
        self.destroyed = True


def page(app):  # what the page shows now: every push merged, latest wins
    state = {}
    for push in app._window.pushed:
        state.update(push)
    return state


def settle(app):  # wait for the worker thread to finish
    assert app._busy.acquire(timeout=10)
    app._busy.release()


import downloader
downloader.SETTINGS = Path(tempfile.mkdtemp()) / "Grabbit" / "settings.json"  # never the real user's settings
app = App()
app._window = FakeWindow()
assert VERSION == "" and app.ready() == {"folder": str(Path.home() / "Downloads"), "quality": "best"}  # no update check
api = {n for n in dir(app) if not n.startswith("_")}  # what pywebview hands the page: methods only, no state
assert api == {"ready", "download", "grab", "cancel", "pick_folder", "pick_cookies", "clear_cookies", "open_releases",
               "clipboard", "set_quality", "show_file"}, api
assert isinstance(app.clipboard(), str)

app.download("   ")  # empty URL: must not start a download
assert page(app)["status"] == "Paste a URL first." and not app._busy.locked()
app.grab("")
assert page(app)["status"] == "Paste the video page URL first." and not app._busy.locked()
real_find, downloader.find_browser = downloader.find_browser, lambda: None  # a PC without Brave/Chrome
app.grab("https://site.example/v/1")
assert "Brave or Google Chrome" in page(app)["status"] and not app._busy.locked()
downloader.find_browser = real_find

# Save to and Cookies come from Python's file dialogs
app._window.dialog = (str(Path("C:/picked")),)
app.pick_folder()
assert page(app)["folder"] == str(Path("C:/picked")) and app._folder == str(Path("C:/picked"))
app._window.dialog = ("C:/x/cookies.txt",)
app.pick_cookies()
assert page(app)["cookies"] == "C:/x/cookies.txt" and app._cookies == "C:/x/cookies.txt"
app.clear_cookies()
assert page(app)["cookies"] == "none" and app._cookies == "none"
app._window.dialog = None  # dialog cancelled: nothing changes
app.pick_folder()
assert app._folder == str(Path("C:/picked"))

# Save to and Quality are remembered between launches; a missing folder or a damaged file means the defaults
kept = tempfile.mkdtemp()
app._window.dialog = (kept,)
app.pick_folder()
app.set_quality("720")
app.set_quality("999")  # not on the list: ignored
again = App()
assert (again._folder, again._quality) == (kept, "720") and again.ready()["quality"] == "720"
Path(kept).rmdir()
assert (App()._folder, App()._quality) == (str(Path.home() / "Downloads"), "720")  # the folder is gone
downloader.SETTINGS.write_text("{damaged")
assert (App()._folder, App()._quality) == (str(Path.home() / "Downloads"), "best")
app._folder = "C:/out"

# the update link
real_newer, downloader.newer_release = downloader.newer_release, lambda current: "v1.2.3"
app._check_update()
assert page(app)["update"] == "v1.2.3"
downloader.newer_release = real_newer

# an unexpected error in the worker shows up and unlocks the window
assert app._busy.acquire(blocking=False)
app._work(lambda arg: 1 / 0, None)
assert page(app)["status"].startswith("Failed: unexpected error: ZeroDivisionError") and page(app)["busy"] is False
assert not app._busy.locked() and not app._downloading

yt_dlp.YoutubeDL.download = lambda self, urls: 0  # no network; real __init__ still rewrites opts["outtmpl"] into a dict
app._download("https://x")
assert page(app)["status"] == f"Done. Saved to {Path('C:/out')}" and page(app)["pct"] == 100
assert page(app)["saved"] is False  # nothing finished (already downloaded, or skipped): no Show in folder

# Show in folder: offered once a file is finished, and opens Explorer / Finder with that file selected
saved_file = str(Path("C:/out/V [v].mp4"))
def finishes(self, urls):
    for post_hook in self.params["post_hooks"]:
        post_hook(saved_file)
yt_dlp.YoutubeDL.download = finishes
app._download("https://x")
assert page(app)["saved"] is True
opened = []
real_popen, downloader.subprocess.Popen = downloader.subprocess.Popen, opened.append
app.show_file()
downloader.subprocess.Popen = real_popen
assert opened == [["open", "-R", saved_file] if sys.platform == "darwin" else f'explorer /select,"{saved_file}"']

seen = []
yt_dlp.YoutubeDL.process_ie_result = lambda self, info, download: seen.append((info, download))
app._download({"id": "a", "title": "a", "url": "https://x/a.mp4", "ext": "mp4"})  # grabbed target
assert seen == [({"id": "a", "title": "a", "url": "https://x/a.mp4", "ext": "mp4"}, True)]

def fail(self, urls):
    raise yt_dlp.utils.DownloadError("ERROR: [youtube] a: Sign in to confirm your age. Use --cookies-from-browser or "
                                     "--cookies for the authentication.")
yt_dlp.YoutubeDL.download = fail
app._download("https://x")
assert "Export a cookies.txt" in page(app)["status"]  # yt-dlp's login error speaks CLI: point to the app's Cookies option
def disk_full(self, urls):
    raise OSError(28, "No space left on device")
yt_dlp.YoutubeDL.download = disk_full
app._download("https://x")
assert page(app)["status"].count("Your disk is full") == 1  # two matching substrings, one hint

# Grab: a closed browser window is a cancel, and an empty error message still says something
def raises(e):
    def f(*a):
        raise e
    return f
real_grab, downloader.grab = downloader.grab, raises(Exception("Target page, context or browser has been closed"))
app._grab("https://x")
assert page(app)["status"] == "Grab cancelled: the browser window was closed."
downloader.grab = raises(RuntimeError())
app._grab("https://x")
assert page(app)["status"] == "Grab failed: RuntimeError"
downloader.grab = real_grab

# Cancel: the hook raises once stop is set, and only this download's leftovers are deleted
out = Path(tempfile.mkdtemp())
video, audio = out / "T [x].f1.mp4", out / "T [x].f2.m4a"  # [x]: glob must read the brackets literally
done = out / "Earlier [p1].mp4"  # a playlist's first video, finished before Cancel: must survive
keep = [out / "T [x].mp4", out / "Other.mp4", done]  # an earlier finished download, an unrelated file
for p in [video, Path(f"{audio}.part"), Path(f"{audio}.part-Frag3"), Path(f"{audio}.ytdl"), *keep]:
    p.write_text("x")
def cancelled(self, urls):
    app._hook({"status": "downloading", "filename": str(done)})
    for post_hook in self.params["post_hooks"]:  # yt-dlp calls these once a video is complete
        post_hook(str(done))
    app._hook({"status": "downloading", "filename": str(video)})  # video format done...
    app._hook({"status": "downloading", "filename": str(audio)})  # ...audio half way
    app.cancel()
    try:
        app._hook({"status": "downloading", "filename": str(audio)})
        raise AssertionError("hook must raise once Cancel is pressed")
    except yt_dlp.utils.DownloadCancelled:
        pass
    self.urlopen("https://x/next-fragment")  # raises DownloadCancelled before any request is sent
yt_dlp.YoutubeDL.download = cancelled
app._folder = str(out)
app._download("https://x")
assert page(app)["status"] == "Cancelled." and sorted(out.iterdir()) == sorted(keep)

# Grab's cookie file is gone after its download (YoutubeDL rewrites it on close), and its settings are forgotten
yt_dlp.YoutubeDL.download = lambda self, urls: 0
app._folder = "C:/out"
GRAB_COOKIES.write_text(txt)
app._cookies, app._referer, app._user_agent = str(GRAB_COOKIES), "https://grabbed.example/page", "GrabbedBrowser/1"
app._download("https://x")
assert not GRAB_COOKIES.exists()
assert (app._cookies, app._referer, app._user_agent) == ("none", "", "")  # not sent with later downloads
assert page(app)["cookies"] == "none" and page(app)["referer"] == ""
app._cookies = str(f)
app._download("https://x")  # the user's own cookies.txt stays
assert f.exists() and app._cookies == str(f)
app._cookies = "none"

# a real run through the button: one at a time, https:// added, the page told busy -> downloading -> idle
urls_seen = []
def slow(self, urls):
    urls_seen.extend(urls)
    time.sleep(0.3)
yt_dlp.YoutubeDL.download = slow
app._window.pushed.clear()
app.download("example.com/v", "  https://page.example  ")
app.download("example.com/second")  # while busy: ignored
settle(app)
assert urls_seen == ["https://example.com/v"] and app._referer == "https://page.example"
assert {"busy": True, "downloading": True, "pct": 0, "status": "Starting…"} in app._window.pushed
assert app._window.pushed[-1] == {"busy": False} and page(app)["status"].startswith("Done")

# Closing the window mid-download cancels first, so the download deletes its partial file, then the app closes
assert app._closing() is True  # idle: close at once
part = Path(f"{out / 'Long [y].mp4'}.part")
part.write_text("x")
def endless(self, urls):
    while True:
        app._hook({"status": "downloading", "filename": str(part)[:-5]})  # raises once closing cancels
        time.sleep(0.02)
yt_dlp.YoutubeDL.download = endless
app._folder = str(out)
app.download("https://x")
while not app._downloading:
    time.sleep(0.01)
assert app._closing() is False and app._window.hidden  # hidden at once, still cleaning up
end = time.time() + 10
while not app._window.destroyed and time.time() < end:
    time.sleep(0.02)
assert app._window.destroyed and not part.exists() and sorted(out.iterdir()) == sorted(keep)
print("OK")
