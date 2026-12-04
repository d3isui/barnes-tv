"""Builds ffmpeg command lines. Every segment of a channel is encoded with identical parameters so the
MPEG-TS pieces can be glued into one continuous broadcast."""
import os
import subprocess
import re
import random

from . import loudness
from .config import IS_WINDOWS, NO_WINDOW
from .graphics import image_size
from . import branding


def esc(value):
    """Escape a value for use inside an ffmpeg filtergraph option (both escaping levels)."""
    v = str(value).replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")
    return "'" + v.replace("'", "'\\''") + "'"


def parse_res(res):
    try:
        w, h = (int(x) for x in str(res).lower().split("x"))
        return w - w % 2, h - h % 2
    except Exception:
        return 1280, 720


NVENC_PRESETS = {"ultrafast": "p1", "superfast": "p1", "veryfast": "p2", "faster": "p3", "fast": "p4",
                 "medium": "p5", "slow": "p6", "slower": "p7", "veryslow": "p7"}


# Decoding on the graphics card too ("hw_decode"): which of ffmpeg's hardware decoders goes with each encoder, and
# the codecs it's safe to hand them on every card of that kind. Asking a card for one it lacks (AV1 on older cards)
# fails outright instead of falling back, so anything else is decoded by the processor (and a program that still
# fails on the card is restarted with the processor decoding it: streamer.py).
HWDEC_CODECS = {
    "cuda": {"h264", "hevc", "h265", "mpeg2video", "mpeg1video", "vc1", "vp8", "vp9"},      # NVIDIA, GTX 10 series on
    "d3d11va": {"h264", "hevc", "h265", "mpeg2video", "vc1", "vp9"},                       # Windows: AMD, Intel, NVIDIA
    "vaapi": {"h264", "hevc", "h265", "vp9", "mpeg2video"},                                 # Linux: AMD, Intel
    "videotoolbox": {"h264", "hevc", "h265"},                                               # Mac
}


def hwdec_kind(st):
    """The hardware decoder that goes with the encoder in these settings ("" = the processor decodes)."""
    enc = st.get("video_encoder") or "libx264"
    if enc == "h264_nvenc":
        return "cuda"
    if enc in ("h264_amf", "h264_qsv"):
        return "d3d11va" if os.name == "nt" else "vaapi"
    if enc == "h264_vaapi":
        return "vaapi"
    if enc == "h264_videotoolbox":
        return "videotoolbox"
    return ""


def hwdec_args(st):
    """Input options to decode on the graphics card (frames come back to the processor for the logo, clock...)."""
    kind = hwdec_kind(st)
    if not kind:
        return []
    if kind == "vaapi":
        return ["-hwaccel", "vaapi", "-hwaccel_device", st.get("vaapi_device") or "/dev/dri/renderD128"]
    return ["-hwaccel", kind]


AMF_QUALITY = {"ultrafast": "speed", "superfast": "speed", "veryfast": "speed", "faster": "balanced",
               "fast": "balanced", "medium": "quality", "slow": "quality", "slower": "quality", "veryslow": "quality"}


TAGS = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
COLOR_ARGS = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]


def encoder_args(st):
    """Returns (args before inputs, filter tail, encoder args)."""
    enc = st.get("video_encoder") or "libx264"
    fps = int(st.get("framerate") or 30)
    br = int(st.get("video_bitrate_kbps") or 4000)
    preset = st.get("encoder_preset") or "veryfast"
    g = str(fps * 2)
    rate = ["-b:v", f"{br}k", "-maxrate", f"{br}k", "-bufsize", f"{br * 2}k"]
    pre, tail = [], ""
    if enc == "h264_nvenc":
        args = ["-c:v", "h264_nvenc", "-preset", NVENC_PRESETS.get(preset, preset if preset.startswith("p") else "p4"),
                "-rc", "cbr", "-profile:v", "high", "-g", g, "-forced-idr", "1"] + rate
    elif enc == "h264_qsv":
        tail = ",format=nv12"
        args = ["-c:v", "h264_qsv", "-preset", preset if preset in NVENC_PRESETS else "veryfast",
                "-profile:v", "high", "-g", g] + rate
    elif enc == "h264_amf":
        tail = ",format=nv12"
        # AMD on Windows: the speed preset picks AMF's quality setting (speed / balanced / quality)
        args = ["-c:v", "h264_amf", "-usage", "transcoding", "-quality", AMF_QUALITY.get(preset, "speed"), "-rc", "cbr",
                "-profile:v", "high", "-bf", "0", "-g", g] + rate
    elif enc == "h264_vaapi":
        pre = ["-vaapi_device", st.get("vaapi_device") or "/dev/dri/renderD128"]
        tail = ",format=nv12,hwupload"
        # AMD (Mesa radeonsi) and Intel: constant bitrate suits a live stream; no B-frames keeps latency low
        args = ["-c:v", "h264_vaapi", "-rc_mode", "CBR", "-profile:v", "high", "-bf", "0", "-g", g] + rate
    elif enc == "h264_videotoolbox":
        args = ["-c:v", "h264_videotoolbox", "-realtime", "1", "-profile:v", "high", "-g", g] + rate
    else:
        args = ["-c:v", "libx264", "-preset", preset, "-profile:v", "high", "-level:v", "4.1", "-g", g,
                "-keyint_min", g, "-sc_threshold", "0", "-x264-params", "repeat-headers=1"] + rate
    return pre, tail, args + COLOR_ARGS


