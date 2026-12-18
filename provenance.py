"""Where has this video been? Reads the traces that platforms, apps and phones leave inside a video file.

Three layers: the container's tags, from ffmpeg's report (only ffmpeg is bundled, not ffprobe), the encoder strings
inside the video data, and the encoder's settings in the video headers. Re-muxing, as Grabbit does when it merges video
and audio, rewrites the container's own tags but keeps each stream's handler name and encoder tag, and the encoder
strings, so a downloaded copy still shows where it came from. Stripping all of that leaves the settings, which
fingerprints.py (made by learn_fingerprints.py from sample videos) matches against each platform's own."""
import re
import subprocess

from fingerprints import FIELDS, SIGNATURES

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

# Encoder settings, from ffmpeg's trace_headers over the first seconds (no decoding): parameter-set fields, and per-frame
# fields that at least 5 frames agree on. Fields that follow the picture size, frame rate, level or rate control are
# left out: they tell the video apart, not the encoder.
WINDOW = "15"  # seconds read
PARAMETER_SETS = {"Video Parameter Set", "Sequence Parameter Set", "Picture Parameter Set", "Sequence Header"}
SKIP_UNITS = {"Extradata", "OBU header", "Tile Group", "User Data Unregistered", "Supplemental Enhancement Information",
              "Prefix Supplemental Enhancement Information", "Suffix Supplemental Enhancement Information"}
VARIES = re.compile(r"width|height|crop|conf_win|render_|level_idc|level_idx|time_scale|num_units_in|tick|tile|"
                    r"bit_rate|cpb|cbr_flag|removal_delay|output_delay|slice_qp_delta|init_qp|delta_q|base_q_idx|"
                    r"filter_level|strength|_id\b|_id\[")
TRACE = re.compile(r"\[trace_headers @ [^]]+\] (.*)")
FIELD = re.compile(r"\d+\s+(\S+)\s+[01]* = (-?\d+)$")  # some fields print no bits
VIDEO = re.compile(r"^\s*Stream #\d+:\d+\S*: Video: (\w+)(?!.*attached pic)(.*)", re.M)  # the one -map 0:V:0 picks
# the nearest sample may differ in at most 3 settings, and the nearest of any other source (platform or none) in 2 more.
# Chosen on learn_fingerprints.py's check, each sample video held out in turn: no platform's file was named as another
# platform, 3 of 106 files no platform made were named as one. shortcut: tuned on the same ~110 videos it reports on,
# so expect worse on new ones; hold out a separate test set before trusting the figures
TOLERANCE, LEAD = 3, 2
CODECS = {"h264": "H.264", "hevc": "HEVC", "av1": "AV1", "vp9": "VP9"}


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


