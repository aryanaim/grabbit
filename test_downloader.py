import hashlib
import json
import re
import contextlib
import io
import tempfile
import time
from pathlib import Path

import yt_dlp
from webview.util import parse_file_type

from downloader import (FORMATS, GRAB_COOKIES, QUALITIES, VERSION, App, build_opts, cookies_txt, find_browser, is_stream,
                        newer_release, reject_live, target_info, with_scheme)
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
def picked(quality="best", fmt="mp4", formats=fmts):
    with yt_dlp.YoutubeDL(build_opts("C:/out", quality=quality, fmt=fmt) | {"quiet": True}) as ydl:
        return ydl.process_ie_result({"id": "q", "title": "q", "formats": formats}, download=False)["format_id"]
assert [picked(q) for q in ("best", "1080", "720", "480", "240")] == ["1080", "1080", "720", "360", "360"]
assert "format_sort" not in build_opts("C:/out")
# Format: MP4 as before Format existed; the other video formats also remux a video that came as one file
o = build_opts("C:/out")
assert o["merge_output_format"] == "mp4" and "postprocessors" not in o
o = build_opts("C:/out", quality="720", fmt="mkv")
assert o["merge_output_format"] == "mkv" and o["format_sort"] == ["res:720"]
assert o["postprocessors"] == [{"key": "FFmpegVideoRemuxer", "preferedformat": "mkv"}]  # yt-dlp's spelling
# video is never re-encoded: WebM, MOV, AVI and FLV take the best streams that fit them as they are, else the best of any
split = [{"format_id": "av1", "url": "https://x/av1", "ext": "mp4", "height": 2160, "vcodec": "av01.0.12M.08", "acodec": "none"},
         {"format_id": "vp9", "url": "https://x/vp9", "ext": "webm", "height": 1080, "vcodec": "vp09.00.40.08", "acodec": "none"},
         {"format_id": "avc", "url": "https://x/avc", "ext": "mp4", "height": 1080, "vcodec": "avc1.640028", "acodec": "none"},
         {"format_id": "op", "url": "https://x/opus", "ext": "webm", "vcodec": "none", "acodec": "opus", "abr": 130},
         {"format_id": "aac", "url": "https://x/aac", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128}]
assert {f: picked(fmt=f, formats=split) for f in ("mp4", "mkv", "webm", "mov", "avi", "flv")} == {
    "mp4": "av1+op", "mkv": "av1+op", "webm": "av1+op", "mov": "avc+aac", "avi": "avc+aac", "flv": "avc+aac"}
assert picked("720", "webm", split) == "vp9+op"  # with Quality: the fitting stream nearest 720p
assert picked(fmt="mov", formats=split[:2] + split[3:4]) == "av1+op"  # nothing fits: the best, which FFmpeg will refuse
assert picked(fmt="mov") == "1080"  # single files that fit
# audio only: the best audio-only track, converted; a site without one gives its best file, whose audio is kept.
# Quality is for video only
assert build_opts("C:/out", fmt="mp3")["postprocessors"] == [
    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"}]
o = build_opts("C:/out", quality="720", fmt="m4a")
assert o["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}] and "format_sort" not in o
with yt_dlp.YoutubeDL(o | {"quiet": True}) as ydl:
    tracks = fmts + [{"format_id": "a", "url": "https://x/a.m4a", "ext": "m4a", "vcodec": "none", "acodec": "mp4a"}]
    assert ydl.process_ie_result({"id": "q", "title": "q", "formats": tracks}, download=False)["format_id"] == "a"
assert picked(fmt="m4a") == "1080"
# the page's Quality and Format lists are the ones Python accepts
html = (Path(__file__).parent / "ui" / "index.html").read_text(encoding="utf-8")
lists = {k: re.findall(r'<option value="([^"]+)"', v) for k, v in re.findall(r'<select id="(\w+)">(.*?)</select>', html, re.S)}
assert lists == {"format": list(FORMATS), "quality": list(QUALITIES)}, lists
import shutil
import subprocess
if shutil.which("ffmpeg"):  # with a real ffmpeg (release builds have one): a video that came as one file, in each format
    src = Path(tempfile.mkdtemp()) / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=5", "-f", "lavfi", "-i", "sine",
                    "-t", "1", "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
    def saved(fmt, source):
        out = Path(tempfile.mkdtemp())
        with yt_dlp.YoutubeDL(build_opts(str(out), fmt=fmt) | {"quiet": True, "noprogress": True,
                                                                 "enable_file_urls": True}) as ydl:
            ydl.process_ie_result({"id": "f", "title": "f", "url": source.as_uri(), "ext": source.suffix[1:]}, download=True)
        return [f.name for f in out.iterdir()]
    for fmt in FORMATS:
        if fmt != "webm":
            assert saved(fmt, src) == [f"f [f].{ {'vorbis': 'ogg'}.get(fmt, fmt) }"], fmt
    try:  # H.264 doesn't fit in WebM: FFmpeg refuses it rather than re-encode
        with contextlib.redirect_stderr(io.StringIO()):
            saved("webm", src)
        raise AssertionError("H.264 went into a WebM")
    except yt_dlp.utils.DownloadError as e:
        assert "Conversion failed" in str(e), e
    encoders = subprocess.run(["ffmpeg", "-v", "error", "-encoders"], capture_output=True, text=True).stdout
    if webm_codec := next((c for c in ("libvpx-vp9", "libaom-av1", "libsvtav1") if c in encoders), None):
        vp = src.with_name("vp.webm")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=5", "-f", "lavfi", "-i", "sine",
                        "-t", "1", "-c:v", webm_codec, "-cpu-used", "8", "-c:a", "libopus", str(vp)], check=True)
        assert saved("webm", vp) == ["f [f].webm"]

