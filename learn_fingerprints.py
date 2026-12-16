"""Learns each platform's encoder settings from sample videos and writes fingerprints.py, which Trace a video uses when
a file's tags are gone. Not part of the app.

    python learn_fingerprints.py SAMPLES

SAMPLES/<platform>/ holds files that platform encoded (youtube, tiktok, x, facebook, instagram), each named
<video id>.<anything>; any other folder holds negatives, files none of them encoded. It checks itself first: each
video's files are matched against the samples of every other video. Needs ffmpeg on PATH."""
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import provenance

# Facebook and Instagram are one encoding pipeline (Meta's): their files can't be told apart
PLATFORMS = {"youtube": "YouTube", "tiktok": "TikTok", "x": "X (Twitter)", "facebook": "Facebook or Instagram",
             "instagram": "Facebook or Instagram"}
VIDEOS = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


def read(root):
    """[(platform or None for a negative, video id, path, settings)] for every video file under root."""
    files = sorted(f for f in Path(root).rglob("*") if f.suffix.lower() in VIDEOS)
    with ThreadPoolExecutor(8) as pool:  # each is an ffmpeg run
        found = list(pool.map(lambda f: provenance.encoding(provenance.run_ffmpeg(f)), files))
    return [(PLATFORMS.get(f.relative_to(root).parts[0].lower()), f.name.split(".")[0], f, s)
            for f, s in zip(files, found) if s]


def table(samples):
    """(fields, signatures) for provenance.match: per codec, the settings whose value differs somewhere among the
    samples (the rest tell nobody apart), and each sample's values of them."""
    anywhere = defaultdict(set)
    for *_, settings in samples:
        for k, v in settings.items():
            if k != "codec":
                anywhere[settings["codec"], k].add(v)
    fields = defaultdict(list)
    for (codec, k), values in sorted(anywhere.items()):
        if len(values) > 1:
            fields[codec].append(k)
    return dict(fields), [[platform, s["codec"], [s.get(k) for k in fields[s["codec"]]]] for platform, _, _, s in samples]


def check(samples):
    """Leave one video out: prints, per true source, what match() said for its files."""
    fields, signatures = table(samples)
    outcomes = defaultdict(Counter)
    for i, (platform, video, path, settings) in enumerate(samples):
        others = [sig for sig, (p, v, _, _) in zip(signatures, samples) if (p, v) != (platform, video)]
        got = provenance.match(settings, fields, others)
        outcomes[platform or "negative"]["right" if got and got[0] == platform else got[0] if got else "no match"] += 1
        if got and got[0] != platform:
            print(f"  wrong: {path} ({settings['codec']}) -> {got[0]}")
    for truth, counts in sorted(outcomes.items()):
        print(f"{truth}: {sum(counts.values())} files ->", ", ".join(f"{k} {n}" for k, n in counts.most_common()))


def main(root):
    samples = read(root)
    print(f"{len(samples)} files with video headers")
    check(samples)
    fields, signatures = table(samples)
    unique = list({repr(sig): sig for sig in signatures}.values())  # samples with the same settings say the same
    rows = "\n".join(f"    {sig!r}," for sig in sorted(unique, key=repr))
    Path(__file__).with_name("fingerprints.py").write_text(
        f'"""The encoder settings of sample videos, written by learn_fingerprints.py from {len(samples)} files on '
        f'{date.today()}: don\'t edit by hand. Platform None: files no platform made."""\n'
        f"FIELDS = {fields!r}\nSIGNATURES = [\n{rows}\n]\n", encoding="utf-8")
    print(f"wrote {len(unique)} signatures;", ", ".join(f"{c}: {len(f)} settings" for c, f in fields.items()))


if __name__ == "__main__":
    main(sys.argv[1])
