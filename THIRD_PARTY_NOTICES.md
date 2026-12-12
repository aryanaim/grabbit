# Third-party notices

The code in this repository is under the MIT License (see `LICENSE`).

The release build, `Grabbit.exe`, also bundles the software below. Each part stays under its own license. Attach this file to every release. `build.bat` rewrites the versions below from the environment it builds with.

| Component | Version | License | Source |
|---|---|---|---|
| FFmpeg (essentials build by gyan.dev) | 9.0.1 | GPL-3.0-or-later | https://ffmpeg.org/releases/ffmpeg-9.0.1.tar.xz, build details and included libraries: https://www.gyan.dev/ffmpeg/builds/ |
| yt-dlp | 2026.12.06 | Unlicense | https://github.com/yt-dlp/yt-dlp |
| certifi (Mozilla's CA certificates) | 2026.11.20 | MPL-2.0 | https://github.com/certifi/python-certifi |
| yt-dlp-ejs (YouTube challenge solver) | 0.9.0 | Unlicense AND MIT AND ISC | https://github.com/yt-dlp/ejs |
| Playwright for Python (includes the Playwright driver) | 1.66.0 | Apache-2.0 | https://github.com/microsoft/playwright-python |
| Node.js (inside the Playwright driver) | bundled with Playwright 1.66.0 | MIT, plus the licenses of its dependencies | https://github.com/nodejs/node/blob/main/LICENSE |
| CustomTkinter | 6.0.0 | MIT | https://github.com/TomSchimansky/CustomTkinter |
| darkdetect | 0.8.0 | BSD-3-Clause | https://github.com/albertosottile/darkdetect |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | https://github.com/python-greenlet/greenlet |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| Python | 3.12.16 | PSF-2.0 | https://www.python.org |
| Tcl/Tk | 8.6 | Tcl/Tk License (BSD-style) | https://www.tcl.tk |
| OpenSSL | 3.5.9 | Apache-2.0 | https://www.openssl.org |
| SQLite | 3.54.1 | Public domain | https://sqlite.org |
| zlib | 1.3.2 | zlib License | https://zlib.net |
| Expat | 2.10.0 | MIT | https://libexpat.github.io |
| libffi | bundled with Python | MIT | https://github.com/libffi/libffi |
| bzip2 | bundled with Python | bzip2 License (BSD-style) | https://sourceware.org/bzip2 |
| XZ Utils (liblzma) | bundled with Python | 0BSD | https://tukaani.org/xz |
| TeX Gyre Heros (typeface, in `fonts/`) | 2.004 | GUST Font License (LPPL 1.3c), see `fonts/GUST-FONT-LICENSE.txt` | https://www.gust.org.pl/projects/e-foundry/tex-gyre/heros |
| PyInstaller bootloader | 6.22.3 | GPL-2.0 with the bootloader exception (the built exe may use any license) | https://pyinstaller.org |

## FFmpeg

`ffmpeg.exe` ships inside the exe as a separate program. It is unpacked at run time and called as a separate process; this app does not link to it. FFmpeg and the libraries in this build are under the GNU General Public License v3 (https://www.gnu.org/licenses/gpl-3.0.txt). The source for this exact version is at the links in the table above.