# Trace a video: ffmpeg's report (real ones, IDs changed) and the start of the file -> where the video has been
from fingerprints import FIELDS, SIGNATURES
from provenance import encoding, match, parse_dump, report, trace
tiktok = parse_dump("""Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 't.mp4':
  Metadata:
    major_brand     : isom
    minor_version   : 512
    compatible_brands: isomiso2mp41
    aigc_info       : {"aigc_label_type":0}
    comment         : vid:v15044gf0000aaaaaaaaaaaaaaaaaaaa
    vid_md5         : 0123456789abcdef0123456789abcdef
    encoder         : Lavf58.76.100
  Duration: 00:00:51.70, start: 0.000000, bitrate: 487 kb/s
  Stream #0:0[0x1](und): Audio: aac (HE-AACv2) (mp4a / 0x6134706D), 44100 Hz, stereo, fltp, 48 kb/s (default)
    Metadata:
      handler_name    : SoundHandler
  Stream #0:1[0x2](und): Video: hevc (Main) (hvc1 / 0x31637668), yuv420p(tv, bt709), 576x1024, 432 kb/s, SAR 1:1 DAR 9:16, 30 fps, 30 tbr, 15360 tbn (default)
    Metadata:
      handler_name    : VideoHandler
At least one output file must be specified""")
assert "Duration" not in tiktok[0] and [s["tags"] for s in tiktok[1]] == [{"handler_name": "SoundHandler"}, {"handler_name": "VideoHandler"}]
sei = b"\x00\x01N\x01\x05,\xa2\xde\t\xb5\x17G\xdb\xbbU\xa4\xfe\x7f\xc2\xfcNByteVC1-v1.10.0.4 \x80\x00"  # its UUID ends in "N"
assert report(*tiktok, sei) == [["Seen on", "TikTok: vid_md5 tag, aigc_info tag, ByteVC1-v1.10.0.4 encoder"],
                                ["Video", "hevc (Main), 576x1024"], ["Encoder", "ByteVC1-v1.10.0.4"],
                                ["Written by", "FFmpeg (Lavf58.76.100)"],
                                ["AI label", '{"aigc_label_type":0} (TikTok\'s AI-generated content label)'],
                                ["TikTok ID", "v15044gf0000aaaaaaaaaaaaaaaaaaaa"]]
# merged by Grabbit: the container's own tags are FFmpeg's now, but the handler names and the bitstream still tell
merged = parse_dump("""Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':
  Metadata:
    major_brand     : isom
    encoder         : Lavf63.1.101
  Duration: 00:01:54.37, start: 0.000000, bitrate: 336 kb/s
  Stream #0:0[0x1](und): Video: h264 (Main) (avc1 / 0x31637661), yuv420p(progressive), 640x360, 202 kb/s, 23.98 fps (default)
    Metadata:
      handler_name    : Twitter-vork muxer
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 128 kb/s (default)
    Metadata:
      handler_name    : Twitter-vork muxer""")
