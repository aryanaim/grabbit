"""Grabbit: lightweight GUI video downloader, yt-dlp + ffmpeg. Takes site URLs or raw HLS (.m3u8) / DASH (.mpd) links."""
import contextlib
import gc
import glob
import hashlib
import json
import os
import queue
import re
import sys
import tempfile
import threading
import tkinter
import tkinter.font
import webbrowser
from pathlib import Path
from tkinter import filedialog
from urllib.parse import urlsplit

import customtkinter as ctk
import yt_dlp
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

if sys.platform == "win32":
    import winreg
try:
    from grabbit_version import VERSION  # written by build.bat / build.sh for release builds
except ImportError:
    VERSION = ""  # source checkout or local build: no version, no update check

# silosilosilo.com's design: white, neutral grays, square corners, thin uppercase titles, tiny letter-spaced captions,
# and a gray action bar along the bottom. (light, dark) pairs: dark mode is the same design, inverted.
BG, FIELD, LINE = ("#FFFFFF", "#0A0A0A"), ("#F5F5F5", "#141414"), ("#E0E0E0", "#2A2A2A")
TEXT, GRAY, CAPTION, FAINT = ("#000000", "#FFFFFF"), ("#666666", "#A3A3A3"), ("#707070", "#8C8C8C"), ("#A3A3A3", "#525252")
BAR, BAR_HOVER, ON_BAR, ON_BAR_FAINT = ("#616161", "#1F1F1F"), ("#5B5B5B", "#2A2A2A"), "#FFFFFF", ("#BDBDBD", "#6B6B6B")
HOVER = ("#F0F0F0", "#1A1A1A")
FONT_STACK = ("Kantumruy Pro", "Arial")  # the site's: Kantumruy Pro (bundled in fonts/, OFL), then Arial
FONTS = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "fonts"

COOKIE_FILE = "cookies.txt…"
HINTS = {  # any of these substrings in an error -> what the user should do
    ("--cookies",): "This video needs you to be logged in. Export a cookies.txt from your browser and pick it under "
                    "Show options > Cookies. Step by step: https://github.com/aryanaim/grabbit#videos-that-need-a-login",
    ("Unsupported URL",): "No video found on this page (site not supported, or behind a bot check). "
                          "Click 'Grab from browser' with the page URL, then play the video in the window that opens.",
    ("HTTP Error 403",): "The site refused the download. Try 'Grab from browser', or set the Referer under Show options.",
    ("HTTP Error 404",): "The video wasn't found. The link may have expired: copy it again from the page.",
    ("DRM",): "This video is DRM-protected, so it can't be downloaded.",
    ("Errno 28", "No space left"): "Your disk is full. Free up space or pick another folder under Show options > Save to.",
    ("Errno 13", "Permission denied"): "Grabbit can't write to that folder. Pick another one under Show options > Save to.",
    ("getaddrinfo", "Name or service not known", "nodename nor servname", "timed out"):
        "Couldn't reach the site. Check your internet connection and try again.",
}
RELEASES = "https://github.com/aryanaim/grabbit/releases/latest"
GRAB_COOKIES = Path(tempfile.gettempdir()) / "grabbit_cookies.txt"  # the grabbed site's login cookies: deleted after use


