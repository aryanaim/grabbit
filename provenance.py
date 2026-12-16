"""Where has this video been? Reads the traces that platforms, apps and phones leave inside a video file.

Two layers: the container's tags, from ffmpeg's report (only ffmpeg is bundled, not ffprobe), and the encoder strings
inside the video data. Re-muxing, as Grabbit does when it merges video and audio, rewrites the container's own tags but
keeps each stream's handler name and encoder tag, and the encoder strings, so a downloaded copy still shows where it came from."""
import re
import subprocess

# (platform, where it shows, text). where: "tag" a container tag's name, "handler" the start of a stream's handler
# name, "encoder" part of an encoder string in the video data. Each was checked against real files from that platform
# (December 2026): add one only after seeing it in a file.
PLATFORMS = [
    ("YouTube", "handler", "ISO Media file produced by Google Inc."),
    ("TikTok", "tag", "vid_md5"),
    ("TikTok", "tag", "aigc_info"),
    ("TikTok", "encoder", "ByteVC1-"),  # ByteDance's HEVC encoder
    ("TikTok", "encoder", "v265-v"),  # the same encoder's older name (same SEI UUID), in 2021 uploads
    ("X (Twitter)", "handler", "Twitter-vork muxer"),
    ("X (Twitter)", "handler", "Vireo "),  # Twitter's older media library, github.com/twitter/vireo
]
# encoder strings in H.264/HEVC "user data" SEI messages, shown as matched
ENCODERS = re.compile(rb"x264 - core \d+(?: r\d+)?|x265 \(build \d+\)|ByteVC1-[\w.]+|v265-v[\w.]+|Elemental Video Engine")
SCAN = 16 << 20  # shortcut: the strings sit in the first keyframe, which a moov box over 16 MB (hours of video) pushes past
DEFAULT_HANDLERS = {"", "VideoHandler", "SoundHandler"}  # FFmpeg's, when a file brings none of its own
HARDWARE = {"qsv": "Intel Quick Sync", "nvenc": "NVIDIA NVENC", "amf": "AMD AMF", "videotoolbox": "Apple VideoToolbox"}


def parse_dump(text):
    """ffmpeg -i's report -> ({container tag: value}, [{"codec": "Video: h264 (High) ...", "tags": {...}}, ...])."""
    container, streams = {}, []
    owner, target, depth, key = container, None, None, None
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip())
        if depth is not None and indent <= depth:  # out of the Metadata block
            target = depth = None
        if m := re.match(r"\s*Stream #\d+:\d+\S*: (.*)", line):
            streams.append({"codec": m[1], "tags": {}})
            owner = streams[-1]["tags"]
        elif re.match(r"\s*Chapter #", line):
            owner = {}  # chapter titles aren't evidence
        elif line.strip() == "Metadata:":
            target, depth = owner, indent
        elif target is not None and (m := re.match(r"\s*(.*?)\s*: (.*)", line)):
            if m[1]:
                key = m[1]
                target[key] = m[2]
            else:  # a value's next line
                target[key] += "\n" + m[2]
    return container, streams


def report(container, streams, data, own=None):
    """[label, value] rows for the page, platforms first. data: the start of the file. own: the tracing ffmpeg's Lavf version."""
    handlers = list(dict.fromkeys(s["tags"].get("handler_name", "") for s in streams))
    encoders = list(dict.fromkeys(m.decode() for m in ENCODERS.findall(data)))
    evidence, used = {}, set()
    for platform, where, text in PLATFORMS:
        if where == "tag":
            hits = [f"{text} tag"] if text in container else []
        elif where == "handler":
            hits = [h for h in handlers if h.startswith(text)]
            used.update(hits)
            hits = [f"handler {h}" for h in hits]
        else:
            hits = [f"{e} encoder" for e in encoders if text in e]
        if hits:
            evidence.setdefault(platform, []).extend(hits)
    rows = [["Seen on", f"{p}: {', '.join(ev)}"] for p, ev in evidence.items()] or [
        ["Seen on", "No platform Grabbit knows left a trace. The file may have been re-encoded, or come from somewhere new."]]

    tag = container.get
    if make := tag("com.apple.quicktime.make"):
        sw = tag("com.apple.quicktime.software")
        rows.append(["Device", f"{make} {tag('com.apple.quicktime.model', '')}".strip() + (f", software {sw}" if sw else "")])
    elif android := tag("com.android.version"):
        rows.append(["Device", f"Android {android}"])
    if recorded := tag("com.apple.quicktime.creationdate"):
        rows.append(["Recorded", recorded])
    if where := tag("com.apple.quicktime.location.ISO6709") or tag("location"):
        rows.append(["Location", f"{where} (the GPS position it was recorded at)"])
    if video := next((s for s in streams if s["codec"].startswith("Video:")), None):
        codec = re.match(r"Video: (\w+)(?: \(([^)]*)\))?", video["codec"])
        size = re.search(r"\b\d{2,5}x\d{2,5}\b", video["codec"])
        rows.append(["Video", ", ".join(filter(None, [f"{codec[1]} ({codec[2]})" if codec[2] else codec[1], size and size[0]]))])
    for e in encoders:
        rows.append(["Encoder", e + (" (AWS, used by Pinterest and many other sites)" if e.startswith("Elemental") else "")])
    # the video stream's own tag, kept through remuxing: which FFmpeg encoder made it ("Lavc62.28.102 h264_qsv")
    if made := video and video["tags"].get("encoder"):
        lavc = re.fullmatch(r"(Lavc[\d.]+) (\w+)", made)
        hw = lavc and HARDWARE.get(lavc[2].rpartition("_")[2])
        rows.append(["Encoded", (f"FFmpeg {lavc[2]} ({lavc[1]})" if lavc else made) + (f", the {hw} hardware encoder" if hw else "")])
    if muxer := tag("encoder"):
        mine = ", the version Grabbit uses: most likely Grabbit itself, saving the download" if muxer == own else ""
        rows.append(["Written by", f"FFmpeg ({muxer}){mine}" if muxer.startswith("Lavf") else muxer])
    rows += [["Handler", h] for h in handlers if h not in DEFAULT_HANDLERS | used]
    if created := tag("creation_time"):
        rows.append(["File date", created[:19].replace("T", " ") + " UTC"])
    if label := tag("aigc_info"):
        rows.append(["AI label", f"{label} (TikTok's AI-generated content label)"])
    if tag("comment", "").startswith("vid:"):
        rows.append(["TikTok ID", tag("comment")[4:]])
    return rows


def trace(path, ffmpeg="ffmpeg"):
    """The report for the video at path. Raises OSError (no ffmpeg, unreadable file), ValueError (no video in it)
    or subprocess.TimeoutExpired."""
    # with the banner: it gives this ffmpeg's own version, to tell a file Grabbit itself saved
    run = subprocess.run([ffmpeg, "-i", f"file:{path}"], capture_output=True, timeout=60,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no console flash from the windowed exe
    text = run.stderr.decode("utf-8", "replace")
    container, streams = parse_dump(text)
    own = re.search(r"libavformat\s+(\d+)\.\s*(\d+)\.\s*(\d+)", text)
    if not any(s["codec"].startswith("Video:") for s in streams):
        raise ValueError("ffmpeg found no video in it")
    with open(path, "rb") as f:
        return report(container, streams, f.read(SCAN), own and "Lavf{}.{}.{}".format(*own.groups()))
