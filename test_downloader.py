import hashlib
import tempfile
import time
from pathlib import Path

import yt_dlp

from downloader import (GRAB_COOKIES, VERSION, App, build_opts, cookies_txt, find_browser, is_stream, newer_release,
                        reject_live, target_info, with_scheme)
from downloader import caps, version_key as downloader_version_key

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

app = App()
app.update()
assert app.url.get() == ""  # placeholder text must never read as a URL
assert VERSION == "" and app.title() == "Grabbit"  # source checkout: no version in the title, no update check
assert not app.update_btn.winfo_manager()
assert app.family == "Kantumruy Pro"  # bundled, loaded on Windows and macOS
app.show_update("v1.2.3")
assert app.update_btn.winfo_manager() == "grid" and app.update_btn.cget("text") == caps("Update available: v1.2.3")
assert not app.opts.grid_info()  # options start folded away
app.toggle_options()
assert app.opts.grid_info() and app.opts_btn.cget("text") == caps("Hide options")
app.toggle_options()
assert not app.opts.grid_info()
app.start()  # empty URL: must not start a download
assert "URL" in app.status.get() and app.btn.cget("state") == "normal"
app.start_grab()  # same guard for grabbing
assert "URL" in app.status.get() and app.grab_btn.cget("state") == "normal"
import downloader
real_find, downloader.find_browser = downloader.find_browser, lambda: None  # recipient without Brave/Chrome
app.url.set("https://site.example/v/1")
app.start_grab()
assert "Brave or Google Chrome" in app.status.get() and app.grab_btn.cget("state") == "normal"
downloader.find_browser = real_find
app.url.set("")
app.referer.set("https://x")
app.referer.set("")
assert app.referer.entry._entry.get() == "Page the video plays on (optional)"  # clearing an unfocused field keeps its placeholder
app.clipboard_clear()
app.clipboard_append("  https://pasted.example/v  ")
app.paste_into(app.url.entry)  # the right-click Paste
assert app.url.get() == "https://pasted.example/v"
app.url.set("")
app.after(0, lambda: 1 / 0)  # an error in a Tk callback must show up, not vanish (no console in the windowed build)
app.update()
assert app.status.get().startswith("Failed: unexpected error: ZeroDivisionError")
app.q.put(lambda: 1 / 0)  # a failing handed-back callable must not stop the queue polling
app.q.put((50, "still polling"))
end = time.time() + 1
while time.time() < end:
    app.update()
assert app.status.get() == "still polling"  # Copy only shows for errors
app.status.set("Failed: ERROR: HTTP Error 403\nhint")
assert app.copy_btn.winfo_manager() == "grid"
app.copy_btn.invoke()
assert app.clipboard_get() == "Failed: ERROR: HTTP Error 403\nhint"
app.status.set("Starting…")  # a new download hides it again
assert not app.copy_btn.winfo_manager()
app.status.set("Grab failed: Target closed")
assert app.copy_btn.winfo_manager() == "grid"

yt_dlp.YoutubeDL.download = lambda self, urls: 0  # no network; real __init__ still rewrites opts["outtmpl"] into a dict
app.run(build_opts("C:/out"), "https://x")
assert app.q.get()[1] == f"Done. Saved to {Path('C:/out')}"
app.q.get()

seen = []
yt_dlp.YoutubeDL.process_ie_result = lambda self, info, download: seen.append((info, download))
app.run(build_opts("C:/out"), {"id": "a", "title": "a", "url": "https://x/a.mp4", "ext": "mp4"})  # grabbed target
assert seen == [({"id": "a", "title": "a", "url": "https://x/a.mp4", "ext": "mp4"}, True)]
app.q.get(), app.q.get()

def fail(self, urls):
    raise yt_dlp.utils.DownloadError("ERROR: [youtube] a: Sign in to confirm your age. Use --cookies-from-browser or "
                                     "--cookies for the authentication.")
yt_dlp.YoutubeDL.download = fail
app.run(build_opts("C:/out"), "https://x")
assert "Export a cookies.txt" in app.q.get()[1]  # yt-dlp's login error speaks CLI: point to the app's Cookies option
app.q.get()
def disk_full(self, urls):
    raise OSError(28, "No space left on device")
yt_dlp.YoutubeDL.download = disk_full
app.run(build_opts("C:/out"), "https://x")
assert app.q.get()[1].count("Your disk is full") == 1  # two matching substrings, one hint
app.q.get()