x264 = b"\xee\xefx264 - core 164 r3095 baee400 - H.264/MPEG-4 AVC codec - options: cabac=1\x80"
assert report(*merged, x264 * 3) == [["Seen on", "X (Twitter): handler Twitter-vork muxer"], ["Video", "h264 (Main), 640x360"],
                                     ["Encoder", "x264 - core 164 r3095"], ["Written by", "FFmpeg (Lavf63.1.101)"]]
assert report(*merged, x264, "Lavf63.1.101")[-1] == [  # traced with the same FFmpeg that merged it
    "Written by", "FFmpeg (Lavf63.1.101), the version Grabbit uses: most likely Grabbit itself, saving the download"]
# a phone's own file: device, time and place; chapter titles and side data stay out, a value's next line joins it
phone = parse_dump("""Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'IMG_0001.MOV':
  Metadata:
    major_brand     : qt
    creation_time   : 2026-03-01T10:00:00.000000Z
    com.apple.quicktime.location.ISO6709: +48.8584+002.2945+035.000/
    com.apple.quicktime.make: Apple
    com.apple.quicktime.model: iPhone 15 Pro
    com.apple.quicktime.software: 18.3
    com.apple.quicktime.creationdate: 2026-03-01T11:00:00+0100
    comment         : line one
                    : line two
  Duration: 00:00:03.00, start: 0.000000, bitrate: 9000 kb/s
  Chapters:
    Chapter #0:0: start 0.000000, end 3.000000
      Metadata:
        title           : Chapter 1
  Stream #0:0[0x1](und): Video: hevc (Main 10) (hvc1 / 0x31637668), yuv420p10le(tv, bt2020nc/bt2020/arib-std-b67), 1920x1080, 9000 kb/s, 30 fps (default)
    Metadata:
      handler_name    : Core Media Video
    Side data:
      displaymatrix: rotation of -90.00 degrees""")
assert phone[0]["comment"] == "line one\nline two" and "title" not in phone[0]
assert phone[1] == [{"codec": phone[1][0]["codec"], "tags": {"handler_name": "Core Media Video"}}]
phone_none = "No platform Grabbit knows left a trace. The file may have been re-encoded, or come from somewhere new."
assert report(*phone, b"") == [
    ["Seen on", phone_none],
    ["Device", "Apple iPhone 15 Pro, software 18.3"], ["Recorded", "2026-03-01 11:00:00 UTC+01:00"],
    ["Location", "48.8584° N, 2.2945° E (the GPS position it was recorded at)"],
    ["Video", "hevc (Main 10), 1920x1080"], ["Handler", "Core Media Video"], ["File date", "2026-03-01 10:00:00 UTC"]]
assert dict(report({"location": "-33.8568+151.2153/", "com.apple.quicktime.creationdate": "2026-03-01T11:00:00Z"}, [], b""))\
    == {"Seen on": phone_none, "Location": "33.8568° S, 151.2153° E (the GPS position it was recorded at)",
        "Recorded": "2026-03-01T11:00:00Z"}  # south of the equator; a time it can't read stays as written
assert report({"location": "+4851+00217/"}, [], b"")[1] == ["Location", "+4851+00217/ (the GPS position it was recorded at)"]
assert report({"com.android.version": "14"}, [], b"~Elemental Video Engine(tm) www")[1:] == [
    ["Device", "Android 14"], ["Encoder", "Elemental Video Engine (AWS, used by Pinterest and many other sites)"]]
# the video stream's encoder tag (a Pornhub download): an FFmpeg hardware encoder, and a non-FFmpeg one as written
qsv = parse_dump("""  Stream #0:0[0x1](eng): Video: h264 (High) (avc1 / 0x31637661), yuv420p, 1920x1080, 5007 kb/s, 30 fps (default)
    Metadata:
      handler_name    : VideoHandler
      encoder         : Lavc62.28.102 h264_qsv""")