def _clock_text(fmt):
    if fmt == "24h":
        return "%{localtime:%H\\:%M}"
    if fmt == "24h_sec":
        return "%{localtime:%H\\:%M\\:%S}"
    hour = "%#I" if IS_WINDOWS else "%-I"
    if fmt == "12h_plain":
        return "%{localtime:" + hour + "\\:%M}"
    if fmt == "12h_sec":
        return "%{localtime:" + hour + "\\:%M\\:%S %p}"
    return "%{localtime:" + hour + "\\:%M %p}"


def _ffcolor(value, default):
    v = (value or "").strip().lstrip("#")
    return "0x" + v.lower() if len(v) == 6 and all(c in "0123456789abcdefABCDEF" for c in v) else default


def _num(v, default, lo, hi):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def clock_filter(clock, font, fs, x, y):
    """drawtext for the corner clock: font, colour, text opacity, outline, shadow and the bar behind it."""
    op = _num(clock.get("opacity", 100), 100, 5, 100) / 100
    bg = _num(clock.get("bg_opacity", 35), 35, 0, 100) / 100
    color = _ffcolor(clock.get("color"), "white")
    out = [f"drawtext=fontfile={esc(font)}:text={esc(_clock_text(clock.get('format', '12h')))}",
           f"fontsize={fs}:fontcolor={color}@{op:.2f}:x={x}:y={y}"]
    outline = clock.get("outline", "none")
    if outline in ("thin", "thick"):
        bw = max(1, round(fs * (0.045 if outline == "thin" else 0.09)))
        out.append(f"borderw={bw}:bordercolor=black@{min(1.0, op * 0.95):.2f}")
    if clock.get("shadow", True):
        sh = max(1, round(fs / 22))
        out.append(f"shadowx={sh}:shadowy={sh}:shadowcolor=black@{0.6 * op:.2f}")
    if bg > 0:
        out.append(f"box=1:boxcolor=black@{bg:.2f}:boxborderw={max(4, fs // 4)}")
    return ":".join(out)


def _corner(pos, m, w_expr, h_expr):
    """x/y expressions for a corner, given overlay/drawtext width & height expressions."""
    x = str(m) if "left" in pos else f"W-{w_expr}-{m}"
    y = str(m) if "top" in pos else f"H-{h_expr}-{m}"
    return x, y


_music_len = {}