def build_opts(folder, cookies="none", referer="", hook=None, user_agent=""):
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
    if getattr(sys, "frozen", False):  # PyInstaller exe: recipients have no ffmpeg on PATH
        opts["ffmpeg_location"] = str(Path(sys._MEIPASS) / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"))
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


def caps(text):
    """The site's tiny uppercase captions are letter-spaced ~0.12em. Tk has no letter-spacing: hair spaces do it."""
    return "\u200a".join(text.upper())


def load_bundled_fonts():  # registered for this process only: nothing gets installed
    for font in FONTS.glob("*.ttf"):
        if sys.platform == "win32":
            ctk.FontManager.windows_load_font(str(font), private=True, enumerable=True)  # enumerable: Tk lists it
        elif sys.platform == "darwin":
            register_mac_font(font)


def register_mac_font(path):
    """CustomTkinter can't load fonts on macOS, so register the file with CoreText."""
    import ctypes
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ct = ctypes.CDLL("/System/Library/Frameworks/CoreText.framework/CoreText")
    cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    raw = os.fsencode(path)
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
    ct.CTFontManagerRegisterFontsForURL(url, 1, None)  # 1: kCTFontManagerScopeProcess
    cf.CFRelease(url)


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


class EntryText:
    """get/set for a CTkEntry. CTkEntry hides its placeholder when bound to a StringVar, so wrap the entry instead."""

    def __init__(self, entry):
        self.entry = entry

    def get(self):
        return self.entry.get()  # "" while the placeholder shows

    def set(self, text):
        self.entry.delete(0, "end")
        if text:  # inserting "" would hide the placeholder
            self.entry.insert(0, text)
        elif self.entry.focus_get() is not self.entry._entry:  # CTkEntry starts out thinking it has focus, so it
            self.entry._activate_placeholder()                  # never shows the placeholder again on its own


class App(ctk.CTk):
    def __init__(self):
        load_bundled_fonts()
        ctk.set_appearance_mode("system")  # light/dark follows Windows
        super().__init__(fg_color=BG)
        installed = set(tkinter.font.families(self))
        self.family = next((f for f in FONT_STACK if f in installed), None)  # first installed, like a CSS font stack
        # the site's titles are light (300); Windows lists that weight as its own family, macOS can't select it in Tk
        self.light = "Kantumruy Pro Light" if "Kantumruy Pro Light" in installed else self.family
        self.title(f"Grabbit {VERSION}".strip())
        self.resizable(True, False)
        self.folder = ctk.StringVar(value=str(Path.home() / "Downloads"))
        self.cookies = ctk.StringVar(value="none")
        self.status = ctk.StringVar(value="Ready")
        self.user_agent = ""  # set by Grab from browser
        self.q = queue.Queue()
        self.stop = threading.Event()  # Cancel: the progress hook raises when set
        self.partials = set()  # files the current download is writing

        def font(size=13, family=None):
            return ctk.CTkFont(family or self.family, size)

        def link(master, text, command):  # the site's secondary actions: tiny letter-spaced uppercase text
            return ctk.CTkButton(master, text=caps(text), width=0, height=26, corner_radius=0, border_spacing=4,
                                 fg_color="transparent", hover_color=HOVER, text_color=CAPTION, text_color_disabled=FAINT,
                                 font=font(11), command=command)

        field = {"corner_radius": 0, "fg_color": BG, "border_color": LINE, "border_width": 1, "text_color": TEXT,
                 "placeholder_text_color": FAINT}

        # bottom first, so the body can't push it out: the site's gray bar with the figure, a caption and the action
        bottom = ctk.CTkFrame(self, fg_color=BAR, corner_radius=0)
        bottom.pack(side="bottom", fill="x")
        self.bar = ctk.CTkProgressBar(bottom, height=3, corner_radius=0, fg_color=BAR, progress_color=TEXT)  # radius>0 leaves a dot at 0%
        self.bar.set(0)
        self.bar.pack(fill="x")
        inner = ctk.CTkFrame(bottom, fg_color="transparent")
        inner.pack(fill="x", padx=32, pady=(12, 16))
        inner.columnconfigure(1, weight=1)
        self.pct = ctk.CTkLabel(inner, text="0%", font=font(36), text_color=ON_BAR)
        self.pct.grid(row=0, column=0, sticky="w")
        self.where = ctk.CTkLabel(inner, text="", font=font(11), text_color=ON_BAR)
        self.where.grid(row=0, column=1)
        action = ctk.CTkFrame(inner, fg_color="transparent")
        action.grid(row=0, column=2, sticky="e")
        big = {"width": 0, "height": 52, "corner_radius": 0, "fg_color": BAR, "hover_color": BAR_HOVER,
               "text_color": ON_BAR, "text_color_disabled": ON_BAR_FAINT, "font": font(30, self.light)}
        self.btn = ctk.CTkButton(action, text="DOWNLOAD", command=self.start, **big)
        self.btn.pack(side="right")
        self.cancel_btn = ctk.CTkButton(action, text="CANCEL", command=self.cancel, **big)  # replaces it while downloading

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=48, pady=(40, 36))
        body.columnconfigure(0, weight=1)
        ctk.CTkLabel(body, text="GRABBIT", font=font(24, self.light), text_color=GRAY).grid(row=0)
        self.update_btn = link(body, "", lambda: webbrowser.open(RELEASES))
        self.update_btn.configure(text_color=TEXT)
        self.update_btn.grid(row=0, sticky="e")
        self.update_btn.grid_remove()  # shown by show_update
        ctk.CTkLabel(body, text=caps("Paste a link, or grab it from the page in your browser"), font=font(11),
                     text_color=CAPTION).grid(row=1, pady=(2, 28))

        url_entry = ctk.CTkEntry(body, width=560, height=44, font=font(14), placeholder_text="Paste a video link", **field)
        url_entry.grid(row=2, sticky="ew")
        self.url = EntryText(url_entry)
        self.paste_menu(url_entry)

        links = ctk.CTkFrame(body, fg_color="transparent")
        links.grid(row=3, pady=(14, 0))
        self.grab_btn = link(links, "Grab from browser", self.start_grab)
        self.grab_btn.pack(side="left")
        self.opts_btn = link(links, "Show options", self.toggle_options)
        self.opts_btn.pack(side="left", padx=(28, 0))

        status_row = ctk.CTkFrame(body, fg_color="transparent")
        status_row.grid(row=4, sticky="ew", pady=(28, 0))
        status_row.columnconfigure(0, weight=1)
        self.status_label = ctk.CTkLabel(status_row, textvariable=self.status, font=font(13), text_color=GRAY, anchor="w",
                                         justify="left", wraplength=480)
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.copy_btn = link(status_row, "Copy", self.copy_status)
        self.copy_btn.grid(row=0, column=1, sticky="ne", padx=(12, 0))
        self.status.trace_add("write", self.show_copy)
        self.show_copy()

        # options: rows with tiny captions, separated by hairlines like the site's lists
        self.opts = ctk.CTkFrame(body, fg_color="transparent", corner_radius=0)
        self.opts.columnconfigure(1, weight=1)
        for r, label in enumerate(["Save to", "Cookies", "Referer"]):
            ctk.CTkFrame(self.opts, height=3, fg_color=LINE, corner_radius=0).grid(row=2 * r, column=0, columnspan=3, sticky="ew")
            ctk.CTkLabel(self.opts, text=caps(label), font=font(11), text_color=CAPTION, width=96, anchor="w"
                         ).grid(row=2 * r + 1, column=0, sticky="w", pady=10)
        ctk.CTkFrame(self.opts, height=3, fg_color=LINE, corner_radius=0).grid(row=6, column=0, columnspan=3, sticky="ew")
        ctk.CTkLabel(self.opts, textvariable=self.folder, font=font(13), text_color=TEXT, anchor="w").grid(row=1, column=1, sticky="ew")
        link(self.opts, "Change", self.pick_folder).grid(row=1, column=2, sticky="e")
        ctk.CTkOptionMenu(self.opts, values=["none", COOKIE_FILE], variable=self.cookies, command=self.pick_cookie_file,
                          height=32, corner_radius=0, dynamic_resizing=False, font=font(13), dropdown_font=font(13),
                          fg_color=FIELD, button_color=FIELD, button_hover_color=HOVER, text_color=TEXT,
                          dropdown_fg_color=BG, dropdown_hover_color=HOVER, dropdown_text_color=TEXT,
                          ).grid(row=3, column=1, columnspan=2, sticky="ew")
        ref_entry = ctk.CTkEntry(self.opts, height=32, font=font(13), placeholder_text="Page the video plays on (optional)", **field)
        ref_entry.grid(row=5, column=1, columnspan=2, sticky="ew")
        self.referer = EntryText(ref_entry)
        self.paste_menu(ref_entry)
        for entry in (url_entry, ref_entry):  # selected text: gray, not the system's blue (CTkEntry doesn't expose these)
            entry._entry.configure(selectbackground="#707070", selectforeground="#FFFFFF")
        self.folder.trace_add("write", self.show_folder)
        self.show_folder()

        self.bind("<Return>", lambda e: self.start())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.wm_geometry("")  # shrink-wrap to content (CTk starts at a fixed 600x500)
        self.poll()
        if VERSION:
            threading.Thread(target=self.check_update, daemon=True).start()

    def check_update(self):  # worker thread
        if tag := newer_release(VERSION):
            self.q.put(lambda: self.show_update(tag))

    def show_update(self, tag):
        self.update_btn.configure(text=caps(f"Update available: {tag}"))
        self.update_btn.grid()

    def paste_menu(self, entry):
        # CTkEntry has no right-click menu, and Ctrl+V doesn't work in Tk on some non-Latin keyboard layouts
        menu = tkinter.Menu(entry, tearoff=0)
        menu.add_command(label="Paste", command=lambda: self.paste_into(entry))
        for button in ("<Button-2>", "<Button-3>", "<Control-Button-1>") if sys.platform == "darwin" else ("<Button-3>",):
            entry.bind(button, lambda e: menu.tk_popup(e.x_root, e.y_root))

    def paste_into(self, entry):
        with contextlib.suppress(tkinter.TclError):  # empty or non-text clipboard
            EntryText(entry).set(self.clipboard_get().strip())

    def report_callback_exception(self, exc, val, tb):
        # a windowed build has no console, so an error in a Tk callback would otherwise vanish
        self.status.set(f"Failed: unexpected error: {val!r}")

    def show_copy(self, *_):  # errors: Copy, and full-strength text instead of red
        error = self.status.get().startswith(("Failed", "Grab failed"))
        self.status_label.configure(text_color=TEXT if error else GRAY)
        if error:
            self.copy_btn.grid()
        else:
            self.copy_btn.grid_remove()

    def copy_status(self):
        self.clipboard_clear()
        self.clipboard_append(self.status.get())

    def toggle_options(self):
        shown = bool(self.opts.grid_info())
        if shown:
            self.opts.grid_remove()
        else:
            self.opts.grid(row=5, sticky="ew", pady=(24, 0))
        self.opts_btn.configure(text=caps("Show options" if shown else "Hide options"))
        self.wm_geometry("")

    def show_folder(self, *_):  # the bar's middle caption: where downloads go
        self.where.configure(text=caps(f"Saving to {Path(self.folder.get()).name or self.folder.get()}"))

    def pick_folder(self):
        if d := filedialog.askdirectory(initialdir=self.folder.get()):
            self.folder.set(d)

    def pick_cookie_file(self, _):
        if self.cookies.get() == COOKIE_FILE:
            self.cookies.set(filedialog.askopenfilename(filetypes=[("cookies.txt", "*.txt"), ("All files", "*")]) or "none")

    def busy(self, on):
        for b in (self.btn, self.grab_btn):
            b.configure(state="disabled" if on else "normal")
        if not on:
            self.cancel_btn.pack_forget()
            self.btn.pack(side="right")

    def cancel(self):
        self.stop.set()
        self.cancel_btn.configure(state="disabled", text="CANCELLING")  # not the status line: queued progress overwrites it

    def close(self, waited=0):
        # mid-download: cancel so the download deletes its partial files, then exit. Gives up after 30 s,
        # e.g. during the ffmpeg merge, which Cancel can't interrupt
        if self.cancel_btn.winfo_manager() and waited < 300:
            self.cancel()
            self.withdraw()
            self.after(100, self.close, waited + 1)
        else:
            self.destroy()

    def check_cancel(self):  # worker thread
        if self.stop.is_set():
            raise yt_dlp.utils.DownloadCancelled()  # yt-dlp lets this through to run()

    def start(self, info=None):
        url = with_scheme(self.url.get().strip()) if self.url.get().strip() else ""
        if not url:
            self.status.set("Paste a URL first.")
            return
        if self.btn.cget("state") == "disabled":
            return
        opts = build_opts(self.folder.get(), self.cookies.get(), self.referer.get(), self.hook, self.user_agent)
        self.busy(True)  # after build_opts: if that raises, the buttons stay usable
        self.stop.clear()
        self.partials = set()
        self.btn.pack_forget()
        self.cancel_btn.configure(state="normal", text="CANCEL")
        self.cancel_btn.pack(side="right")
        self.bar.set(0)
        self.pct.configure(text="0%")
        self.status.set("Starting…")
        threading.Thread(target=self.run, args=(opts, info or url), daemon=True).start()

    def start_grab(self):
        url = with_scheme(self.url.get().strip()) if self.url.get().strip() else ""
        if not url:
            self.status.set("Paste the video page URL first.")
            return
        if not find_browser():
            self.status.set("Grab from browser needs Brave or Google Chrome installed.")
            return
        self.busy(True)
        self.status.set("A browser window is opening. Play the video there; it closes by itself once the stream is found.")
        threading.Thread(target=self.run_grab, args=(url,), daemon=True).start()

    def run_grab(self, url):
        try:
            info, referer, ua, cookies = grab(url)
            GRAB_COOKIES.write_text(cookies_txt(cookies), encoding="utf-8")
        except Exception as e:
            msg = (str(e).strip() or type(e).__name__).splitlines()[0]
            self.q.put((0, "Grab cancelled: the browser window was closed." if "has been closed" in msg else f"Grab failed: {msg}"))
            self.q.put(None)
            return
        self.q.put(lambda: self.grabbed(info, referer, ua, str(GRAB_COOKIES)))

    def grabbed(self, info, referer, ua, cookie_path):  # main thread
        self.url.set(info["url"])
        self.referer.set(referer)
        self.cookies.set(cookie_path)
        self.user_agent = ua
        self.busy(False)
        self.start(info)

    def hook(self, d):  # runs on the worker thread: only touch the queue
        if d["status"] == "downloading":
            self.partials.add(d["filename"])
            self.check_cancel()
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            pct = 100 * d.get("downloaded_bytes", 0) / total if total else 0
            eta = f"  ETA {int(d['eta'])}s" if d.get("eta") else ""
            self.q.put((pct, f"{Path(d.get('filename', '')).name}\n{pct:.1f}%  {(d.get('speed') or 0) / 1e6:.2f} MB/s{eta}"))
        elif d["status"] == "finished":
            self.q.put((100, "Merging with ffmpeg…"))

    def run(self, opts, target):  # target: a URL, or a yt-dlp info dict from Grab from browser
        try:
            self.download(opts, target)
        finally:
            self.q.put(None)  # whatever happened, unlock the buttons

    def download(self, opts, target):
        folder = Path(opts["outtmpl"]).parent  # read first: YoutubeDL rewrites opts["outtmpl"] into a dict
        # a finished video's file must never be deleted by a later Cancel (playlists, channels)
        opts["post_hooks"] = [lambda _: self.partials.clear()]
        cancelled = False
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                def urlopen(req, _urlopen=ydl.urlopen):  # after Cancel, yt-dlp still runs every queued HLS fragment:
                    self.check_cancel()                  # fail them here, before each sends a request
                    return _urlopen(req)
                ydl.urlopen = urlopen
                if isinstance(target, dict):
                    ydl.process_ie_result(target, download=True)
                else:
                    ydl.download([target])
            self.q.put((100, f"Done. Saved to {folder}"))
        except yt_dlp.utils.DownloadCancelled:
            cancelled = True
        except Exception as e:
            hint = "".join(f"\n{h}" for keys, h in HINTS.items() if any(k in str(e) for k in keys))
            self.q.put((0, f"Failed: {e}{hint}"))
        if cancelled:
            gc.collect()  # yt-dlp leaves the .part files open in the cancelled frames, and Windows won't delete open files
            # X.part, X.part-FragN, X.ytdl and finished-but-unmerged formats; the merged file has another name
            for name in self.partials:
                for f in glob.glob(glob.escape(name) + "*"):
                    with contextlib.suppress(OSError):  # a file left behind beats a window stuck on "Cancelling…"
                        os.remove(f)
            self.q.put((0, "Cancelled."))
        if opts.get("cookiefile") == str(GRAB_COOKIES):  # after the with block: YoutubeDL rewrites the file on close
            with contextlib.suppress(OSError):  # still locked: the unlink at exit gets it
                GRAB_COOKIES.unlink(missing_ok=True)
            self.q.put(self.forget_grab)

    def forget_grab(self):  # main thread: the grab's cookies, Referer and browser User-Agent were for that download only
        self.cookies.set("none")
        self.referer.set("")
        self.user_agent = ""

    def poll(self):
        self.after(100, self.poll)  # first: an error in a handed-back callable must not stop the polling
        while not self.q.empty():
            item = self.q.get()
            if item is None:
                self.busy(False)
            elif callable(item):  # work the worker thread handed back to the Tk thread
                item()
            else:
                pct, text = item
                self.bar.set(pct / 100)
                self.pct.configure(text=f"{pct:.0f}%")
                self.status.set(text)