assert report(*qsv, b"")[2:] == [["Encoded", "FFmpeg h264_qsv (Lavc62.28.102), the Intel Quick Sync hardware encoder"]]
qsv[1][0]["tags"]["encoder"] = "AVC Coding"
assert report(*qsv, b"")[2:] == [["Encoded", "AVC Coding"]]
# encoder settings from trace_headers: 3 s at 25 fps, a keyframe each second, I P B B in decode order
line = "[trace_headers @ 0000020f3a1c] {}".format
dump = ["Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'v.mp4':",
        "  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p, 640x360, 500 kb/s, 25 fps, 25 tbr (default)",
        line("Sequence Parameter Set"), line("8           profile_idc                                          01100100 = 100"),
        line("51          pic_width_in_mbs_minus1                             000100111 = 39"),  # the size: left out
        line("Supplemental Enhancement Information"), line("0           payload_type                       00000101 = 5")]
for gop in range(3):
    frames = [(True, gop * 25)] + [(False, gop * 25 + i + d) for i in range(1, 25, 3) for d in (2, 0, 1)]
    for n, (key, pts) in enumerate(frames):
        dump += [line(f"Packet: 900 bytes, {'key frame, ' if key else ''}pts {pts}, dts {pts - 2}, duration 1."),
                 line("Slice Header"), line("0           cabac_init_idc                            1 = 0"),  # kept: 75 frames agree
                 line(f"1           num_ref_idx_active_override_flag          1 = {n % 2}"),  # changes: left out
                 line(f"2           slice_qp_delta                            1 = {n % 7}")]  # rate control: left out
assert encoding("\n".join(dump)) == {"codec": "h264", "Sequence Parameter Set.profile_idc": 100,
                                     "Slice Header.cabac_init_idc": 0, "keyframe_interval": 1.0, "reordered_run": 2}
assert encoding("Input #0 ...\n  Stream #0:0: Video: h264, 25 fps") == {}  # no trace_headers output
# the file's own words can't pose as its stream (a title with "0 fps" once divided by zero); fields printed without
# bits, and packets without a pts or marked corrupt, still count
tricky = ["Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'Stream #0:0: Video: vp9 9 fps.mp4':", "  Metadata:",
          "    title           : Stream #0:0: Video: hevc 0 fps",
          "  Stream #0:0[0x1](und): Video: h264 (High), yuv420p, 640x360, 25 fps, 25 tbr (default)",
          line("Sequence Parameter Set"), line("8           profile_idc                                          01100100 = 100"),
          line("63          tile_cols_log2                                                 = 0"),
          line("64          frame_mbs_only_flag                                         1 = 1"),
          line("Packet: 900 bytes, key frame, no pts, dts 0, duration 1."),
          line("Packet: 400 bytes, corrupt, pts 2, dts 1, duration 1."), line("Packet: 400 bytes, pts 1, dts 2, duration 1.")]
assert encoding("\n".join(tricky)) == {"codec": "h264", "Sequence Parameter Set.profile_idc": 100,
                                       "Sequence Parameter Set.frame_mbs_only_flag": 1, "reordered_run": 1}
assert "reordered_run" not in encoding("\n".join(tricky[:-2]))  # no packet has a pts (raw .h264, AVI): unknown, not 0
# the shipped table: every sample has one value per setting compared (zip in match() would cut a short row silently)
assert all(len(values) == len(FIELDS[codec]) for _, codec, values in SIGNATURES) and SIGNATURES
fields = {"h264": ["a", "b", "c", "d"]}
signatures = [["YouTube", "h264", [1, 2, 3, 4]], ["X (Twitter)", "h264", [1, 2, 5, 6]], [None, "h264", [1, 9, 9, 9]]]
assert match({"codec": "h264", "a": 1, "b": 2, "c": 3, "d": 4}, fields, signatures) == ("YouTube", "h264", 4, 4)
assert match({"codec": "h264", "a": 1, "b": 2, "c": 3, "d": 6}, fields, signatures) is None  # 1 off YouTube and X alike
assert match({"codec": "h264", "a": 1, "b": 9, "c": 9, "d": 4}, fields, signatures) is None  # nearest: no platform's
assert match({"codec": "hevc", "a": 1}, fields, signatures) is None  # no samples of its codec
assert report({}, [], b"", settings=("YouTube", "av1", 58, 60))[0] == ["Seen on", "YouTube: its AV1 encoder settings (58 of 60 match)"]
if shutil.which("ffmpeg"):  # all of it with a real ffmpeg (release builds have one): a libx264 clip, a path with é and a space
    clip = Path(tempfile.mkdtemp()) / "clip é.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=5", "-t", "1", "-c:v", "libx264",
                    str(clip)], check=True)
    rows = trace(clip)
    assert [k for k, v in rows] == ["Seen on", "Video", "Encoder", "Encoded", "Written by"], rows
    assert dict(rows)["Encoded"].startswith("FFmpeg libx264 (Lavc"), rows
    assert dict(rows)["Seen on"].startswith("No platform"), rows  # a plain libx264 encode is no platform's
    posing = clip.with_name("posing.mp4")  # its title poses as a 0 fps stream
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-c", "copy", "-metadata", "title=Stream #0:0: Video: h264 0 fps",
                    str(posing)], check=True)
    assert dict(trace(posing))["Video"] == "h264 (High), 64x64"
    assert dict(rows)["Written by"].endswith("most likely Grabbit itself, saving the download"), rows  # same ffmpeg made it

