"""Ties the pieces together and runs background maintenance."""
import io
import logging
import os
import socket
import threading
import time

from .cast import CastManager
from .config import Store, find_ffmpeg, find_fonts, ffmpeg_version
from .ffmpeg import Builder
from . import fontlib, themes
from .weather import WeatherService
from .adsplit import AdSplitter
from . import branding, loudness, youtube
from .graphics import Fonts, font_set
from .hls import HLSManager
from .lock import ChannelLock
from .profiles import Profiles
from .tvremote import SkipAllowance
from .scheduler import ScheduleManager
from .streamer import Sessions

log = logging.getLogger("app")


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class App:
    def __init__(self, data_dir, port):
        self.store = Store(data_dir)
        branding.init(self.store)
        fontlib.USER_DIR[0] = self.store.data_dir / "fonts"
        try:
            (self.store.data_dir / "fonts").mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.port = port
        self.bind_host = "0.0.0.0"          # set by broadcast.py
        youtube.init(self.store.data_dir, lambda: self.store.settings)
        self.sched = ScheduleManager(self.store)
        from .mediaservers import MediaHub
        self.media = MediaHub(self.store, self.ffmpeg_path)      # Jellyfin, Emby and Plex
        self.sched.media = self.media
        self.sessions = Sessions(self)
        self.hls = HLSManager(self)
        self.cast = CastManager(self)
        self.lock = ChannelLock(self.store)
        self._enc_lock = threading.Lock()
        self.profiles = Profiles(self.store.data_dir)
        self.skips = SkipAllowance(self.store)
        from . import __version__
        from .backup import AutoBackup
        self.autobackup = AutoBackup(self, __version__)
        from .updater import Updater
        self.updater = Updater(self)
        self.weather = WeatherService(self)
        self.adsplit = AdSplitter(self)
        self.sched.splitter = self.adsplit
        self._fonts = (None, None)
        self._header_cache = {}
        self._ffmpeg = (None, None)
        self.stop_evt = threading.Event()
        self.started = time.time()
        self.restart_requested = False
        self.shutdown_hook = None

    def restart(self):
        """Full restart (Settings -> Restart server): remember which TVs were casting what, stop everything
        cleanly, and exit so the supervisor starts a fresh server."""
        import json
        try:
            casting = {uid: p["cid"] for uid, p in self.cast.playing.items()}
            (self.store.data_dir / "state").mkdir(parents=True, exist_ok=True)
            (self.store.data_dir / "state" / "restart.json").write_text(
                json.dumps({"t": time.time(), "casting": casting}), encoding="utf-8")
        except Exception as e:
            log.warning("couldn't save casting state: %s", e)
        self.restart_requested = True
        if self.shutdown_hook:
            threading.Timer(0.4, self.shutdown_hook).start()

    def ffmpeg_path(self):
        key = self.store.settings.get("ffmpeg_path", "")
        if self._ffmpeg[0] != key:
            mem = self.store.data_dir / "state" / "ffmpeg-path.txt"
            try:
                remembered = mem.read_text(encoding="utf-8").strip() if mem.exists() else ""
            except OSError:
                remembered = ""
            found = find_ffmpeg(key, remembered)
            self._ffmpeg = (key, found)
            if os.path.isabs(found) and os.path.isfile(found) and found != remembered:
                try:
                    mem.parent.mkdir(parents=True, exist_ok=True)
                    mem.write_text(found, encoding="utf-8")
                except OSError:
                    pass
        return self._ffmpeg[1]

    def ffmpeg_supports(self, option):
        """Whether this ffmpeg build knows a command-line option (checked once per ffmpeg path)."""
        path = self.ffmpeg_path()
        cache = getattr(self, "_ff_opts", None)
        if not cache or cache[0] != path:
            import subprocess
            from .config import NO_WINDOW
            try:
                out = subprocess.run([path, "-hide_banner", "-h", "long"], capture_output=True, text=True,
                                     timeout=20, creationflags=NO_WINDOW).stdout
            except Exception:
                out = ""
            self._ff_opts = cache = (path, out)
        return f"-{option}" in cache[1]

    def ffmpeg_http_option(self, option):
        """Whether this ffmpeg's http protocol has an option (they're only listed by "-h protocol=http")."""
        path = self.ffmpeg_path()
        cache = getattr(self, "_ff_http", None)
        if not cache or cache[0] != path:
            import subprocess
            from .config import NO_WINDOW
            try:
                out = subprocess.run([path, "-hide_banner", "-h", "protocol=http"], capture_output=True, text=True,
                                     timeout=20, creationflags=NO_WINDOW).stdout
            except Exception:
                out = ""
            self._ff_http = cache = (path, out)
        return f"-{option} " in cache[1]

    def ffmpeg_input_queue(self):
        """Whether -thread_queue_size can be given to an input. ffmpeg 6-8 describe it as the demuxer's queue; newer
        builds (ffmpeg 9) only have the muxer's, and refuse it on an input ("cannot be applied to input url")."""
        self.ffmpeg_supports("thread_queue_size")            # fills the cached help text
        text = (getattr(self, "_ff_opts", None) or ("", ""))[1]
        lines = [l for l in text.splitlines() if "-thread_queue_size" in l]
        return any("demux" in l for l in lines) or not text      # can't tell (no help text): keep the old behaviour

    def ffmpeg_has_filter(self, name):
        """Whether this ffmpeg build has a filter (e.g. 'subtitles' needs libass)."""
        path = self.ffmpeg_path()
        cache = getattr(self, "_ff_filters", None)
        if not cache or cache[0] != path:
            import subprocess
            from .config import NO_WINDOW
            try:
                out = subprocess.run([path, "-hide_banner", "-filters"], capture_output=True, text=True,
                                     timeout=20, creationflags=NO_WINDOW).stdout
            except Exception:
                out = ""
            self._ff_filters = cache = (path, {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 2})
        return name in cache[1]

    def ffmpeg_info(self):
        p = self.ffmpeg_path()
        return {"path": p, "version": ffmpeg_version(p)}

    def font_paths(self):
        return find_fonts(self.store.settings)

    def fonts(self):
        paths = self.font_paths()
        key = tuple(sorted(paths.items()))
        if self._fonts[0] != key:
            self._fonts = (key, Fonts(paths))
        return self._fonts[1]

    def font_set(self, font_id):
        """Pillow fonts for a font id from the library ("system" = the OS fonts)."""
        return font_set(font_id, self.fonts())

    def theme(self, ch=None):
        """The theme a channel uses: its own choice, else the station theme."""
        return themes.get((ch or {}).get("theme") or self.store.settings.get("theme"))

    def brand_changed(self):
        """Branding edited: the guide and weather channels restyle themselves; slates are re-rendered on demand."""
        log.info("branding is now %s (%s)", branding.name(), branding.short())

    def header_logo(self, ch):
        """What the guide / weather channel draws in its top-left corner:
        {"mode", "image" (PIL RGBA or None), "size", "recolor", "key"}. Falls back to the station mark."""
        from PIL import Image
        from .config import HEADER_LOGO_DEFAULT
        from .graphics import default_logo
        hl = dict(HEADER_LOGO_DEFAULT, **((ch or {}).get("header_logo") or {}))
        mode = hl["mode"] if hl["mode"] in ("station", "channel", "custom", "name", "none") else "station"
        out = {"mode": mode, "image": None, "size": max(40, min(200, int(hl.get("size") or 100))),
               "recolor": bool(hl.get("recolor")), "key": None}
        if mode in ("channel", "custom") and ch:
            logos = self.store.data_dir / "logos"
            if mode == "channel":
                p = logos / f"{ch['id']}.png"
                p = p if (ch.get("logo") or {}).get("file") and p.exists() else None
            else:
                p = logos / f"{ch['id']}-header.png"
                p = p if hl.get("file") and p.exists() else None
            try:
                if mode == "custom" and p is None:
                    raise FileNotFoundError("no custom header logo uploaded")
                if p is not None:
                    key = (str(p), p.stat().st_mtime)
                    img = self._header_cache.get(key) or Image.open(p).convert("RGBA")
                else:                    # "this channel's logo" with none uploaded: the generated badge
                    key = ("badge", ch.get("id"), ch.get("number"), ch.get("name"))
                    img = self._header_cache.get(key) or Image.open(io.BytesIO(default_logo(self.fonts(), ch, 400))).convert("RGBA")
                if len(self._header_cache) > 8:
                    self._header_cache.clear()
                self._header_cache[key] = img
                out["image"], out["key"] = img, key
            except Exception as e:
                log.info("header logo for %s unavailable (%s); using the station mark", ch.get("name"), e)
                out["mode"] = "station"
        out["look"] = (out["mode"], out["key"], out["size"], out["recolor"])
        return out

    def theme_fonts(self, T, text_id="theme", display_id="theme"):
        """(text fonts, display fonts) for a theme, honouring per-channel overrides."""
        t = T.font("guide") if text_id in (None, "", "theme") else text_id
        dsp = T.font("guide_display") if display_id in (None, "", "theme") else display_id
        return self.font_set(t), self.font_set(dsp)

    def clock_font(self, ch):
        """(font file, size scale) for a channel's on-screen clock."""
        fid = (ch.get("clock") or {}).get("font") or "theme"
        if fid == "theme":
            fid = self.theme(ch).font("clock")
        f = fontlib.get(fid)
        path = fontlib.file_path(f, True) if f else ""
        if not path:
            return self.fonts().path_for("", True), 1.0
        return path, float(f.get("scale", 1.0))

    SUB_SIZES = {"small": 16, "medium": 20, "large": 25, "huge": 31}

    def subtitle_style(self, cfg, lang, codec):
        """libass options for text subtitles: our fonts folder, plus a font/size/style override for plain (SRT)
        subtitles. Styled ASS subtitles (anime typesetting) keep their own look."""
        out = {"fontsdir": str(fontlib.FONT_DIR)}
        if codec in ("ass", "ssa") and not cfg.get("override_ass"):
            return out
        cjk = (lang or "")[:2] in ("ja", "jp", "zh", "ch", "ko") or lang in ("jpn", "chi", "zho", "kor")
        fid = cfg.get("font") or ""
        f = fontlib.get(fid) if fid else None
        if cjk and not (f and f.get("cjk")):
            fid = "maru"           # a font that has Japanese characters
        if not fid or fid == "system" or not fontlib.file_path(fontlib.get(fid)):
            fid = "inter"          # always name a font we ship, so it works even where ffmpeg can't see system fonts
        fam = fontlib.family(fid)
        style = [f"FontSize={self.SUB_SIZES.get(cfg.get('size'), 20)}", "MarginV=22", "Shadow=1"]
        if fam:
            style.insert(0, f"FontName={fam}")
        if cfg.get("style") == "box":
            style += ["BorderStyle=3", "Outline=1", "BackColour=&H60000000"]
        else:
            style += ["BorderStyle=1", "Outline=2"]
        out["style"] = ",".join(style)
        return out

    def up_next_overlay(self, ch, t0, t1, title):
        """The 'UP NEXT > title' lower-third in the channel theme's font and colours."""
        T = self.theme(ch)
        Ft, _ = self.theme_fonts(T)
        label = Ft.text(f"UP NEXT  ›  {title}", True)
        return (t0, t1, label, {"font": Ft.path_for(label, True), "box": T.hex["accent2"],
                                "fg": T.hex["on_accent"] if T.light else "#ffffff"})

    def encoder_check(self):
        """(encoder to use, problem or ""). A hardware encoder chosen in Settings is tried once (and again whenever the
        encoder, its device or the ffmpeg changes); if it can't start on this computer (no GPU, no driver: a backup
        restored from another machine, say), channels use the CPU encoder instead of failing, and Settings says why.
        For VAAPI (AMD / Intel graphics on Linux) the graphics device is found automatically unless one is set."""
        from . import hwenc
        st = self.store.settings
        want = st.get("video_encoder") or "libx264"
        key = (self.ffmpeg_path(), want, st.get("vaapi_device"), st.get("resolution"), st.get("encoder_preset"))
        with self._enc_lock:
            c = getattr(self, "_enc_check", None)
            if c and c[0] == key:
                return c[1], c[2]
            use, problem, device = want, "", None
            if want == "h264_vaapi":
                device = hwenc.vaapi_device(st.get("vaapi_device"))
            if want != "libx264":
                ok, why = hwenc.test(key[0], dict(st, vaapi_device=device) if device else st)
                if ok is False:
                    problem, use = why, "libx264"
                    log.warning("the %s encoder can't start on this computer (%s): using the CPU (libx264) instead. "
                                "Pick another encoder in Settings -> Video.", want, problem)
                elif ok is None:
                    log.info("couldn't test the %s encoder (%s); using it as set", want, why)
                elif device:
                    log.info("video encoder: VAAPI on %s", device)
            self._enc_check = (key, use, problem)
            self._enc_device = device if use == "h264_vaapi" else None
            return use, problem

    def hw_decode_ok(self, st):
        """Settings → Video → "Decode the video on the graphics card too", checked once per ffmpeg, encoder and
        device: if it can't here (no driver, a backup restored on another computer), the processor decodes as
        before instead of every channel failing."""
        from . import hwenc
        from .ffmpeg import hwdec_args
        args = hwdec_args(st)
        if not st.get("hw_decode") or not args:
            return False
        key = (self.ffmpeg_path(), tuple(args))
        c = getattr(self, "_hwdec_check", None)
        if c and c[0] == key:
            return c[1]
        ok, why = hwenc.test_decode(self.ffmpeg_path(), self.store.data_dir / "cache", args)
        if ok is False:
            log.warning("decoding on the graphics card (%s) doesn't work here (%s): the processor decodes instead",
                        args[1], why)
        self._hwdec_check = (key, ok is not False, why)
        return ok is not False

    def builder(self):
        st = self.store.settings
        use, _ = self.encoder_check()
        if use != (st.get("video_encoder") or "libx264"):
            st = dict(st, video_encoder=use)

        elif use == "h264_vaapi" and getattr(self, "_enc_device", None):
            st = dict(st, vaapi_device=self._enc_device)      # the graphics device found (or set)
        if st.get("hw_decode") and not self.hw_decode_ok(st):
            st = dict(st, hw_decode=False)
        b = Builder(st, self.ffmpeg_path(), self.fonts())
        b.clock_font = self.clock_font
        b.input_queue = self.ffmpeg_input_queue()
        b.reconnect_net = self.ffmpeg_http_option("reconnect_on_network_error")
        return b

    def local_base(self):
        """How this server's own ffmpeg reaches it (the YouTube relay)."""
        h = self.bind_host if self.bind_host not in ("", "0.0.0.0", "::") else "127.0.0.1"
        return f"http://{h}:{self.port}"

    def is_local_client(self, ip):
        ip = (ip or "").removeprefix("::ffff:")
        return ip.startswith("127.") or ip == "::1" or ip == self.bind_host

    def channel_say(self, cid):
        """Write to a channel's log (and broadcast.log) from outside its session."""
        def say(msg):
            log.info("%s", msg)
            s = self.sessions.active.get(cid) if cid else None
            if s is not None:
                try:
                    s.logf(msg)
                except Exception:
                    pass
        return say

    def public_url(self):
        """Settings -> Server address, else BUMPERLINE_URL from the environment (how a Docker container, which can't
        see the network's own address, is told it), else "" (work it out)."""
        return ((self.store.settings.get("public_url") or "").strip() or os.environ.get("BUMPERLINE_URL", "").strip()).rstrip("/")

    def default_base(self):
        pub = self.public_url()
        return pub or f"http://{lan_ip()}:{self.port}"

    def music_paths(self):
        st = self.store.settings
        return [st.get("bumper_music_path")] + [c.get("music_path") for c in self.store.channels()] + \
               [b.get("music_path") for b in self.store.bumpers()]

    def _music_scan(self):
        """Look for new music to measure (bumper/guide/weather beds). Waits a couple of minutes after startup so it
        doesn't compete with getting the channels on the air, then checks every 30 minutes."""
        self.stop_evt.wait(120)
        while not self.stop_evt.is_set():
            if self.store.settings.get("music_match_loudness", True):
                try:
                    loudness.prewarm(self.music_paths())
                except Exception as e:
                    log.warning("music loudness scan failed: %s", e)
            self.stop_evt.wait(1800)

    def fetch_image(self, item_id, h, wide=False):
        """Art for an item: the poster, or with wide a landscape picture (a backdrop or a still from it). YouTube
        thumbnails (already wide) come from YouTube, everything else from its media server."""
        if youtube.is_youtube(item_id):
            return youtube.thumbnail_bytes(item_id, h)
        return self.media.image_bytes(item_id, h, wide)

    def start_maintenance(self):
        loudness.init(self.store.data_dir / "cache" / "music-loudness.json", self.ffmpeg_path)
        threading.Thread(target=self.encoder_check, daemon=True, name="encoder-check").start()
        threading.Thread(target=self._maintain, daemon=True, name="maintenance").start()
        threading.Thread(target=self.cast.start, daemon=True, name="cast-discovery").start()

    def _update_tick(self):
        try:
            self.updater.tick()                # checks for updates; installs them at night in "auto" mode
        except Exception:
            log.exception("update check failed")

    def _maintain(self):
        time.sleep(3)
        threading.Thread(target=self._music_scan, daemon=True, name="music-scan").start()
        while not self.stop_evt.is_set():
            if self.media.any():
                for ch in self.store.channels():
                    if ch.get("type") in ("guide", "weather") or not ch.get("enabled", True):
                        continue
                    try:
                        self.sched.ensure(ch)
                    except Exception as e:
                        log.warning("schedule maintenance failed for %s: %s", ch["name"], e)
            self.autobackup.run()              # daily / weekly backups, when they're switched on and due
            try:
                youtube.cleanup()                  # YouTube videos downloaded ahead that aren't needed any more
            except Exception as e:
                log.warning("cleaning up YouTube downloads failed: %s", e)
            threading.Thread(target=self._update_tick, daemon=True, name="update-check").start()
            self.stop_evt.wait(600)