if __name__ == "__main__":
    if smoke := os.environ.get("GRABBIT_SMOKE"):  # build check for the exe: "page_url|folder", grab + download, exit code
        page_url, folder = smoke.split("|")
        try:
            app = App()  # the window builds (Tcl/Tk and CustomTkinter files made it into the bundle)
            assert app.family != "Arial", "the bundled Kantumruy Pro wasn't loaded"
            app.destroy()
            assert VERSION == os.environ.get("GRABBIT_VERSION", VERSION), "release version missing from the build"
            info, referer, ua, _ = grab(page_url)
            with yt_dlp.YoutubeDL(build_opts(folder, referer=referer, user_agent=ua)) as ydl:
                # without ffmpeg yt-dlp only warns here, but real merged downloads (YouTube) would fail
                assert FFmpegPostProcessor(ydl).available, "bundled ffmpeg not found"
                ydl.process_ie_result(info, download=True)
                ydl.urlopen("https://pypi.org/simple/yt-dlp/").read()  # HTTPS works: the bundle can verify certificates
        except BaseException:  # a --windowed exe has no console: leave the traceback next to the output
            import traceback
            Path(folder, "smoke_error.txt").write_text(traceback.format_exc())
            sys.exit(1)
        sys.exit(0)
    App().mainloop()
    GRAB_COOKIES.unlink(missing_ok=True)  # app closed mid-download