# The window: a stand-in records what Python sends the page (ui.update), so this runs without a display
class FakeWindow:
    def __init__(self):
        self.pushed, self.hidden, self.destroyed, self.dialog, self.title = [], False, False, None, ""

    def set_title(self, title):
        self.title = title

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
assert VERSION == "" and app.ready() == {"folder": str(Path.home() / "Downloads"), "quality": "best",
                                         "format": "mp4"}  # no update check
api = {n for n in dir(app) if not n.startswith("_")}  # what pywebview hands the page: methods only, no state
assert api == {"ready", "download", "grab", "cancel", "pick_folder", "pick_cookies", "clear_cookies", "open_releases", "open_help",
               "clipboard", "set_quality", "set_format", "show_file", "trace"}, api
assert isinstance(app.clipboard(), str)

app.download("   ")  # empty URL: must not start a download
assert page(app)["status"] == "Paste a link first." and not app._busy.locked()
app.grab("")
assert page(app)["status"] == "Paste the link of the video's page first." and not app._busy.locked()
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

# Trace a video: a cancelled dialog shows nothing; a file ffmpeg can't read (or no ffmpeg) says so in the status
assert app.trace() is None
notes = Path(tempfile.mkdtemp()) / "notes.txt"
notes.write_text("not a video")
app._window.dialog = (str(notes),)
assert app.trace() is None and page(app)["status"] == "Couldn't trace notes.txt." and page(app)["error"]
real_trace, downloader.provenance.trace = downloader.provenance.trace, lambda path, ffmpeg: [["Seen on", "TikTok: vid_md5 tag"]]
assert app.trace() == {"file": "notes.txt", "rows": [["Seen on", "TikTok: vid_md5 tag"]]}
downloader.provenance.trace = real_trace

# Save to, Quality and Format are remembered between launches; a missing folder or a damaged file means the defaults
kept = tempfile.mkdtemp()
app._window.dialog = (kept,)
app.pick_folder()
app.set_quality("720")
app.set_quality("999")  # not on the list: ignored
app.set_format("mkv")
app.set_format("gif")  # not on the list: ignored
again = App()
assert (again._folder, again._quality, again._format) == (kept, "720", "mkv") and again.ready()["format"] == "mkv"
Path(kept).rmdir()
assert (App()._folder, App()._quality) == (str(Path.home() / "Downloads"), "720")  # the folder is gone
downloader.SETTINGS.write_text("{damaged")
assert (App()._folder, App()._quality) == (str(Path.home() / "Downloads"), "best")
downloader.SETTINGS.write_text(json.dumps({"quality": "audio"}))  # saved before Format: audio only was a quality
assert (App()._quality, App()._format) == ("best", "m4a")
app._folder = "C:/out"

# the update link
real_newer, downloader.newer_release = downloader.newer_release, lambda current: "v1.2.3"
app._check_update()
assert page(app)["update"] == "v1.2.3"
downloader.newer_release = real_newer