# Grab: a closed browser window is a cancel, and an empty error message still says something
def raises(e):
    def f(*a):
        raise e
    return f
real_grab, downloader.grab = downloader.grab, raises(Exception("Target page, context or browser has been closed"))
app.run_grab("https://x")
assert app.q.get()[1] == "Grab cancelled: the browser window was closed." and app.q.get() is None
downloader.grab = raises(RuntimeError())
app.run_grab("https://x")
assert app.q.get()[1] == "Grab failed: RuntimeError" and app.q.get() is None
downloader.grab = real_grab

# Cancel: the hook raises once stop is set, and only this download's leftovers are deleted
out = Path(tempfile.mkdtemp())
video, audio = out / "T [x].f1.mp4", out / "T [x].f2.m4a"  # [x]: glob must read the brackets literally
done = out / "Earlier [p1].mp4"  # a playlist's first video, finished before Cancel: must survive
keep = [out / "T [x].mp4", out / "Other.mp4", done]  # an earlier finished download, an unrelated file
for p in [video, Path(f"{audio}.part"), Path(f"{audio}.part-Frag3"), Path(f"{audio}.ytdl"), *keep]:
    p.write_text("x")
def cancelled(self, urls):
    app.hook({"status": "downloading", "filename": str(done)})
    for post_hook in self.params["post_hooks"]:  # yt-dlp calls these once a video is complete
        post_hook(str(done))
    app.hook({"status": "downloading", "filename": str(video)})  # video format done...
    app.hook({"status": "downloading", "filename": str(audio)})  # ...audio half way
    app.stop.set()
    try:
        app.hook({"status": "downloading", "filename": str(audio)})
        raise AssertionError("hook must raise once Cancel is pressed")
    except yt_dlp.utils.DownloadCancelled:
        pass
    self.urlopen("https://x/next-fragment")  # raises DownloadCancelled before any request is sent
yt_dlp.YoutubeDL.download = cancelled
app.stop.clear()
app.run(build_opts(str(out)), "https://x")
assert list(iter(app.q.get, None))[-1] == (0, "Cancelled.")
assert sorted(out.iterdir()) == sorted(keep)

# Grab's cookie file is gone after its download (YoutubeDL rewrites it on close), and Cookies goes back to none
yt_dlp.YoutubeDL.download = lambda self, urls: 0
GRAB_COOKIES.write_text(txt)
app.cookies.set(str(GRAB_COOKIES))
app.referer.set("https://grabbed.example/page")
app.user_agent = "GrabbedBrowser/1"
app.run(build_opts("C:/out", cookies=str(GRAB_COOKIES)), "https://x")
assert not GRAB_COOKIES.exists()
for item in iter(app.q.get, None):
    callable(item) and item()
assert app.cookies.get() == "none" and app.referer.get() == "" and app.user_agent == ""  # not sent with later downloads
app.run(build_opts("C:/out", cookies=str(f)), "https://x")  # the user's own cookies.txt stays
assert f.exists()
list(iter(app.q.get, None))

# Cancel shows only while a download runs; a link without https:// still works
assert not app.cancel_btn.winfo_manager()
urls_seen = []
yt_dlp.YoutubeDL.download = lambda self, urls: urls_seen.extend(urls)
app.url.set("example.com/v")
app.start()
assert app.cancel_btn.winfo_manager() == "pack" and not app.btn.winfo_manager()  # CANCEL takes DOWNLOAD's place
while app.btn.cget("state") == "disabled":
    app.update()
assert not app.cancel_btn.winfo_manager() and app.btn.winfo_manager() == "pack" and app.status.get().startswith("Done")
assert app.pct.cget("text") == "100%" and caps("Saving to") in app.where.cget("text")
assert urls_seen == ["https://example.com/v"]

# Closing the window mid-download cancels first, so the download deletes its partial file, then the app exits
part = Path(f"{out / 'Long [y].mp4'}.part")
part.write_text("x")
def endless(self, urls):
    while True:
        app.hook({"status": "downloading", "filename": str(part)[:-5]})  # raises once close() cancels
        time.sleep(0.02)
yt_dlp.YoutubeDL.download = endless
app.folder.set(str(out))
app.start()
app.close()
assert app.state() == "withdrawn"  # hidden at once, still cleaning up
app.mainloop()  # returns once close() has destroyed the window
assert not part.exists() and sorted(out.iterdir()) == sorted(keep)
print("OK")