def music_length(ffmpeg, path):
    """Seconds of audio in a music file (cached; None if unknown)."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    if key not in _music_len:
        dur = None
        try:
            r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", path], capture_output=True, text=True,
                               timeout=15, creationflags=NO_WINDOW, errors="replace")
            m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr)
            if m:
                dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        except Exception:
            pass
        if len(_music_len) > 2000:
            _music_len.clear()
        _music_len[key] = dur
    return _music_len[key]


class Builder:
    def __init__(self, settings, ffmpeg_path, fonts):
        self.st = settings
        self.ffmpeg = ffmpeg_path
        self.fonts = fonts            # graphics.Fonts
        self.W, self.H = parse_res(settings.get("resolution"))
        self.fps = int(settings.get("framerate") or 30)
        self.clock_font = None        # callable(ch) -> (font file, size scale); set by App.builder()

    def music_start(self, path):
        """Start music somewhere random in the song (never in its last minute), so a bed doesn't always open the
        same way. Returns input options for ffmpeg."""
        length = music_length(self.ffmpeg, path)
        if not length or length <= 75:
            return []
        return ["-ss", f"{random.uniform(0, length - 60):.2f}"]

    def music_af(self, ch, path):
        """Audio filters for a music bed: a fixed gain so the music plays as loud as the shows (measured once per
        file), plus the user's own volume adjustment."""
        try:
            extra = max(-30.0, min(10.0, float(self.st.get("music_volume_db") or 0)))
        except (TypeError, ValueError):
            extra = 0.0
        if self.st.get("music_match_loudness", True):
            target = loudness.NORMALIZED_LUFS if ch.get("normalize_audio") and ch.get("type") not in ("guide", "weather") \
                else loudness.TV_LUFS
            g = loudness.gain_db(path, target, extra)
        else:
            g = extra
        if abs(g) < 0.05:
            return ""
        # turning quiet music up could clip: a limiter catches the peaks
        return f",volume={g:.1f}dB" + (",alimiter=limit=0.95:level=0" if g > 0 else "")

    reconnect_net = False   # set by the app: this ffmpeg can reconnect after a TCP/TLS error (-reconnect_on_network_error)
    input_queue = True      # set by the app: False for ffmpeg builds where -thread_queue_size is output-only (ffmpeg 9)

    def _reconnect(self):
        """Pick a network input back up when the connection drops: before the end of the file, after a TCP/TLS error
        (YouTube's servers close long downloads every few minutes) and on a server error."""
        out = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "4"]
        if self.reconnect_net:
            out += ["-reconnect_on_network_error", "1", "-reconnect_on_http_error", "5xx"]
        return out

    def _in_queue(self, n):
        """-thread_queue_size for the next input, where this ffmpeg still has the input option."""
        return ["-thread_queue_size", str(n)] if self.input_queue else []

    # ------------------------------------------------------------ overlays
    def _overlay_graph(self, ch, base_label, logo_path, up_next=None, credits=None):
        """Returns (graph fragment, output label, uses_logo_input)."""
        W, H = self.W, self.H
        m = round(H * 0.045)
        parts, cur = [], base_label
        credits = credits or {}
        ticker = credits.get("ticker")
        band_h = round(H * 0.066) // 2 * 2 if ticker else 0
        top_off = band_h if ticker and ticker.get("pos") == "top" else 0      # keep the logo and clock clear of it
        bot_off = band_h if ticker and ticker.get("pos") != "top" else 0
        prog = credits.get("progress")
        pl = self._progress_layout(prog) if prog else None
        edge_top, edge_bot = top_off, bot_off                  # where an edge progress bar sits
        if pl and prog.get("place") == "top":
            top_off += pl["total"] + int(m * 0.6)
        elif pl and prog.get("place", "bottom") == "bottom":
            bot_off += pl["total"] + int(m * 0.6)
        logo_cfg = ch.get("logo") or {}
        lw = lh = 0
        logo_pos = logo_cfg.get("position", "top-right")
        if logo_path and os.path.isfile(logo_path):
            iw, ih = image_size(logo_path)
            lw = max(16, int(W * float(logo_cfg.get("size_percent") or 12) / 100)) // 2 * 2
            lh = max(2, int(lw * ih / max(1, iw))) // 2 * 2
            if lh > H * 0.3:
                lh = int(H * 0.3) // 2 * 2
                lw = max(2, int(lh * iw / max(1, ih))) // 2 * 2
            op = max(0.05, min(1.0, float(logo_cfg.get("opacity") or 0.85)))
            x = str(m) if "left" in logo_pos else str(W - lw - m)
            y = str(m + top_off) if "top" in logo_pos else str(H - lh - m - bot_off)
            parts.append(f"[1:v]format=rgba,scale={lw}:{lh},colorchannelmixer=aa={op:.2f}[lg]")
            parts.append(f"[{cur}][lg]overlay={x}:{y}:format=auto:eof_action=repeat[ov]")
            cur = "ov"
        texts = []
        if ticker:
            texts += self._ticker(ticker, band_h)
        clock = ch.get("clock") or {}
        if clock.get("enabled"):
            pos = clock.get("position", "top-left")
            font, scale = self.clock_font(ch) if self.clock_font else (self.fonts.path_for("", True), 1.0)
            fs = max(10, int(H * float(clock.get("size_percent") or 4.5) / 100 * scale))
            x, _ = _corner(pos, m, "tw", "th")
            y = str(m + top_off) if "top" in pos else f"H-th-{m + bot_off}"
            if lw and pos == logo_pos:  # same corner as the logo: stack the clock beside it
                gap = int(m * 0.4)
                y = f"{m + lh + gap + top_off}" if "top" in pos else f"H-th-{m + lh + gap + bot_off}"
            if font:
                texts.append(clock_filter(clock, font, fs, x, y))
        anchor = None
        if credits.get("corner"):
            below = (pl["total"] + int(m * 0.4)) if pl and prog.get("place") == "credits" else 0
            ctexts, anchor = self._corner_credits(credits["corner"], m, lw, lh, logo_pos, clock, top_off, bot_off, below)
            texts += ctexts
        if pl:
            ov, cur, ptexts = self._progress_bar(prog, pl, cur, m, lw, lh, logo_pos, clock, edge_top, edge_bot,
                                                 top_off, bot_off, anchor)
            parts += ov
            texts += ptexts
        if up_next:
            t0, t1, label = up_next[:3]
            style = up_next[3] if len(up_next) > 3 else {}
            fs = max(12, int(H * 0.042))
            font = style.get("font") or self.fonts.path_for(label, True)
            box = _ffcolor(style.get("box"), "0x1d4ed8")
            fg = _ffcolor(style.get("fg"), "white")
            if font:
                x = str(m) if logo_pos != "bottom-left" or not lw else str(m + lw + m)
                alpha = (f"if(lt(t,{t0:.2f}),0,if(lt(t,{t0 + 0.6:.2f}),(t-{t0:.2f})/0.6,"
                         f"if(lt(t,{t1 - 0.6:.2f}),1,if(lt(t,{t1:.2f}),({t1:.2f}-t)/0.6,0))))")
                texts.append(
                    f"drawtext=fontfile={esc(font)}:expansion=none:text={esc(label)}:fontsize={fs}"
                    f":fontcolor={fg}:x={x}:y=H-th-{int(m * 1.6) + bot_off}:box=1:boxcolor={box}@0.9"
                    f":boxborderw={fs // 2}:enable={esc(f'between(t,{t0:.2f},{t1:.2f})')}:alpha={esc(alpha)}")
        if texts:
            parts.append(f"[{cur}]" + ",".join(texts) + "[tx]")
            cur = "tx"
        return parts, cur, bool(lw)

    def _ticker(self, tk, bh):
        """Music channels: a band along the top or bottom with a NOW PLAYING tag and the song (and what's next)
        scrolling past, like a news crawl."""
        W, H = self.W, self.H
        y0 = 0 if tk.get("pos") == "top" else H - bh
        fs = max(10, int(bh * 0.5))
        font, bold = tk.get("font"), tk.get("bold") or tk.get("font")
        if not font:
            return []
        label = tk.get("label") or "NOW PLAYING"
        try:
            from PIL import ImageFont
            lab_w = int(ImageFont.truetype(bold, fs).getlength(label)) + fs * 2
        except Exception:
            lab_w = int(len(label) * fs * 0.66) + fs * 2
        spd = max(30, int(float(tk.get("speed") or 95) * H / 720))
        ty = y0 + (bh - fs) // 2
        band, acc = _ffcolor(tk.get("band"), "0x0b1a4a"), _ffcolor(tk.get("accent"), "0xffd23f")
        fg, on_acc = _ffcolor(tk.get("fg"), "white"), _ffcolor(tk.get("on_accent"), "black")
        line = _ffcolor(tk.get("accent"), "0xffd23f")
        edge = y0 if tk.get("pos") != "top" else y0 + bh - 2
        return [
            f"drawbox=x=0:y={y0}:w={W}:h={bh}:color={band}@0.9:t=fill",
            f"drawbox=x=0:y={edge}:w={W}:h=2:color={line}:t=fill",
            f"drawtext=fontfile={esc(font)}:expansion=none:text={esc(tk['text'])}:fontsize={fs}:fontcolor={fg}"
            # starts right beside the tag (no empty band while it scrolls in), then loops in from the right edge
            f":y={ty}:x={esc(f'{W}-mod(t*{spd}+{W - lab_w - fs},{W}-{lab_w}+tw+{fs * 3})')}",
            f"drawbox=x=0:y={y0 + (2 if tk.get('pos') != 'top' else 0)}:w={lab_w}:h={bh - 2}:color={acc}:t=fill",
            f"drawtext=fontfile={esc(bold)}:expansion=none:text={esc(label)}:fontsize={fs}:fontcolor={on_acc}"
            f":y={ty}:x={fs}",
        ]

    def _corner_credits(self, c, m, lw, lh, logo_pos, clock, top_off, bot_off, below=0):
        """Music channels: artist / "title" / album / label in a corner, white with a shadow, fading in at the start
        of a video and again near its end (the way music video channels did it)."""
        H = self.H
        lines = c.get("lines") or []
        font, bold = c.get("font"), c.get("bold") or c.get("font")
        windows = [(a, b) for a, b in c.get("windows") or [] if b - a > 0.5]
        if not lines or not font or not windows:
            return [], None
        pos = c.get("pos") or "bottom-left"
        top = "top" in pos
        big, small = max(12, int(H * 0.05)), max(10, int(H * 0.036))
        heights = [int((big if b else small) * 1.28) for _, b in lines]
        total = sum(heights)
        shift = 0
        if lw and logo_pos == pos:                                  # don't sit on the logo
            shift = lh + int(m * 0.5)
        elif clock.get("enabled") and clock.get("position", "top-left") == pos:
            shift = int(H * float(clock.get("size_percent") or 4.5) / 100) + int(m * 0.6)
        mx = int(m * 1.4)
        y = (m + top_off + shift) if top else (H - int(m * 1.5) - bot_off - shift - total - below)
        enable = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in windows)
        alpha = "+".join(f"if(between(t,{a:.2f},{b:.2f}),min(1,min((t-{a:.2f})/0.7,({b:.2f}-t)/0.7)),0)" for a, b in windows)
        out = []
        for (text, is_big), h in zip(lines, heights):
            fs = big if is_big else small
            x = str(mx) if "left" in pos else f"W-tw-{mx}"
            out.append(f"drawtext=fontfile={esc(bold if is_big else font)}:expansion=none:text={esc(text)}:fontsize={fs}"
                       f":fontcolor=white:shadowcolor=black@0.75:shadowx={max(1, fs // 14)}:shadowy={max(1, fs // 14)}"
                       f":x={x}:y={y}:enable={esc(enable)}:alpha={esc(alpha)}")
            y += h
        return out, {"pos": pos, "y": y, "mx": mx, "windows": windows}

    # ---------- song progress (music channels)
    def _progress_layout(self, p):
        H = self.H
        bh = {"thin": max(4, int(H * 0.007)), "medium": max(6, int(H * 0.011)), "thick": max(8, int(H * 0.017))}.get(
            p.get("thickness") or "medium", max(6, int(H * 0.011))) // 2 * 2
        fs = max(10, int(H * {"small": 0.03, "large": 0.045}.get(p.get("text_size"), 0.036)))
        style = p.get("style") or "bar_time"
        bar, labels = style in ("bar", "bar_time"), style in ("bar_time", "time")
        total = (bh if bar else 0) + (int(fs * 1.25) if labels else 0) + (int(fs * 0.2) if bar and labels else 0)
        return {"bh": bh, "fs": fs, "bar": bar, "labels": labels, "total": total, "style": style}

    @staticmethod
    def _clock_expr(sec_expr):
        """drawtext text that counts m:ss from an expression of t (the segment's clock)."""
        return f"%{{eif:trunc(({sec_expr})/60):d}}:%{{eif:mod(trunc({sec_expr}),60):d:2}}"

    def _progress_bar(self, p, L, cur, m, lw, lh, logo_pos, clock, edge_top, edge_bot, top_off, bot_off, anchor):
        """How far into the song: a bar filling up (drawn by ffmpeg as the video plays) and/or the time."""
        W, H, fps = self.W, self.H, self.fps
        M, D, dur = float(p["media0"]), float(p["length"]), float(p["duration"])
        font = p.get("font")
        if D <= 0 or (L["labels"] and not font):
            return [], cur, []
        place, mx = p.get("place") or "bottom", int(m * 1.4)
        width = int(W * {"small": 0.2, "medium": 0.3, "large": 0.42}.get(p.get("width"), 0.3)) // 2 * 2
        corner = p.get("corner") or "bottom-left"
        windows = p.get("windows")
        if place == "credits":
            if anchor:
                corner, windows = anchor["pos"], (windows if p.get("when") != "credits" else anchor["windows"])
                x0 = mx if "left" in corner else W - mx - width
                y = anchor["y"] + int(m * 0.4)
                bw = width
            else:
                place = "corner"                      # no corner credits on this channel: a corner instead
        if place in ("bottom", "top"):
            bw, x0 = W - 2 * mx, mx
            y = (edge_top + int(m * 0.6)) if place == "top" else (H - edge_bot - int(m * 0.6) - L["total"])
        elif place == "corner":
            bw = width
            x0 = mx if "left" in corner else W - mx - bw
            shift = 0
            if lw and logo_pos == corner:
                shift = lh + int(m * 0.5)
            elif clock.get("enabled") and clock.get("position", "top-left") == corner:
                shift = int(H * float(clock.get("size_percent") or 4.5) / 100) + int(m * 0.6)
            y = (m + top_off + shift) if "top" in corner else (H - int(m * 1.2) - bot_off - shift - L["total"])
        enable = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in windows) if windows else ""
        en = f":enable={esc(enable)}" if enable else ""
        parts, texts = [], []
        if L["bar"]:
            bh = L["bh"]
            fill = _ffcolor(p.get("color"), "0xffd23f")
            track = f"{_ffcolor(p.get('track'), '0xffffff')}@{float(p.get('track_alpha') or 0.3):.2f}"
            d = f"{dur + 5:.2f}"
            parts += [f"color=c={track}:s={bw}x{bh}:r={fps}:d={d},format=rgba[pbt]",
                      f"color=c={fill}:s={bw}x{bh}:r={fps}:d={d},format=rgba[pbf]",
                      f"[pbt][pbf]overlay=x={esc(f'-{bw}+clip((t+{M:.3f})/{D:.3f},0,1)*{bw}')}:y=0:eval=frame[pbb]",
                      f"[{cur}][pbb]overlay=x={x0}:y={y + L['total'] - bh}:eval=init{en}[pbo]"]
            cur = "pbo"
        if L["labels"]:
            pos_ = f"min(t+{M:.3f},{D:.3f})"
            el = self._clock_expr(pos_)
            rem = "-" + self._clock_expr(f"max(0,{D:.3f}-t-{M:.3f})")
            s = int(round(D))
            total = f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
            fmt = p.get("time_format") or "elapsed_total"
            fs = L["fs"]
            look = (f":fontsize={fs}:fontcolor=white:shadowcolor=black@0.8:shadowx={max(1, fs // 14)}:shadowy={max(1, fs // 14)}"
                    f":y={y}{en}")
            if L["style"] == "time":
                text = {"elapsed_total": f"{el} / {total}", "elapsed_remaining": f"{el}   {rem}",
                        "remaining": rem, "elapsed": el}.get(fmt, f"{el} / {total}")
                # along an edge: at the right; in a corner: on the corner's side
                x = str(x0) if place not in ("bottom", "top") and "left" in corner else f"{x0 + bw}-tw"
                texts.append(f"drawtext=fontfile={esc(font)}:text={esc(text)}:x={x}{look}")
            else:
                left, right = {"elapsed_total": (el, total), "elapsed_remaining": (el, rem), "remaining": (None, rem),
                               "elapsed": (el, None)}.get(fmt, (el, total))
                if left:
                    texts.append(f"drawtext=fontfile={esc(font)}:text={esc(left)}:x={x0}{look}")
                if right:
                    texts.append(f"drawtext=fontfile={esc(font)}:text={esc(right)}:x={x0 + bw}-tw{look}")
        return parts, cur, texts

    # ------------------------------------------------------------ commands
    def segment(self, ch, *, source=None, image=None, concat=None, duration, offset=0.0, ts_offset=0.0, audio_index=None,
                has_audio=True, hdr=False, logo_path=None, music=None, up_next=None, headers=None, preview=False,
                initial_burst=0.0, subtitle=None, audio_source=None, audio_headers=None, credits=None,
                hw_decode_ok=True):
        """source = media URL/path, or image = slate PNG. Produces MPEG-TS on stdout (or one JPEG if preview).
        audio_source: the sound comes from a separate address (YouTube sends picture and sound separately)."""
        st, W, H, fps = self.st, self.W, self.H, self.fps
        pre, vtail, venc = encoder_args(st)
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"] + (pre if not preview else [])
        re_ = [] if preview else ["-re"]
        # input 0: program, slate image, or a bumper (sequence of card images)
        if concat:
            # one still frame per card: pace with the realtime filter after fps (see below), not -re, so frames
            # flow out steadily instead of in bursts at each card change
            cmd += ["-f", "concat", "-safe", "0", "-i", str(concat)]
        elif image:
            cmd += ["-loop", "1", "-framerate", str(fps)] + re_ + ["-i", str(image)]
        else:
            if source.startswith("http"):
                if headers:
                    cmd += ["-headers", headers]
                cmd += self._reconnect()
            if offset > 0.5:
                cmd += ["-ss", f"{offset:.3f}"]
            if initial_burst and re_:
                cmd += ["-readrate_initial_burst", f"{initial_burst:.1f}"]
            if st.get("hw_decode") and not preview and hw_decode_ok:
                cmd += hwdec_args(st)          # decode on the graphics card too (frames come back for the logo, clock...)
            cmd += self._in_queue(1024) + re_ + ["-i", source]
        n_in = 1
        # input 1: logo
        if logo_path and os.path.isfile(logo_path):
            # one picture, not a looped stream: the overlay keeps showing its last frame, so the PNG is decoded,
            # scaled and faded once instead of 30 times a second
            cmd += ["-i", str(logo_path)]
            n_in += 1
        else:
            logo_path = None
        # separate sound track (YouTube): read in step with the picture
        aud_idx = None
        if audio_source and source and not preview:
            if audio_headers:
                cmd += ["-headers", audio_headers]
            cmd += self._reconnect()
            if offset > 0.5:
                cmd += ["-ss", f"{offset:.3f}"]
            if initial_burst and re_:
                cmd += ["-readrate_initial_burst", f"{initial_burst:.1f}"]
            cmd += self._in_queue(1024) + re_ + ["-i", audio_source]
            aud_idx = n_in
            n_in += 1
        # next input: audio bed for slates / silent media
        bed_idx = n_in
        still = bool(image or concat)
        need_bed = still or not has_audio
        bed_af, bed_music = "", False
        if need_bed:
            if music and os.path.isfile(music):
                cmd += ["-stream_loop", "-1"] + self.music_start(music) + re_ + ["-i", music]
                bed_af, bed_music = self.music_af(ch, music), True
            else:
                cmd += ["-f", "lavfi"] + re_ + ["-i", "anullsrc=r=48000:cl=stereo"]
        # ---- filtergraph
        if still:
            chain = [f"scale={W}:{H}:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv",
                     "format=yuv420p", f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2",
                     "setsar=1", f"fps={fps}", "format=yuv420p"] + (["realtime"] if concat and not preview else [])
            graph = ["[0:v]" + ",".join(chain) + "[base]"]
        else:
            chain = []
            if st.get("deinterlace", True):
                chain.append("bwdif=mode=send_frame:parity=auto:deint=interlaced")
            # to the channel's frame rate first: a 60 fps source on a 30 fps channel then only has half its frames
            # scaled, tone-mapped and drawn on
            chain.append(f"fps={fps}")
            if hdr and st.get("tonemap_hdr", True):
                # shrink first, then tone-map: the (floating-point) tone mapping at 720p is a small fraction of
                # the work at 4K
                chain.append(f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=bicubic")
                chain.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
                             "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv")
            chain += [f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=bicubic:out_color_matrix=bt709:out_range=tv",
                      "format=yuv420p", f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1"]
            sub = subtitle or {}
            if sub.get("kind") == "text":
                # libass draws at the output size. The input was seeked, so shift timestamps to the file's own
                # clock while the subtitles are drawn, then back. A delay set on the TV (subtitles from another cut
                # of the show) shifts them on top: + shows them later.
                off = max(0.0, float(offset or 0)) - float(sub.get("delay") or 0)
                opts = f"filename={esc(sub['file'])}"
                if sub.get("fontsdir"):
                    opts += f":fontsdir={esc(sub['fontsdir'])}"
                if sub.get("style"):
                    opts += f":force_style={esc(sub['style'])}"
                chain += [f"setpts=PTS{off:+.3f}/TB", f"subtitles={opts}", f"setpts=PTS{-off:+.3f}/TB"]
            if sub.get("kind") == "image":
                # bitmap subtitles (Blu-ray PGS, DVD VobSub, DVB) come from the file itself: scale to the picture, overlay
                graph = ["[0:V:0]" + ",".join(chain) + "[vid]",
                         f"[0:s:{int(sub['rel'])}]" + (f"setpts=PTS{float(sub['delay']):+.3f}/TB," if sub.get("delay") else "")
                         + f"scale={W}:{H}:force_original_aspect_ratio=decrease[subs]",
                         "[vid][subs]overlay=(W-w)/2:(H-h)/2:eof_action=pass:format=auto,format=yuv420p[base]"]
            else:
                graph = ["[0:V:0]" + ",".join(chain) + "[base]"]
        ov, cur, _ = self._overlay_graph(ch, "base", logo_path, up_next, credits)
        graph += ov
        # identical colour tags on every segment, so the H.264 headers never change mid-stream
        graph.append(f"[{cur}]format=yuv420p,{TAGS}{'' if preview else vtail}[v]")
        a_in = f"{bed_idx}:a" if need_bed else (f"{aud_idx}:a:0" if aud_idx is not None else
                                                (f"0:a:{audio_index}" if audio_index is not None else "0:a:0"))
        anorm = bed_af + (",loudnorm=I=-16:TP=-1.5:LRA=11" if ch.get("normalize_audio") and not still and not bed_music else "")
        if still and music and os.path.isfile(music) and duration > 3:
            anorm += f",afade=t=in:d=0.4,afade=t=out:st={max(0.0, duration - 1.2):.2f}:d=1.2"
        if not preview:
            graph.append(f"[{a_in}]aresample=48000:async=1:first_pts=0{anorm},"
                         f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a]")
        cmd += ["-filter_complex", ";".join(graph), "-map", "[v]"]
        if preview:
            cmd += ["-frames:v", "1", "-f", "image2", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"]
            return cmd
        cmd += ["-map", "[a]", "-t", f"{duration:.3f}"] + venc + [
            "-c:a", "aac", "-b:a", f"{int(st.get('audio_bitrate_kbps') or 192)}k", "-ar", "48000", "-ac", "2",
            "-max_muxing_queue_size", "4096", "-flush_packets", "1",
            "-f", "mpegts", "-mpegts_service_id", "1", "-metadata", f"service_provider={branding.name()}",
            "-metadata", f"service_name={ch.get('name', 'Channel')}",
            "-output_ts_offset", f"{ts_offset:.3f}", "pipe:1"]
        return cmd

    def weather(self, ch, crawl_file=None, crawl_font=None, crawl_y=0, crawl_x0=0, crawl_size=24, crawl_color="white",
                crawl_speed=110, label=None, label_color="black", label_box="yellow", band=None, band_color="black",
                music=None, ts_offset=0.0):
        """Weather channel: full-frame raw RGB frames at 1 fps on stdin, plus a smoothly scrolling crawl drawn by
        ffmpeg (the text file is re-read every second, so it can change without a restart)."""
        st, W, H, fps = self.st, self.W, self.H, self.fps
        pre, vtail, venc = encoder_args(st)
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"] + pre + [
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-framerate", "1",
            *self._in_queue(64), "-i", "pipe:0"]
        music_af = ""
        if music and os.path.isfile(music):
            cmd += ["-stream_loop", "-1"] + self.music_start(music) + ["-re", "-i", music]
            music_af = self.music_af(ch, music)
        else:
            cmd += ["-f", "lavfi", "-re", "-i", "anullsrc=r=48000:cl=stereo"]
        chain = [f"fps={fps}"]
        if crawl_file and crawl_font:
            spd = max(20, int(crawl_speed * H / 720))
            chain.append(
                f"drawtext=fontfile={esc(crawl_font)}:textfile={esc(crawl_file)}:reload={fps}:expansion=none"
                f":fontsize={crawl_size}:fontcolor={crawl_color}:y={crawl_y}-th/2"
                f":x={esc(f'{W}-mod(t*{spd},{W}-{crawl_x0}+tw)')}")
            if band:      # cover the crawl where it slides off to the left, under the label
                chain.append(f"drawbox=x=0:y={band[0]}:w={crawl_x0}:h={band[1] - band[0]}:color={band_color}:t=fill")
            if label:
                # the label's box is drawn to fit inside the crawl band (a box around the text could poke out of
                # the band with tall fonts and cover the line above it)
                try:
                    from PIL import ImageFont
                    tw = ImageFont.truetype(crawl_font, crawl_size).getlength(label)
                except Exception:
                    tw = len(label) * crawl_size * 0.6
                pad = max(6, crawl_size // 2)
                bx1 = int(crawl_x0 - crawl_size * 0.1)
                bx0 = int(bx1 - tw - 2 * pad)
                if band:
                    inset = max(3, int((band[1] - band[0]) * 0.12))
                    by0, by1 = band[0] + inset, band[1] - inset
                else:
                    by0, by1 = int(crawl_y - crawl_size * 0.9), int(crawl_y + crawl_size * 0.9)
                chain.append(f"drawbox=x={bx0}:y={by0}:w={bx1 - bx0}:h={by1 - by0}:color={label_box}:t=fill")
                chain.append(
                    f"drawtext=fontfile={esc(crawl_font)}:text={esc(label)}:expansion=none:fontsize={crawl_size}"
                    f":fontcolor={label_color}:x={bx0 + pad}:y={(by0 + by1) // 2}-th/2")
        v = "[0:v]" + ",".join(chain) + f",scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{TAGS}{vtail}[v]"
        a = f"[1:a]aresample=48000:async=1{music_af},aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a]"
        cmd += ["-filter_complex", v + ";" + a, "-map", "[v]", "-map", "[a]"] + venc + [
            "-c:a", "aac", "-b:a", f"{int(st.get('audio_bitrate_kbps') or 192)}k",
            "-flush_packets", "1", "-f", "mpegts", "-mpegts_service_id", "1",
            "-metadata", f"service_name={ch.get('name', 'Weather')}", "-output_ts_offset", f"{ts_offset:.3f}", "pipe:1"]
        return cmd

    def guide(self, ch, canvas_h, head_h, body_h, rows_h, scroll, speed, music=None, ts_offset=0.0):
        """Guide channel: raw RGB frames at 1 fps on stdin, scrolled + encoded by ffmpeg."""
        st, W, H, fps = self.st, self.W, self.H, self.fps
        pre, vtail, venc = encoder_args(st)
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"] + pre + [
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{canvas_h}", "-framerate", "1",
            *self._in_queue(64), "-i", "pipe:0"]
        music_af = ""
        if music and os.path.isfile(music):
            cmd += ["-stream_loop", "-1"] + self.music_start(music) + ["-re", "-i", music]
            music_af = self.music_af(ch, music)
        else:
            cmd += ["-f", "lavfi", "-re", "-i", "anullsrc=r=48000:cl=stereo"]
        spd = max(5, int(speed * H / 720))
        if scroll:
            v = (f"[0:v]fps={fps},split=2[h][b];[h]crop={W}:{head_h}:0:0[hh];"
                 f"[b]crop={W}:{body_h}:0:{head_h}+mod(t*{spd}\\,{rows_h})[bb];"
                 f"[hh][bb]vstack=2,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{TAGS}{vtail}[v]")
        else:
            v = f"[0:v]fps={fps},crop={W}:{H}:0:0,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{TAGS}{vtail}[v]"
        a = f"[1:a]aresample=48000:async=1{music_af},aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a]"
        cmd += ["-filter_complex", v + ";" + a, "-map", "[v]", "-map", "[a]"] + venc + [
            "-c:a", "aac", "-b:a", f"{int(st.get('audio_bitrate_kbps') or 192)}k",
            "-flush_packets", "1", "-f", "mpegts", "-mpegts_service_id", "1",
            "-metadata", f"service_name={ch.get('name', 'Guide')}", "-output_ts_offset", f"{ts_offset:.3f}", "pipe:1"]
        return cmd