# an unexpected error in the worker shows up and unlocks the window
assert app._busy.acquire(blocking=False)
app._work(lambda arg: 1 / 0, None)
assert page(app)["status"] == "Something went wrong." and page(app)["busy"] is False
assert page(app)["error"].startswith("Unexpected error: ZeroDivisionError") and app._window.title == "Grabbit"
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
assert page(app)["saved"] is True and page(app)["status"] == f"Saved: V [v].mp4\nIn {Path('C:/out')}"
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
assert page(app)["fix"] == "cookies" and page(app)["error"] == "[youtube] a: Sign in to confirm your age."
def disk_full(self, urls):
    raise OSError(28, "No space left on device")
yt_dlp.YoutubeDL.download = disk_full
app._download("https://x")
assert page(app)["status"].count("Your disk is full") == 1 and page(app)["fix"] == "folder"  # two matching substrings, one hint
def unfit(self, urls):  # the site's streams don't fit the chosen container, and Grabbit doesn't re-encode video
    raise yt_dlp.utils.DownloadError("ERROR: Postprocessing: Conversion failed!")
yt_dlp.YoutubeDL.download = unfit
app._format = "webm"
app._download("https://x")
assert "Choose MP4 or MKV" in page(app)["status"]
app._format = "mp4"  # takes any streams: some other FFmpeg failure, nothing to suggest
app._download("https://x")
assert "Choose MP4 or MKV" not in page(app)["status"]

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
assert page(app)["status"] == "Couldn't grab the video from the browser." and page(app)["error"] == "RuntimeError"
downloader.grab = real_grab

# progress names the video and which half of it is coming, here and in the window's title
app._stop.clear()
app._last_push = 0
app._hook({"status": "downloading", "filename": "T [x].f2.m4a", "downloaded_bytes": 50, "total_bytes": 100,
           "info_dict": {"title": "T", "vcodec": "none", "acodec": "mp4a"}})
assert page(app)["status"].startswith("T\nAudio · 50.0%") and app._window.title == "50% · Grabbit"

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

# The window's button, in a real browser with Python stood in for: neither a second click nor Enter cancels the
# download they start, and after Done it shows the file only while the field still has that download's link
if browser := find_browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=browser)
        page = b.new_page()
        page.goto((downloader.UI / "index.html").as_uri())
        page.evaluate("""() => {  // records each call; like App.download, says busy a moment after the click
          window.calls = [];
          window.pywebview = {api: new Proxy({}, {get: (_, m) => (...a) => {
            calls.push(m);
            if (m === "download") setTimeout(() => ui.update({busy: true, downloading: true, pct: 0, status: "Starting…"}), 40);
            return Promise.resolve(null);
          }})};
        }""")
        presses = lambda: page.evaluate("calls.filter(c => c === 'download' || c === 'cancel')")
        working = lambda: page.evaluate("document.body.classList.contains('working')")
        done = "ui.update({pct: 100, status: 'Saved: V.mp4', saved: true}); ui.update({busy: false})"
        page.fill("#url", "https://site.example/v/1")
        page.click("#action")
        page.wait_for_timeout(150)
        page.click("#action", force=True)  # a slow double-click's second click, on the now busy button
        page.press("#url", "Enter")
        page.wait_for_timeout(100)
        assert presses() == ["download"] and working()  # no percentage yet: the line sweeps
        page.evaluate("ui.update({pct: 30, status: 'V\\nVideo · 30.0%'})")
        assert not working()
        page.fill("#url", "https://site.example/v/2")  # the next link, pasted while the first downloads
        page.evaluate(done)
        assert page.text_content("#action") == "Download"
        page.click("#action")  # downloads v/2
        page.wait_for_timeout(100)
        page.evaluate(done)
        assert presses() == ["download", "download"] and page.text_content("#action") == "Show in folder"
        page.click("#toggle")
        page.select_option("#quality", "720")  # to get the same video again
        assert page.text_content("#action") == "Download"
        page.select_option("#format", "flac")  # audio only: Quality doesn't apply, also after a download
        page.evaluate("ui.update({busy: true}); ui.update({busy: false})")
        assert page.is_disabled("#quality") and page.text_content("#where").endswith(" · FLAC (lossless)")
        page.select_option("#format", "webm")
        assert not page.is_disabled("#quality") and page.text_content("#where").endswith(" · 720p · WebM")
        b.close()
print("OK")
