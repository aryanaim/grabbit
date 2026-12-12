"""Rewrite the Version column of THIRD_PARTY_NOTICES.md from the environment that builds the app.
Run by build.bat: python update_notices.py path\\to\\ffmpeg.exe
and by build.sh, which writes the macOS copy elsewhere: python3 update_notices.py path/to/ffmpeg out.md"""
import platform
import pyexpat
import re
import sqlite3
import ssl
import subprocess
import sys
import zlib
from importlib.metadata import version
from pathlib import Path

ffmpeg_out = subprocess.run([sys.argv[1], "-version"], capture_output=True, text=True).stdout
ffmpeg = re.match(r"ffmpeg version (\d[\d.]*)", ffmpeg_out).group(1)  # "9.0.1-essentials_build-www.gyan.dev" -> 9.0.1
assert "--enable-gpl" in ffmpeg_out and "--enable-version3" in ffmpeg_out, "the notices say FFmpeg is GPL-3.0"
playwright = version("playwright")
versions = {
    "FFmpeg (essentials build by gyan.dev)": ffmpeg,
    "yt-dlp": version("yt-dlp"),
    "yt-dlp-ejs (YouTube challenge solver)": version("yt-dlp-ejs"),
    "certifi (Mozilla's CA certificates)": version("certifi"),
    "Playwright for Python (includes the Playwright driver)": playwright,
    "Node.js (inside the Playwright driver)": f"bundled with Playwright {playwright}",
    "pywebview": version("pywebview"),
    "bottle": version("bottle"),
    "proxy_tools": version("proxy_tools"),
    "typing_extensions": version("typing_extensions"),
    "greenlet": version("greenlet"),
    "packaging": version("packaging"),
    "Python": platform.python_version(),
    "OpenSSL": ssl.OPENSSL_VERSION.split()[1],
    "SQLite": sqlite3.sqlite_version,
    "zlib": zlib.ZLIB_RUNTIME_VERSION,
    "Expat": pyexpat.EXPAT_VERSION.removeprefix("expat_"),
    "PyInstaller bootloader": version("pyinstaller"),
}

path = Path(__file__).with_name("THIRD_PARTY_NOTICES.md")
text = path.read_text(encoding="utf-8")
if sys.platform == "darwin":  # the file describes the Windows build; the Mac app differs in these places
    for old, new in [("The release build, `Grabbit.exe`,", "The macOS release build, `Grabbit.app` (inside `Grabbit.dmg`),"),
                     ("`build.bat` rewrites", "`build.sh` rewrites"),
                     ("FFmpeg (essentials build by gyan.dev)", "FFmpeg (macOS build by Martin Riedl)"),
                     ("https://www.gyan.dev/ffmpeg/builds/", "https://ffmpeg.martin-riedl.de"),
                     ("`ffmpeg.exe` ships inside the exe as a separate program. It is unpacked at run time and called",
                      "`ffmpeg` ships inside the app as a separate program, called")]:
        assert old in text, old
        text = text.replace(old, new)
    versions["FFmpeg (macOS build by Martin Riedl)"] = versions.pop("FFmpeg (essentials build by gyan.dev)")
    # pywebview runs on WebView2 through .NET on Windows, on WebKit through PyObjC on macOS
    text = re.sub(r"^\| [^|]*\(Windows\) \|.*\n", "", text, flags=re.M)
    text = text.replace("| PyInstaller bootloader |",
                        f"| PyObjC (macOS) | {version('pyobjc-core')} | MIT | https://github.com/ronaldoussoren/pyobjc |\n| PyInstaller bootloader |")
else:
    versions |= {"Microsoft WebView2 SDK (Windows)": f"bundled with pywebview {version('pywebview')}",
                 "pythonnet (Windows)": version("pythonnet"), "clr_loader (Windows)": version("clr_loader"),
                 "cffi (Windows)": version("cffi"), "pycparser (Windows)": version("pycparser")}
for name, ver in versions.items():
    text, n = re.subn(rf"^(\| {re.escape(name)} \| )[^|]*( \|)", rf"\g<1>{ver}\g<2>", text, flags=re.M)
    assert n == 1, f"no row for {name} in {path.name}"
# the GPL source link has to match the bundled FFmpeg exactly
text = re.sub(r"ffmpeg-[\d.]+\.tar\.xz", f"ffmpeg-{ffmpeg}.tar.xz", text)
out = Path(sys.argv[2]) if len(sys.argv) > 2 else path
out.write_text(text, encoding="utf-8", newline="\n")  # LF like the repo, so CI's diff is only the versions
print(f"{out.name}: FFmpeg {ffmpeg}, yt-dlp {versions['yt-dlp']}")