def encoding(text):
    """The encoder settings in ffmpeg's report with trace_headers output: {"codec": "h264", "<unit>.<field>": value,
    ..., "keyframe_interval": seconds, "reordered_run": frames}, or {} when there are no video headers in it."""
    video = VIDEO.search(text)  # a real stream line: tag values and the file name are indented or prefixed, never this
    fps = video and re.search(r"(\d+(?:\.\d+)?) (?:fps|tbr)", video[2])
    seen, unit, packets = {}, None, []  # packets: (keyframe, pts or None) in decode order
    for line in text.splitlines():
        if not (m := TRACE.match(line)):
            continue
        if f := FIELD.match(m[1]):
            if unit not in SKIP_UNITS and not VARIES.search(f[1]):
                seen.setdefault(f"{unit}.{f[1]}", []).append(int(f[2]))
        elif m[1].startswith("Packet: "):  # "Packet: 900 bytes, key frame, pts 0, dts ...", or "no pts", or "corrupt, "
            pts = re.search(r", pts (-?\d+)", m[1])
            packets.append(("key frame" in m[1], pts and int(pts[1])))
        else:
            unit = m[1]
    if not video or not packets:
        return {}
    settings = {"codec": video[1]} | {k: v[0] for k, v in seen.items()
                                      if len(set(v)) == 1 and (k.partition(".")[0] in PARAMETER_SETS or len(v) >= 5)}
    keys = [i for i, (key, _) in enumerate(packets) if key]
    if fps and float(fps[1]) > 0 and len(keys) > 1:  # the typical gap, to the half second
        gaps = sorted(b - a for a, b in zip(keys, keys[1:]))
        settings["keyframe_interval"] = round(gaps[len(gaps) // 2] / float(fps[1]) * 2) / 2
    timed = [pts for _, pts in packets if pts is not None]  # raw .h264 and AVI have none: unknown, not 0
    run, top, longest = 0, float("-inf"), 0  # the longest run of frames shown before one already decoded (B-frames)
    for pts in timed:
        run = run + 1 if pts < top else 0
        top, longest = max(top, pts), max(longest, run)
    if timed:
        settings["reordered_run"] = longest
    return settings


def match(settings, fields=FIELDS, signatures=SIGNATURES):
    """The platform whose own videos have these encoder settings: (platform, codec, matched, of), or None unless one
    platform is clearly nearest. fields: the settings compared, per codec. signatures: [platform, codec, values] of
    sample videos, platform None for files no platform made, so a generic encode stays unmatched."""
    names = fields.get(settings.get("codec"))
    if not names:
        return None
    mine, nearest = [settings.get(k) for k in names], {}
    for platform, codec, values in signatures:
        if codec == settings["codec"]:
            differ = sum(a != b for a, b in zip(mine, values))
            nearest[platform] = min(nearest.get(platform, differ), differ)
    ranked = sorted(nearest.items(), key=lambda n: n[1])
    if ranked and ranked[0][0] and ranked[0][1] <= TOLERANCE and (len(ranked) == 1 or ranked[1][1] - ranked[0][1] >= LEAD):
        return ranked[0][0], settings["codec"], len(names) - ranked[0][1], len(names)
    return None


def degrees(iso6709):
    """'+48.8584+002.2945+035.000/' (ISO 6709, decimal degrees) -> '48.8584° N, 2.2945° E'; any other form as written."""
    if not (m := re.match(r"([+-]\d+\.\d+)([+-]\d+\.\d+)", iso6709)):
        return iso6709
    lat, lon = float(m[1]), float(m[2])
    return f"{abs(lat):.4f}° {'NS'[lat < 0]}, {abs(lon):.4f}° {'EW'[lon < 0]}"


def report(container, streams, data, own=None, settings=None):
    """[label, value] rows for the page, platforms first. data: the start of the file. own: the tracing ffmpeg's Lavf
    version. settings: what match() found for the encoder settings."""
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
    if settings:
        platform, codec, matched, of = settings
        evidence.setdefault(platform, []).append(f"its {CODECS.get(codec, codec)} encoder settings ({matched} of {of} match)")
    rows = [["Seen on", f"{p}: {', '.join(ev)}"] for p, ev in evidence.items()] or [
        ["Seen on", "No platform Grabbit knows left a trace. The file may have been re-encoded, or come from somewhere new."]]

    tag = container.get
    if make := tag("com.apple.quicktime.make"):
        sw = tag("com.apple.quicktime.software")
        rows.append(["Device", f"{make} {tag('com.apple.quicktime.model', '')}".strip() + (f", software {sw}" if sw else "")])
    elif android := tag("com.android.version"):
        rows.append(["Device", f"Android {android}"])
    if recorded := tag("com.apple.quicktime.creationdate"):  # 2026-03-01T11:00:00+0100 -> 2026-03-01 11:00:00 UTC+01:00
        rows.append(["Recorded", re.sub(r"T(\d\d:\d\d:\d\d)([+-]\d\d):?(\d\d)$", r" \1 UTC\2:\3", recorded)])
    if where := tag("com.apple.quicktime.location.ISO6709") or tag("location"):
        rows.append(["Location", f"{degrees(where)} (the GPS position it was recorded at)"])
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
    text = run_ffmpeg(path, ffmpeg)
    container, streams = parse_dump(text.split("\nOutput #0")[0])  # the output's own section isn't the file's
    own = re.search(r"libavformat\s+(\d+)\.\s*(\d+)\.\s*(\d+)", text)
    if not any(s["codec"].startswith("Video:") for s in streams):
        raise ValueError("ffmpeg found no video in it")
    with open(path, "rb") as f:
        return report(container, streams, f.read(SCAN), own and "Lavf{}.{}.{}".format(*own.groups()), match(encoding(text)))


def run_ffmpeg(path, ffmpeg="ffmpeg"):
    """ffmpeg's report on the file, with its banner (this ffmpeg's own version, to tell a file Grabbit itself saved) and
    the video headers of the first seconds, copied to nowhere."""
    # -nostdin: it never reads the keyboard; -frames:v: files whose timestamps don't advance end too
    return subprocess.run([ffmpeg, "-nostdin", "-nostats", "-i", f"file:{path}", "-map", "0:V:0", "-t", WINDOW,
                           "-frames:v", "2000", "-c", "copy", "-bsf:v", "trace_headers", "-f", "null", "-"],
                          capture_output=True, timeout=60,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console flash from the windowed exe
                          ).stderr.decode("utf-8", "replace")
