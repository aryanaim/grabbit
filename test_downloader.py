import tempfile
from pathlib import Path

import yt_dlp

from downloader import App, build_opts, cookies_txt, find_browser, is_stream, target_info

assert is_stream("https://cdn.x/hls/master.m3u8?token=1", "fetch")
assert is_stream("https://cdn.x/v/manifest.mpd", "xhr")
assert is_stream("https://cdn.x/get_file/1/abc.mp4/?br=1", "media")  # progressive mp4 played by <video>
assert not is_stream("https://cdn.x/seg-1.ts", "xhr")
assert not is_stream("https://ads.x/track?src=a.m3u8", "image")  # .m3u8 only in the query string
assert not is_stream("blob:https://x/123", "media")

# manifests go through yt-dlp's extractor (keeps quality selection) with the page title
assert target_info("https://cdn.x/hls/master.m3u8?t=1", "Page") == {"_type": "url_transparent", "url": "https://cdn.x/hls/master.m3u8?t=1", "title": "Page"}
# direct files skip it: it would take the extension from the URL (remote_control.php -> "php") and refuse to save
assert target_info("https://x/get_video/1/243608_720p.mp4/?v=1", "") == {"id": "243608_720p", "title": "243608_720p", "url": "https://x/get_video/1/243608_720p.mp4/?v=1", "ext": "mp4"}

# grabbed browser cookies must load in yt-dlp, session cookies (expires -1) included
txt = cookies_txt([{"domain": ".site.example", "path": "/", "secure": True, "expires": -1, "name": "shield", "value": "ok"},
                   {"domain": "cdn.example", "path": "/", "secure": False, "expires": 2000000000.5, "name": "t", "value": "1"}])
f = Path(tempfile.mkdtemp()) / "c.txt"
f.write_text(txt)
with yt_dlp.YoutubeDL(build_opts("C:/out", browser=str(f))) as ydl:
    assert {(c.domain, c.name) for c in ydl.cookiejar} == {(".site.example", "shield"), ("cdn.example", "t")}

assert build_opts("C:/out", user_agent="UA/1")["http_headers"] == {"User-Agent": "UA/1"}

import sys
assert "ffmpeg_location" not in build_opts("C:/out")  # dev run: ffmpeg from PATH
sys.frozen, sys._MEIPASS = True, "C:/bundle"  # inside the PyInstaller exe: use the bundled ffmpeg
assert build_opts("C:/out")["ffmpeg_location"] == str(Path("C:/bundle/ffmpeg.exe"))
del sys.frozen, sys._MEIPASS
assert find_browser() is None or Path(find_browser()).is_file()

o = build_opts("C:/out")
assert o["outtmpl"].startswith(str(Path("C:/out")))
assert "cookiesfrombrowser" not in o and "http_headers" not in o

o = build_opts("C:/out", browser="firefox", referer="  https://site.example/page  ")
assert o["cookiesfrombrowser"] == ("firefox",)
assert o["http_headers"] == {"Referer": "https://site.example/page"}

o = build_opts("C:/out", browser="C:/x/cookies.txt")  # anything not a browser name is an exported cookie file
assert o["cookiefile"] == "C:/x/cookies.txt" and "cookiesfrombrowser" not in o

app = App()
app.update()
assert app.url.get() == ""  # placeholder text must never read as a URL
assert not app.opts.grid_info()  # options start folded away
app.toggle_options()
assert app.opts.grid_info() and app.opts_btn.cget("text") == "Hide options"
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
app.status.set("Failed: ERROR: HTTP Error 403\nhint")
app.copy_btn.invoke()
assert app.clipboard_get() == "Failed: ERROR: HTTP Error 403\nhint"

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
    raise yt_dlp.utils.DownloadError("ERROR: Failed to decrypt with DPAPI. See issue 10927")
yt_dlp.YoutubeDL.download = fail
app.run(build_opts("C:/out", browser="brave"), "https://x")
assert "export a cookies.txt" in app.q.get()[1]
app.destroy()
print("OK")
