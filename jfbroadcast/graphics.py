"""Everything drawn with Pillow: channel logos, slates (up next / stand by), and the guide channel."""
import hashlib
import io
import logging
import re
import threading
import time
from .config import GUIDE_HEADER_DEFAULT
from .mediaservers import fs_name
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import fontlib, themes, branding


log = logging.getLogger("graphics")


BRAND_DIR = Path(__file__).resolve().parent.parent / "web" / "brand"
_brand_cache = {}


BRAND_KIND = {"barnes-wordmark.png": "wordmark", "orbital-b.png": "mark", "wordmark": "wordmark", "mark": "mark"}


def brand_image(name, max_w, max_h, opacity=1.0, tint=None):
    """The station artwork (Appearance -> Branding, else the Barnes logos), scaled to fit and optionally recoloured
    to the theme; None if missing."""
    from . import branding
    kind = BRAND_KIND.get(name, name)
    if not branding.recolor():
        tint = None                  # full-colour logos keep their own colours
    key = (kind, branding.version(), int(max_w), int(max_h), round(opacity, 2), tint)
    if key not in _brand_cache:
        try:
            src = branding.path(kind) if kind in ("wordmark", "mark") else BRAND_DIR / name
            im = Image.open(src).convert("RGBA")
            k = min(max_w / im.width, max_h / im.height)
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
            if tint:
                solid = Image.new("RGBA", im.size, tuple(tint) + (255,))
                solid.putalpha(im.getchannel("A"))
                im = solid
            if opacity < 1:
                im.putalpha(im.getchannel("A").point(lambda a: int(a * opacity)))
            if len(_brand_cache) > 64:
                _brand_cache.clear()
            _brand_cache[key] = im
        except Exception:
            _brand_cache[key] = None
    return _brand_cache[key]


_fit_cache = {}


def fit_image(img, max_w, max_h, tint=None):
    """A user's logo trimmed of empty borders and scaled (up or down) to fit the box, optionally recoloured."""
    key = (id(img), int(max_w), int(max_h), tint)
    if key in _fit_cache:
        return _fit_cache[key]
    im = img.convert("RGBA")
    box = im.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if box:
        im = im.crop(box)
    k = min(max_w / im.width, max_h / im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    if tint and im.getchannel("A").getextrema()[0] < 200:     # an opaque picture would just become a solid block
        solid = Image.new("RGBA", im.size, tuple(tint) + (255,))
        solid.putalpha(im.getchannel("A"))
        im = solid
    if len(_fit_cache) > 32:
        _fit_cache.clear()
    _fit_cache[key] = (im, img)      # keep the source alive so id() stays unique
    return _fit_cache[key]


def corner_logo(header, brand_name, box, image_box, tint, recolor_ink):
    """The artwork for a guide / weather header: the station mark, the user's chosen logo, or None
    (header["mode"] "name" / "none" are handled by the caller)."""
    header = header or {}
    k = (header.get("size") or 100) / 100
    if header.get("mode") in ("channel", "custom") and header.get("image") is not None:
        w, h = image_box
        return fit_image(header["image"], w * k, h * k, recolor_ink if header.get("recolor") else None)[0]
    w, h = box
    return brand_image(brand_name, w * k, h * k, 1.0, tint)


def is_cjk(text):
    for ch in text or "":
        o = ord(ch)
        if 0x3000 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xFF00 <= o <= 0xFFEF or 0xF900 <= o <= 0xFAFF:
            return True
    return False


CLOCK_FORMATS = {"12h": "6:30 PM", "12h_plain": "6:30", "12h_sec": "6:30:05 PM", "24h": "18:30",
                 "24h_sec": "18:30:05"}


def fmt_time(t, fmt="12h"):
    d = datetime.fromtimestamp(t)
    if fmt == "24h":
        return d.strftime("%H:%M")
    if fmt == "24h_sec":
        return d.strftime("%H:%M:%S")
    if fmt == "12h_plain":
        return d.strftime("%I:%M").lstrip("0")
    if fmt == "12h_sec":
        return d.strftime("%I:%M:%S %p").lstrip("0")
    return d.strftime("%I:%M %p").lstrip("0")


_cover_cache = {}
SUBSTITUTES = {"\u00b7": ("\u2022", "-"), "\u2013": ("-",), "\u2014": ("-",), "\u2026": ("...",),
               "\u2019": ("'",), "\u2018": ("'",), "\u201c": ('"',), "\u201d": ('"',), "\u2022": ("-",)}


def has_glyph(path, ch):
    """Whether a font file has a real glyph for a character (not the .notdef box)."""
    key = (path, ch)
    if key not in _cover_cache:
        try:
            f = ImageFont.truetype(path, 24)
            nd, m = f.getmask("\U000F0001"), f.getmask(ch)
            _cover_cache[key] = not (m.size == nd.size and bytes(m) == bytes(nd))
        except Exception:
            _cover_cache[key] = True
    return _cover_cache[key]


class Fonts:
    """A font family for Pillow. Library fonts get a size correction (scale) and fall back to the system fonts
    for characters they don't have (e.g. Japanese titles in a Latin-only display font)."""

    def __init__(self, paths, scale=1.0, fallback=None, has_cjk=False, font_id="system"):
        self.paths = paths
        self.scale = scale
        self.fallback = fallback
        self.has_cjk = has_cjk
        self.id = font_id
        self._cache = {}

    def covers(self, path, text):
        return all(has_glyph(path, c) for c in set(text or "") if ord(c) > 126 and not c.isspace())

    def _pick(self, text, bold):
        p = self.paths.get("bold" if bold else "regular") or ""
        if is_cjk(text) and not self.has_cjk:
            if self.paths.get("cjk"):
                return self.paths["cjk"], 1.0
            if self.fallback:
                return self.fallback._pick(text, bold)
        if p and self.fallback and not self.covers(p, text):
            return self.fallback._pick(text, bold)
        return p, self.scale

    def path_for(self, text="", bold=False):
        return self._pick(text, bold)[0]

    def text(self, text, bold=False):
        """Swap punctuation this font lacks (middle dot, dashes, curly quotes...) for plain ASCII."""
        p = self.paths.get("bold" if bold else "regular") or ""
        if not p or not text or text.isascii():
            return text
        for ch, subs in SUBSTITUTES.items():
            if ch in text and not has_glyph(p, ch):
                rep = next((x for x in subs if all(has_glyph(p, c) for c in x if ord(c) > 126)), subs[-1])
                text = text.replace(ch, rep)
        return text

    def ellipsis(self, bold=False):
        p = self.paths.get("bold" if bold else "regular") or ""
        return "\u2026" if not p or has_glyph(p, "\u2026") else "..."

    def get(self, size, bold=False, text=""):
        p, sc = self._pick(text, bold)
        size = max(6, int(size * sc))
        key = (p, size)
        if key not in self._cache:
            try:
                self._cache[key] = ImageFont.truetype(p, size) if p else ImageFont.load_default(size)
            except Exception:
                self._cache[key] = ImageFont.load_default(size)
        return self._cache[key]


_fontsets = {}


def font_set(font_id, system):
    """Pillow fonts for a library font id. "system", "" or an unknown id give the system fonts."""
    f = fontlib.get(font_id)
    reg = fontlib.file_path(f) if f else ""
    if not reg:
        return system
    bold = fontlib.file_path(f, True) or reg
    key = (font_id, reg, bold, id(system))
    if key not in _fontsets:
        if len(_fontsets) > 64:
            _fontsets.clear()
        _fontsets[key] = Fonts({"regular": reg, "bold": bold, "cjk": "" if f.get("cjk") else system.paths.get("cjk", "")},
                               f.get("scale", 1.0), system, bool(f.get("cjk")), font_id)
    return _fontsets[key]


def text_w(draw, text, font):
    return draw.textlength(text, font=font)


def ellipsize(draw, text, font, maxw, ell="…"):
    if maxw <= 0:
        return ""
    if text_w(draw, text, font) <= maxw:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_w(draw, text[:mid].rstrip() + ell, font) <= maxw:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo else ""


def wrap(draw, text, font, maxw, max_lines=2, ell="…"):
    words, lines, cur = text.split(), [], ""
    if is_cjk(text):  # no spaces in CJK - wrap per character
        words, joiner = list(text), ""
    else:
        joiner = " "
    for w in words:
        trial = (cur + joiner + w) if cur else w
        if text_w(draw, trial, font) <= maxw:
            cur = trial
        else:
            lines.append(cur)
            cur = w
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    if len(lines) == max_lines and (len(" ".join(lines)) < len(text)):
        lines[-1] = ellipsize(draw, lines[-1] + ell, font, maxw, ell)
    return [l for l in lines if l]


def program_label(item):
    if not item:
        return "", ""
    if item.get("type") in ("Weather", "Block"):
        return item["title"], item.get("summary") or ""
    if item.get("type") == "YouTube":
        return item["title"], item.get("channel") or "YouTube"
    if item.get("type") == "Episode":
        se = ""
        if item.get("season") is not None and item.get("episode") is not None:
            se = f"S{item['season']}E{item['episode']}"
        sub = " · ".join(x for x in (se, item.get("episode_title")) if x)
        return item["title"], sub
    sub = " · ".join(str(x) for x in (item.get("year"), item.get("rating"), ", ".join(item.get("genres", [])[:2])) if x)
    return item["title"], sub


# ---------------------------------------------------------------- logos

PALETTE = [(230, 57, 70), (29, 120, 255), (255, 183, 3), (46, 196, 182), (155, 93, 229), (241, 91, 181),
           (0, 187, 249), (254, 127, 45)]


def default_logo(fonts, ch, size=400):
    """A simple generated bug: rounded badge with the channel number and name."""
    num, name = str(ch.get("number", "")), ch.get("name", "")
    color = PALETTE[int(hashlib.md5(ch["id"].encode()).hexdigest(), 16) % len(PALETTE)]
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, size - 8, size - 8), radius=size // 6, fill=color + (255,),
                        outline=(255, 255, 255, 255), width=size // 40)
    f = fonts.get(size * 0.42, True)
    tw = text_w(d, num, f)
    d.text(((size - tw) / 2, size * 0.12), num, font=f, fill="white")
    nf = fonts.get(size * 0.13, True, name)
    label = ellipsize(d, name.upper(), nf, size * 0.84)
    d.text(((size - text_w(d, label, nf)) / 2, size * 0.68), label, font=nf, fill="white")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def normalize_logo(data, dest: Path):
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGBA")
    img.thumbnail((800, 800))
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")
    return img.size


def image_size(path):
    with Image.open(path) as im:
        return im.size


# ---------------------------------------------------------------- slates

def _gradient(W, H, top, bottom):
    return themes.gradient(W, H, top, bottom)


def color_bars(W, H):
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    cols = [(192, 192, 192), (192, 192, 0), (0, 192, 192), (0, 192, 0), (192, 0, 192), (192, 0, 0), (0, 0, 192)]
    bw = W / 7
    for i, c in enumerate(cols):
        d.rectangle((i * bw, 0, (i + 1) * bw, H * 0.67), fill=c)
    low = [(0, 0, 192), (19, 19, 19), (192, 0, 192), (19, 19, 19), (0, 192, 192), (19, 19, 19), (192, 192, 192)]
    for i, c in enumerate(low):
        d.rectangle((i * bw, H * 0.67, (i + 1) * bw, H * 0.75), fill=c)
    d.rectangle((0, H * 0.75, W, H), fill=(16, 16, 16))
    return img


def _lum(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def readable(bg, *choices):
    """The choice with the most contrast against bg."""
    return max(choices, key=lambda c: abs(_lum(c) - _lum(bg)))


def _case(T, text):
    return text.upper() if T.upper else text


def panel(d, box, T, s, fill=None, outline=None, width=2, img=None):
    """Spotlight / slate panels drawn in the theme's cell style. With img, a glass theme frosts img itself (what's
    behind the panel shows through, blurred)."""
    x0, y0, x1, y1 = box
    if T.cell == "glass" and img is not None:
        themes.glass_panel(img, box, T, s)
        return
    if img is not None and T.shadow and T.cell not in ("chunky", "pixel"):
        themes.soft_shadow(img, box, T, s)
    _panel(d, box, T, s, fill, outline, width)
    target = getattr(d, "_image", None)
    if target is not None and target.mode == "RGBA" and T.finish in ("sheen", "foil") and T.cell not in ("pixel", "chunky"):
        r = int(max(T.radius, 8 if T.radius else 0) * s)
        w, h = int(x1 - x0) + 1, int(y1 - y0) + 1
        m = Image.new("L", (max(1, w), max(1, h)), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255) if r else \
            ImageDraw.Draw(m).rectangle((0, 0, w - 1, h - 1), fill=255)
        fill_c = fill or T.c["spot_bg"]
        themes.sheen(target, box, T, s, tuple(fill_c[:3]), 0.7 if T.finish == "sheen" else 0.5, mask=m)
        if T.finish == "foil":            # a metallic rim
            _foil_rim(target, box, T, s, r)


def _foil_rim(img, box, T, s, r):
    x0, y0, x1, y1 = (int(v) for v in box)
    w, h = x1 - x0 + 1, y1 - y0 + 1
    acc = T.c["accent"]
    g = themes.gradient(w, h, themes.mix(acc, (255, 255, 255), 0.55), themes.mix(acc, (0, 0, 0), 0.3)).convert("RGBA")
    m = Image.new("L", (w, h), 0)
    lw = max(2, int(2.5 * s))
    if r:
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, outline=255, width=lw)
    else:
        ImageDraw.Draw(m).rectangle((0, 0, w - 1, h - 1), outline=255, width=lw)
    g.putalpha(m)
    img.alpha_composite(g, (x0, y0))


def _panel(d, box, T, s, fill=None, outline=None, width=2):
    x0, y0, x1, y1 = box
    fill = fill or T.c["spot_bg"]
    outline = outline or T.c["spot_border"]
    r = int(max(T.radius, 8 if T.radius else 0) * s)
    st = T.cell
    if st == "metal":
        themes.metal_frame(d, box, fill, T.c["cell_border"], s, thick=3)
    elif st == "chunky":
        off = int(7 * s)
        d.rounded_rectangle((x0 + off, y0 + off, x1 + off, y1 + off), radius=r, fill=T.c["cell_border"])
        d.rounded_rectangle(box, radius=r, fill=fill, outline=T.c["cell_border"], width=max(2, int(3 * s)))
    elif st == "deco":
        d.rectangle(box, fill=fill, outline=outline, width=max(1, int(2 * s)))
        k = int(7 * s)
        d.rectangle((x0 + k, y0 + k, x1 - k, y1 - k), outline=outline, width=1)
    elif st == "pixel":
        p = max(3, int(5 * s))
        d.rectangle((x0 + p, y0, x1 - p, y1), fill=outline)
        d.rectangle((x0, y0 + p, x1, y1 - p), fill=outline)
        d.rectangle((x0 + p, y0 + p, x1 - p, y1 - p), fill=fill)
    elif st == "cut":
        c = 22 * s
        d.polygon([(x0 + c, y0), (x1, y0), (x1, y1 - c), (x1 - c, y1), (x0, y1), (x0, y0 + c)], fill=fill, outline=outline)
        d.line((x0 + c, y0, x0 + c + 120 * s, y0), fill=outline, width=max(2, int(3 * s)))
    elif st in ("bevel", "outline") or not r:
        d.rectangle(box, fill=fill, outline=outline, width=max(1, int(width * s)))
    else:
        d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=max(1, int(width * s)))


class _Text:
    """Draws text on its own layer so themes with glow can light it up in one blur pass."""

    def __init__(self, size, T, s):
        self.layer = Image.new("RGBA", size, (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.layer)
        self.T, self.s = T, s

    def onto(self, img, at=(0, 0)):
        lay = themes.text_glow(self.layer, self.s) if self.T.glow else self.layer
        img.alpha_composite(lay, at)


def render_slate(fonts, out_dir: Path, W, H, kind, ch, next_entry=None, logo_path=None, theme=None, dfonts=None):
    """kind: upnext | nocontent | error. Returns a PNG path (cached by content)."""
    T = theme or themes.get(themes.DEFAULT_THEME)
    D = dfonts or fonts
    title, sub = program_label(next_entry["i"]) if next_entry and next_entry.get("i") else ("", "")
    when = fmt_time(next_entry["s"], ch.get("clock", {}).get("format", "12h")) if next_entry else ""
    key = hashlib.md5(repr((kind, W, H, ch.get("name"), ch.get("number"), title, sub, when,
                            str(logo_path), "brand5", branding.version(), T.key, fonts.id, D.id)).encode()).hexdigest()[:16]
    path = out_dir / f"slate-{key}.png"
    if path.exists():
        return path
    s = H / 720
    ell = fonts.ellipsis(True)
    if kind == "error":
        img = color_bars(W, H).convert("RGBA")
        d = ImageDraw.Draw(img)
        msg = "PLEASE STAND BY"
        f = D.get(54 * s, True, msg)
        tw = text_w(d, msg, f)
        d.rectangle(((W - tw) / 2 - 30 * s, H * 0.32, (W + tw) / 2 + 30 * s, H * 0.32 + 90 * s), fill=(0, 0, 0))
        d.text((W / 2, H * 0.32 + 45 * s), msg, font=f, fill="white", anchor="mm")
        f2 = fonts.get(24 * s)
        m2 = "We are experiencing technical difficulties"
        d.text(((W - text_w(d, m2, f2)) / 2, H * 0.80), m2, font=f2, fill=(220, 220, 220))
    else:
        c = T.c
        img = themes.background(T, W, H, s, "slate")
        d = ImageDraw.Draw(img)
        pbox = [46 * s, 250 * s, W * 0.74, 640 * s]
        tx = _Text(img.size, T, s)
        td = tx.d
        if logo_path and Path(logo_path).exists():
            lg = Image.open(logo_path).convert("RGBA")
            lg.thumbnail((int(260 * s), int(160 * s)))
            img.alpha_composite(lg, (int(70 * s), int(60 * s)))
        else:
            label = fonts.text(f"{ch.get('number', '')}  {ch.get('name', '')}", True)
            cf = D.get(40 * s, True, label)
            plate = readable(c["head1"], c["accent"], c["text"])
            td.text((70 * s, 70 * s), label, font=cf, fill=plate)
        x, maxw = 80 * s, pbox[2] - 120 * s
        txt, mut, acc = c["text"], c["muted"], c["accent"]
        if kind == "nocontent":
            msg = _case(T, "Programming will resume shortly")
            f = D.get(46 * s, True, msg)
            y = 300 * s
            for line in wrap(td, msg, f, maxw, 2, ell):
                td.text((x, y), line, font=f, fill=txt)
                y += 62 * s
            f2 = fonts.get(24 * s)
            for line in wrap(td, "This channel has no playable media yet. Add sources in the admin page.", f2, maxw, 2, ell):
                td.text((x, y + 14 * s), line, font=f2, fill=mut)
                y += 34 * s
        else:
            label_f = D.get(34 * s, True, "UP NEXT")
            td.text((x, 282 * s), "UP NEXT", font=label_f, fill=acc)
            td.rectangle((x, 330 * s, x + 180 * s, 336 * s), fill=acc)
            ttl = _case(T, fonts.text(title or "Stay tuned", True))
            tf = fonts.get(66 * s, True, ttl)
            y = 352 * s
            for line in wrap(td, ttl, tf, maxw, 2, ell):
                td.text((x, y), line, font=tf, fill=txt)
                y += 78 * s
            if sub:
                sub = fonts.text(sub)
                sf = fonts.get(30 * s, False, sub)
                td.text((x, y + 6 * s), ellipsize(td, sub, sf, maxw, ell), font=sf, fill=mut)
                y += 46 * s
            if when:
                wl = f"Starting at {when}"
                wf = fonts.get(34 * s, True, wl)
                td.text((x, y + 18 * s), _case(T, wl), font=wf, fill=txt)
                y += 60 * s
        # a panel behind the words keeps them readable over busy decorations
        pbox[3] = min(H - 40 * s, y + 44 * s)
        veil = Image.new("RGBA", img.size, (0, 0, 0, 0))
        panel(ImageDraw.Draw(veil), tuple(pbox), T, s, fill=c["spot_bg"] + (232,), outline=c["spot_border"] + (255,),
              img=img if img.mode == "RGBA" else None)
        img.alpha_composite(veil)
        tx.onto(img)
    tint = T.c.get("brand") if kind != "error" and isinstance(T.c.get("brand"), tuple) else None
    mark = brand_image("orbital-b.png", 150 * s, 76 * s, 0.55 if not tint else 0.8, tint)
    if mark is not None:              # station bug in the corner of every slate
        img = img.convert("RGBA")
        img.alpha_composite(mark, (int(W - mark.width - 40 * s), int(H - mark.height - 32 * s)))
    out_dir.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "PNG")
    return path


# ---------------------------------------------------------------- guide channel

class ImageCache:
    """Downloads Jellyfin artwork in the background so the guide never blocks on the network."""

    def __init__(self, folder: Path, fetch):
        self.folder = folder
        self.fetch = fetch
        self.pending = set()
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.lock = threading.Lock()
        self.mem = {}

    def get(self, item_id, max_h, wide=False):
        if not item_id:
            return None
        key = (item_id, max_h, wide)
        if key in self.mem:
            return self.mem[key]
        p = self.folder / f"{fs_name(item_id)}-{max_h}{'-w' if wide else ''}.jpg"
        if p.exists():
            try:
                im = Image.open(p).convert("RGB")
                self.mem[key] = im
                if len(self.mem) > 64:
                    self.mem.pop(next(iter(self.mem)))
                return im
            except Exception:
                return None
        with self.lock:
            if key not in self.pending:
                self.pending.add(key)
                self.pool.submit(self._download, item_id, max_h, p, key, wide)
        return None

    def _download(self, item_id, max_h, p, key, wide=False):
        try:
            data = self.fetch(item_id, max_h, wide) if wide else self.fetch(item_id, max_h)
            if data:
                Image.open(io.BytesIO(data)).convert("RGB").save(p, "JPEG", quality=88)
        except Exception as e:
            log.debug("image fetch failed for %s: %s", item_id, e)
            try:
                Image.new("RGB", (2, 3), (8, 18, 56)).save(p, "JPEG")
            except Exception:
                pass
        finally:
            with self.lock:
                self.pending.discard(key)


def _arrow(d, x, ymid, size, left, color):
    if left:
        d.polygon([(x, ymid), (x + size, ymid - size * 0.7), (x + size, ymid + size * 0.7)], fill=color)
    else:
        d.polygon([(x + size, ymid), (x, ymid - size * 0.7), (x, ymid + size * 0.7)], fill=color)


# Guide channel header layout (the channel's "guide_header" setting). Offsets are pixels at 720p.
_HL_CHOICES = {"align": ("left", "center", "right"), "date": ("long", "short", "numeric", "none"),
               "spot_art": ("wide", "poster", "none"), "art_side": ("right", "left"), "spot_label": ("pill", "text")}
_HL_RANGES = {"split": (20, 60), "gap": (0, 300), "clock_size": (50, 200), "date_size": (50, 200), "spot_seconds": (3, 60),
              "spot_margin": (0, 60)}
# room the theme's header decoration takes at the top (title bars), at 720p
DECO_TOP = {"titlebar": 26, "hillside": 30, "glassdesk": 30}


def guide_header(opts):
    """A channel's guide_header setting, cleaned up: missing or odd values take the defaults."""
    out = dict(GUIDE_HEADER_DEFAULT)
    for k, v in (opts or {}).items():
        if k not in out:
            continue
        d = GUIDE_HEADER_DEFAULT[k]
        if k in _HL_CHOICES:
            out[k] = v if v in _HL_CHOICES[k] else d
        elif isinstance(d, bool):
            out[k] = bool(v)
        else:
            lo, hi = _HL_RANGES.get(k, (-200, 200))
            try:
                out[k] = max(lo, min(hi, int(float(v))))
            except (TypeError, ValueError):
                out[k] = d
    return out


def _text_box(td, text, font, descend=False):
    """(width, top, bottom) of text drawn with anchor "ls": top is the height of capitals/digits above the
    baseline, so a clock doesn't hop about as its digits change; bottom includes descenders only if asked."""
    top = font.getbbox("H0", anchor="ls")[1]
    bottom = font.getbbox("gy", anchor="ls")[3] if descend else 0
    return td.textlength(text, font=font), -top, bottom


def _cover(img, w, h):
    """Scale and crop an image to fill w x h exactly."""
    w, h = max(1, int(w)), max(1, int(h))
    k = max(w / img.width, h / img.height)
    im = img.resize((max(w, int(img.width * k + 0.5)), max(h, int(img.height * k + 0.5))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 3          # keep a bit more of the top (faces, skylines)
    return im.crop((x, y, x + w, y + h))


def _rounded(img, r):
    if r <= 0:
        return img.convert("RGBA")
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=int(r), fill=255)
    out = img.convert("RGBA")
    out.putalpha(m)
    return out


def _glow(img, box, r, color, s, strength=170):
    """A soft halo of color around a box (glowing badges and bars)."""
    x0, y0, x1, y1 = box
    m = int(16 * s)
    W, H = img.size
    gx0, gy0, gx1, gy1 = max(0, int(x0) - m), max(0, int(y0) - m), min(W, int(x1) + m), min(H, int(y1) + m)
    if gx1 <= gx0 or gy1 <= gy0:
        return
    g = Image.new("RGBA", (gx1 - gx0, gy1 - gy0), (0, 0, 0, 0))
    ImageDraw.Draw(g).rounded_rectangle((x0 - gx0, y0 - gy0, x1 - gx0, y1 - gy0), radius=int(r), fill=tuple(color) + (strength,))
    img.alpha_composite(g.filter(ImageFilter.GaussianBlur(7 * s)), (gx0, gy0))


class GuideRenderer:
    """Builds guide frames: a static header (clock, spotlight) above smoothly scrolling channel rows."""

    WINDOW_MIN = 90

    def __init__(self, fonts, images, W, H, station, clock_fmt="12h", theme=None, dfonts=None, header=None, layout=None):
        self.fonts, self.images = fonts, images
        self.header = header or {"mode": "station"}
        self.L = guide_header(layout)
        self._trim = (None, None)
        self.dfonts = dfonts or fonts
        self.T = theme or themes.get(themes.DEFAULT_THEME)
        self.W, self.H = W, H
        self.s = s = H / 720
        self.station = station
        self.clock_fmt = clock_fmt
        self.head_h = self._even(340 * s)
        self.timebar_h = self._even(40 * s)
        self.top_h = self.head_h - self.timebar_h
        self.row_h = self._even(66 * s)
        self.chan_w = int(250 * s)
        self.body_view = H - self.head_h
        self._body = None
        self._body_key = None
        self._bg = None
        self.spot_idx = 0
        self.spot_switch = 0

    @staticmethod
    def _even(v):
        return int(v) // 2 * 2

    def layout(self, n_rows):
        rows_h = max(1, n_rows) * self.row_h
        scroll = rows_h > self.body_view
        canvas_h = self.head_h + (rows_h * 2 if scroll else self.body_view)
        return {"rows_h": rows_h, "scroll": scroll, "canvas_h": self._even(canvas_h + 1)}

    # rows = [(channel, logo_path, [entries])]
    def _render_rows(self, rows, now, logos):
        s, W, T, F, D = self.s, self.W, self.T, self.fonts, self.dfonts
        c = T.c
        ell = F.ellipsis(True)
        win0 = now - ((now + time.localtime(now).tm_gmtoff) % 1800)
        win1 = win0 + self.WINDOW_MIN * 60
        grid_w = W - self.chan_w
        px = grid_w / (win1 - win0)
        g = max(2, int(T.gap * s))
        img = Image.new("RGBA", (W, max(1, len(rows)) * self.row_h), c["bg"] + (255,))
        d = ImageDraw.Draw(img)
        tx = _Text(img.size, T, s)
        td = tx.d
        for r, (ch, logo, entries) in enumerate(rows):
            y0 = r * self.row_h + g // 2
            y1 = y0 + self.row_h - g
            themes.draw_cell(img, d, (g // 2, y0, self.chan_w - g, y1), c["chan"], T, s)
            num = str(ch.get("number", ""))
            nf = D.get(30 * s, True, num)
            td.text((14 * s, (y0 + y1) / 2), num, font=nf, fill=c["num"], anchor="lm")
            x_name = 14 * s + text_w(td, num, nf) + 12 * s
            if logo is not None:
                lg = logo.copy()
                lg.thumbnail((int(56 * s), int(self.row_h - 18 * s)))
                img.alpha_composite(lg, (int(x_name), int((y0 + y1 - lg.size[1]) / 2)))
                x_name += lg.size[0] + 10 * s
            name = F.text(ch["name"], True)
            name_f = F.get(21 * s, True, name)
            td.text((x_name, (y0 + y1) / 2), ellipsize(td, _case(T, name), name_f, self.chan_w - x_name - 10 * s, ell),
                    font=name_f, fill=c["chan_text"], anchor="lm")
            # merge consecutive non-program entries into "station break" cells
            cells = []
            for e in entries:
                if e["k"] != "program" and cells and cells[-1]["k"] != "program":
                    cells[-1] = dict(cells[-1], d=e["s"] + e["d"] - cells[-1]["s"])
                else:
                    cells.append(e)
            if not cells:
                cells = [{"s": win0, "d": win1 - win0, "k": "slate", "i": None}]
            for i, e in enumerate(cells):
                a, b = max(e["s"], win0), min(e["s"] + e["d"], win1)
                if b <= a:
                    continue
                x0 = self.chan_w + (a - win0) * px
                x1 = self.chan_w + (b - win0) * px - g
                if x1 - x0 < 2:
                    continue
                prog = e["k"] == "program"
                fill = T.cell_fill(i, e.get("i")) if prog else c["filler"]
                current = prog and e["s"] <= now < e["s"] + e["d"]
                themes.draw_cell(img, d, (x0, y0, x1, y1), fill, T, s, current)
                if x1 - x0 < 28 * s:
                    continue
                if prog:
                    title, sub = program_label(e["i"])
                else:
                    title, sub = ("Station Break" if e.get("msg") != "nocontent" else "No programming"), ""
                title = _case(T, F.text(title, True))
                ink = readable(fill, c["cell_text"], (255, 255, 255), (20, 20, 30)) if T.genre_colors else c["cell_text"]
                sub_ink = themes.mix(ink, fill, 0.32)
                tx0 = x0 + 10 * s
                maxw = x1 - x0 - 20 * s
                aw = 10 * s
                if e["s"] < win0 - 1:      # continues from earlier
                    _arrow(td, tx0, y0 + 20 * s, aw, True, sub_ink)
                    tx0 += aw + 6 * s
                    maxw -= aw + 6 * s
                if e["s"] + e["d"] > win1 + 1:
                    _arrow(td, x1 - 10 * s - aw, y0 + 20 * s, aw, False, sub_ink)
                    maxw -= aw + 6 * s
                tf = F.get(21 * s, True, title)
                tt = ellipsize(td, title, tf, maxw, ell)
                if sub and self.row_h >= 56 * s:
                    td.text((tx0, y0 + 6 * s), tt, font=tf, fill=ink)
                    sub = F.text(sub)
                    sf = F.get(16 * s, False, sub)
                    td.text((x0 + 10 * s, y0 + 34 * s), ellipsize(td, sub, sf, x1 - x0 - 20 * s, ell), font=sf, fill=sub_ink)
                else:
                    td.text((tx0, (y0 + y1) / 2), tt, font=tf, fill=ink, anchor="lm")
        tx.onto(img)
        if T.body == "scanlines":
            themes.scanlines(img, s, 46)
        # "now" marker
        xn = self.chan_w + (now - win0) * px
        ImageDraw.Draw(img).line((xn, 0, xn, img.size[1]), fill=c["now"], width=max(2, int(2 * s)))
        return img.convert("RGB"), win0

    def _header_bg(self):
        if self._bg is None:
            L = self.L                  # where the gap between the clock and the Now On box is
            gx = (L["split"] / 100 * self.W + 13 * self.s) / self.W
            self._bg = themes.background(self.T, self.W, self.top_h, self.s, "header",
                                         (1 - gx) if L["swap"] else gx)
        return self._bg

    def frame(self, rows, now, logos, spotlights):
        """Returns (raw RGB bytes, canvas height, layout)."""
        s, W, T, F, D = self.s, self.W, self.T, self.fonts, self.dfonts
        c = T.c
        lay = self.layout(len(rows))
        body_key = (int(now // 60), len(rows), tuple(r[0]["id"] for r in rows))
        if body_key != self._body_key:
            self._body, self._win0 = self._render_rows(rows, now, logos)
            self._body_key = body_key
        canvas = Image.new("RGB", (W, lay["canvas_h"]), c["bg"])
        # ---- header
        head = self._header_bg().copy()
        d = ImageDraw.Draw(head)
        tx = _Text(head.size, T, s)
        td = tx.d
        dt = datetime.fromtimestamp(now)
        clock = fmt_time(now, self.clock_fmt)
        date = dt.strftime("%A, %B ") + str(dt.day)
        brand = c.get("brand")
        hmode = self.header.get("mode", "station")
        L = self.L
        top_pad = max(L["spot_margin"], DECO_TOP.get(T.deco, 0) + 10) * s
        bot_pad = max(L["spot_margin"], 18) * s
        if brand == "text" and hmode not in ("channel", "custom", "none"):     # teletext: page header line + double-height station name
            cf = D.get(70 * s, True, clock)
            short = branding.short()
            line = f"P100  {short.upper()[:18]}  100  {dt.strftime('%a %d %b')}  {dt.strftime('%H:%M:%S')}"
            td.text((30 * s, 12 * s), line, font=F.get(26 * s, False, line), fill=c["text"])
            big = F.get(44 * s, True, short)
            bw = int(text_w(td, short.upper(), big)) + 4
            tmp = Image.new("RGBA", (bw, int(50 * s)), (0, 0, 0, 0))
            ImageDraw.Draw(tmp).text((0, 0), short.upper(), font=big, fill=c["accent"])
            tmp = tmp.resize((bw, int(92 * s)), Image.NEAREST)
            head.alpha_composite(tmp, (int(30 * s), int(40 * s)))
            td.text((40 * s, 132 * s), clock, font=cf, fill=c["text"])
            td.text((44 * s, 216 * s), _case(T, date), font=F.get(26 * s, False, date), fill=c["muted"])
            box = (520 * s, top_pad, W - 24 * s, self.top_h - bot_pad)
        else:
            col, box = self._columns(top_pad, bot_pad)
            self._brand_block(head, td, dt, clock, col)
            if L["divider"] and box:
                dx = col[2] if not L["swap"] else col[0]
                line_c = themes.mix(c["text"], c["head2"], 0.72)
                d.line((dx, col[1] + 14 * s, dx, col[3] - 14 * s), fill=line_c, width=max(1, int(1.5 * s)))
        if box:
            self._spotlight(head, d, td, now, spotlights, box)
        tx.onto(head)
        canvas.paste(head.convert("RGB"), (0, 0))
        # ---- time bar
        cd = ImageDraw.Draw(canvas)
        y = self.top_h
        tb = c["timebar"]
        if T.finish in ("sheen", "foil", "glass"):   # a lit bar: lighter at the top, a lit edge above and below
            canvas.paste(themes.lit_bar(T, W, self.timebar_h), (0, y))
            edge = c["accent"] if T.finish == "foil" else c["accent2"]
            cd.line((0, y, W, y), fill=themes.mix(edge, (255, 255, 255), 0.5), width=max(1, int(s)))
            cd.line((0, y + self.timebar_h - 1, W, y + self.timebar_h - 1), fill=themes.mix(edge, tb, 0.3), width=max(1, int(s)))
        else:
            cd.rectangle((0, y, W, y + self.timebar_h), fill=tb)
        tf = F.get(20 * s, True)
        lab = readable(tb, c["accent"], c["timebar_text"])
        cd.text((14 * s, y + self.timebar_h / 2), _case(T, dt.strftime("%a %b ") + str(dt.day)), font=tf, fill=lab,
                anchor="lm")
        grid_w = W - self.chan_w
        tick = themes.mix(c["timebar_text"], tb, 0.5)
        for i in range(self.WINDOW_MIN // 30):
            x = self.chan_w + i * grid_w / (self.WINDOW_MIN // 30)
            cd.line((x, y + 6 * s, x, y + self.timebar_h - 6 * s), fill=tick, width=max(1, int(s)))
            cd.text((x + 10 * s, y + self.timebar_h / 2), _case(T, fmt_time(self._win0 + i * 1800, self.clock_fmt)),
                    font=tf, fill=c["timebar_text"], anchor="lm")
        # ---- body
        canvas.paste(self._body, (0, self.head_h))
        if lay["scroll"]:
            canvas.paste(self._body, (0, self.head_h + lay["rows_h"]))
        return canvas.tobytes(), lay["canvas_h"], lay

    def _columns(self, top_pad, bot_pad):
        """(logo/clock column box, Now On box or None). The column's inner edge is where the divider goes."""
        s, W, L = self.s, self.W, self.L
        y0, y1 = top_pad, self.top_h - bot_pad
        if not L["spot"]:
            return (0, y0, W, y1), None
        cw = W * L["split"] / 100
        gut, m = 26 * s, L["spot_margin"] * s
        dx, dy = L["spot_x"] * s, L["spot_y"] * s
        if L["swap"]:
            col = (W - cw, y0, W, y1)
            box = (m + dx, y0 + dy, W - cw - gut + dx, y1 + dy)
        else:
            col = (0, y0, cw, y1)
            box = (cw + gut + dx, y0 + dy, W - m + dx, y1 + dy)
        return col, box

    def _mark(self, max_w, max_h):
        """The corner artwork with its transparent edges trimmed (so it lines up with the clock), fitted to a box."""
        s, c = self.s, self.T.c
        brand = c.get("brand")
        tint = brand if isinstance(brand, tuple) else None
        mark = corner_logo(self.header, "barnes-wordmark.png", (330 * s, 112 * s), (330 * s, 112 * s), tint, tint or c["text"])
        if mark is None:
            return None
        if self._trim[0] is not mark:
            bb = mark.getchannel("A").getbbox() if mark.mode == "RGBA" else None
            self._trim = (mark, mark.crop(bb) if bb else mark)
        m = self._trim[1]
        if m.width > max_w or m.height > max_h:
            m = m.copy()
            m.thumbnail((max(1, int(max_w)), max(1, int(max_h))), Image.LANCZOS)
        return m

    def _brand_block(self, head, td, dt, clock, col):
        """The station logo (or name), the clock and the date, measured by their actual ink and placed as one block:
        centred in the column (or left / right), then nudged by the user's offsets."""
        s, T, F, D, L = self.s, self.T, self.fonts, self.dfonts, self.L
        c = T.c
        hmode = self.header.get("mode", "station")
        x0, y0, x1, y1 = col
        pad = 30 * s
        avail_w, avail_h = x1 - x0 - 2 * pad, y1 - y0
        g = L["gap"] / 100
        items = []                       # [kind, width, height, payload, (dx, dy)]
        # clock and date first: the logo gets whatever height is left
        if L["clock"]:
            cf = D.get(70 * s * L["clock_size"] / 100, True, clock)
            w, top, bot = _text_box(td, clock, cf)
            if w > avail_w:              # a very long clock (seconds, big size): shrink to fit the column
                cf = D.get(cf.size * avail_w / w, True, clock)
                w, top, bot = _text_box(td, clock, cf)
            items.append(["text", w, top + bot, (clock, cf, c["text"], top), (L["clock_x"], L["clock_y"])])
        dmode = L["date"]
        if dmode != "none":
            date = {"long": dt.strftime("%A, %B ") + str(dt.day), "short": dt.strftime("%a, %b ") + str(dt.day),
                    "numeric": dt.strftime("%x")}[dmode]
            date = _case(T, date)
            df = F.get(26 * s * L["date_size"] / 100, False, date)
            w, top, bot = _text_box(td, date, df, descend=True)
            if w > avail_w:
                df = F.get(df.size * avail_w / w, False, date)
                w, top, bot = _text_box(td, date, df, descend=True)
            items.append(["text", w, top + bot, (date, df, c["muted"], top), (L["date_x"], L["date_y"])])
        rest = sum(it[2] for it in items) + 12 * s * g * max(0, len(items) - 1)
        logo = None
        if hmode == "name" or (hmode == "station" and self._mark(1, 1) is None):
            st = D.text(branding.short(), True) if hmode == "name" else F.text(self.station.upper(), True)
            k = (self.header.get("size") or 100) / 100
            sz = (46 if hmode == "name" else 30) * s * k
            nf = D.get(sz, True, st)
            st = _case(T, st)
            while text_w(td, st, nf) > avail_w and sz > 16 * s:
                sz *= 0.9
                nf = D.get(sz, True, st)
            w, top, bot = _text_box(td, st, nf, descend=True)
            logo = ["text", w, top + bot, (st, nf, c["accent"], top), (L["logo_x"], L["logo_y"])]
        elif hmode != "none":
            room = avail_h - rest - (16 * s * g if items else 0)
            m = self._mark(avail_w, max(24 * s, min(150 * s, room)))
            if m is not None:
                logo = ["image", m.width, m.height, m, (L["logo_x"], L["logo_y"])]
        if logo:
            items.insert(0, logo)
        if not items:
            return
        def gap_after(i):            # a little more air under the logo than between the clock and the date
            return (16 if i == 0 and logo else 12) * s * g

        total = sum(it[2] for it in items) + sum(gap_after(i) for i in range(len(items) - 1))
        y = y0 + (avail_h - total) / 2 + L["block_y"] * s
        for i, (kind, w, h, payload, (ox, oy)) in enumerate(items):
            if L["align"] == "left":
                x = x0 + pad
            elif L["align"] == "right":
                x = x1 - pad - w
            else:
                x = x0 + (x1 - x0 - w) / 2
            x += (L["block_x"] + ox) * s
            yy = y + oy * s
            if kind == "image":
                head.alpha_composite(payload, (int(x), int(yy)))
            else:
                text, font, fill, top = payload
                td.text((x, yy + top), text, font=font, fill=fill, anchor="ls")
            y += h + (gap_after(i) if i < len(items) - 1 else 0)

    def _spotlight(self, head, d, td, now, spots, box):
        s, T, F, D, L = self.s, self.T, self.fonts, self.dfonts, self.L
        c = T.c
        ell = F.ellipsis(True)
        x0, y0, x1, y1 = box
        if x1 - x0 < 120 * s or y1 - y0 < 80 * s:
            return
        panel(d, (x0, y0, x1, y1), T, s, img=head)
        pad = 22 * s
        neon = T.cell == "glass" or T.glow            # glowing badge and progress bar
        shine = T.finish in ("sheen", "foil", "glass")  # a glassy highlight on them
        if not spots:
            td.text((x0 + pad, y0 + pad), _case(T, "Welcome!"), font=D.get(40 * s, True), fill=c["text"])
            return
        if now >= self.spot_switch:
            self.spot_idx = (self.spot_idx + 1) % len(spots)
            self.spot_switch = now + L["spot_seconds"]
        ch, e = spots[self.spot_idx % len(spots)]
        item = e.get("i") or {}
        tx0, tx1 = x0 + pad, x1 - pad
        inner_h = y1 - y0 - 2 * pad
        # ---- the picture
        if item and L["spot_art"] != "none":
            wide = L["spot_art"] == "wide"
            src = self.images.get(item.get("image_id"), int(360 * s), wide=wide) if wide else \
                self.images.get(item.get("image_id"), int(240 * s))
            if src is not None and src.size[0] > 4:
                aspect = src.width / src.height
                if wide and aspect >= 1.25:
                    ah = inner_h
                    aw = min(ah * 16 / 9, (x1 - x0) * 0.46)
                    art = _cover(src, aw, ah)
                else:                                   # a poster (or no wide picture): its own shape, full height
                    ah = inner_h
                    aw = min(ah * aspect, (x1 - x0) * 0.3)
                    art = _cover(src, aw, ah)
                r = int(max(T.radius, 8) * s) if T.radius else 0
                art = _rounded(art, r)
                ax = x1 - pad - art.width if L["art_side"] == "right" else x0 + pad
                ay = y0 + (y1 - y0 - art.height) / 2
                head.alpha_composite(art, (int(ax), int(ay)))
                if L["art_side"] == "right":
                    tx1 = ax - pad
                else:
                    tx0 = ax + art.width + pad
        maxw = tx1 - tx0
        if maxw < 60 * s:
            return
        # ---- what's on: badge, title, episode, times, progress
        y = y0 + pad
        lab = F.text(f"NOW ON {ch['number']} · {ch['name'].upper()}", True)
        if L["spot_label"] == "pill":
            lf = F.get(19 * s, True, lab)
            ph, px_ = 34 * s, 14 * s
            lab = ellipsize(td, lab, lf, maxw - 2 * px_, ell)
            pw = text_w(td, lab, lf) + 2 * px_
            pr = int(ph / 2) if T.radius else 0
            ink = readable(c["accent"], c["on_accent"], (255, 255, 255), (20, 20, 30))
            if neon:
                _glow(head, (tx0, y, tx0 + pw, y + ph), pr, c["accent"], s)
            d.rounded_rectangle((tx0, y, tx0 + pw, y + ph), radius=pr, fill=c["accent"])
            if shine:                      # a glassy highlight on the badge
                d.rounded_rectangle((tx0 + 3 * s, y + 2 * s, tx0 + pw - 3 * s, y + ph * 0.48), radius=max(1, pr - 3),
                                    fill=themes.mix(c["accent"], (255, 255, 255), 0.35))
            w, top, bot = _text_box(td, lab, lf)
            td.text((tx0 + px_, y + (ph + top) / 2), lab, font=lf, fill=ink, anchor="ls")
            y += ph + 12 * s
        else:
            lf = F.get(20 * s, True, lab)
            td.text((tx0, y), ellipsize(td, lab, lf, maxw, ell), font=lf, fill=c["accent"])
            y += 32 * s
        bar_y = y1 - pad - 8 * s if L["spot_progress"] else y1 - pad
        title, sub = program_label(item)
        title = _case(T, F.text(title, True))
        tf = F.get(40 * s, True, title)
        fmt = self.clock_fmt
        tl = F.text(f"{fmt_time(e['s'], fmt)} – {fmt_time(e['s'] + e['d'], fmt)}")
        below = (30 * s if sub else 0) + 30 * s + (14 * s if L["spot_progress"] else 0)
        lines = 2 if y + 2 * 46 * s + below <= bar_y + 8 * s else 1
        for line in wrap(td, title, tf, maxw, lines, ell):
            td.text((tx0, y), line, font=tf, fill=c["text"])
            y += 46 * s
        if sub:
            sub = F.text(sub)
            sf = F.get(22 * s, False, sub)
            td.text((tx0, y), ellipsize(td, sub, sf, maxw, ell), font=sf, fill=c["muted"])
            y += 30 * s
        td.text((tx0, y + 2 * s), tl, font=F.get(21 * s, False, tl), fill=c["muted"])
        if L["spot_progress"]:
            frac = min(1, max(0, (now - e["s"]) / max(1, e["d"])))
            rr = int(4 * s) if T.radius else 0
            d.rounded_rectangle((tx0, bar_y, tx1, bar_y + 8 * s), radius=rr, fill=c["track"])
            if frac > 0.01:
                fx = tx0 + (tx1 - tx0) * frac
                if neon:
                    _glow(head, (tx0, bar_y, fx, bar_y + 8 * s), rr, c["accent"], s)
                d.rounded_rectangle((tx0, bar_y, fx, bar_y + 8 * s), radius=rr, fill=c["accent"])
                if shine and fx - tx0 > 4 * s:
                    d.rounded_rectangle((tx0 + 1, bar_y + 1, fx - 1, bar_y + 3.5 * s), radius=rr,
                                        fill=themes.mix(c["accent"], (255, 255, 255), 0.4))


# ---------------------------------------------------------------- text bumpers (white-on-black cards)

VAR_RE = re.compile(r"\{(\w+)\}")
BUMPER_SIZES = {"small": 0.05, "medium": 0.066, "large": 0.09, "huge": 0.13}
_last_cleanup = [0.0]


def bumper_vars(ctx, ch, station, now=None, clock_fmt="12h", weather=None):
    now = now or time.time()
    ctx = ctx or {}
    nxt = ctx.get("next_start")
    out = {"show": ctx.get("show", ""), "episode": ctx.get("episode", ""), "next": ctx.get("next", ""),
           "next_time": fmt_time(nxt, clock_fmt) if nxt else "", "channel": ch.get("name", ""),
           "number": str(ch.get("number", "")), "station": station or "", "time": fmt_time(now, clock_fmt),
           "day": datetime.fromtimestamp(now).strftime("%A")}
    out.update(weather or {})
    return out


def bumper_needs_weather(b):
    """True if a bumper only makes sense with live weather (a weather condition, or {temp}-style words)."""
    from .config import BUMPER_WEATHER_VARS, BUMPER_WEATHER_WHEN
    if b.get("when") in BUMPER_WEATHER_WHEN:
        return True
    texts = [c.get("text", "") for c in b.get("cards") or []] + [(b.get("style") or {}).get("tag", "")]
    return any(m.group(1).lower() in BUMPER_WEATHER_VARS for t in texts for m in VAR_RE.finditer(t or ""))


def bumper_time_ok(b, t):
    """Time-of-day conditions, checked against when the bumper will air."""
    when = b.get("when") or ""
    d = datetime.fromtimestamp(t or time.time())
    h = d.hour
    return {"late_night": h >= 23 or h < 5, "morning": 5 <= h < 11, "daytime": 11 <= h < 17,
            "evening": 17 <= h < 23, "weekend": d.weekday() >= 5}.get(when, True)


def bumper_weather_ok(b, values, tags):
    """Weather conditions, checked when the bumper is about to air."""
    from .config import BUMPER_WEATHER_WHEN
    if not bumper_needs_weather(b):
        return True
    if not values:
        return False
    if b.get("when") in BUMPER_WEATHER_WHEN and b["when"] not in tags:
        return False
    texts = [c.get("text", "") for c in b.get("cards") or []]
    return all(values.get(m.group(1).lower(), "x") != "" for t in texts for m in VAR_RE.finditer(t or ""))


def fill_vars(text, values):
    return VAR_RE.sub(lambda m: str(values.get(m.group(1).lower(), m.group(0))), text or "")


def _apply_case(text, mode):
    return text.lower() if mode == "lower" else text.upper() if mode == "upper" else text


def _hex(c, default):
    try:
        c = (c or "").lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) if len(c) == 6 else default
    except ValueError:
        return default


def _cleanup(folder: Path, max_age=86400):
    if time.time() - _last_cleanup[0] < 3600:
        return
    _last_cleanup[0] = time.time()
    for p in folder.glob("*"):
        try:
            if time.time() - p.stat().st_mtime > max_age:
                if p.is_dir():
                    for f in p.iterdir():
                        f.unlink()
                    p.rmdir()
                else:
                    p.unlink()
        except OSError:
            pass


def render_bumper_card(fonts, W, H, bumper, text, values):
    """One card as a Pillow image."""
    st = bumper.get("style") or {}
    bg, fg = _hex(st.get("bg"), (0, 0, 0)), _hex(st.get("fg"), (255, 255, 255))
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    body = _apply_case(fill_vars(text, values), st.get("case", "lower"))
    size = H * BUMPER_SIZES.get(st.get("size"), 0.066)
    bold = st.get("font") == "bold"

    lib = font_set(st.get("font_id"), fonts) if st.get("font_id") else None

    def font(sz, txt):
        fp = st.get("font_path")
        if fp and Path(fp).is_file() and not is_cjk(txt):
            try:
                return ImageFont.truetype(fp, int(sz))
            except Exception:
                pass
        return (lib or fonts).get(sz, bold, txt)

    f = font(size, body)
    left = st.get("align") == "left"
    maxw = W * (0.76 if left else 0.8)
    lines = []
    for para in body.split("\n"):
        lines += wrap(d, para, f, maxw, 6) if para.strip() else [""]
    lh = size * 1.35
    y = (H - lh * len(lines)) / 2
    for line in lines:
        x = W * 0.12 if left else (W - text_w(d, line, f)) / 2
        d.text((x, y), line, font=f, fill=fg)
        y += lh
    tag = _apply_case(fill_vars(st.get("tag", ""), values), st.get("case", "lower")).strip()
    if tag:
        tf = font(H * 0.032, tag)
        m = H * 0.06
        tw = text_w(d, tag, tf)
        pos = st.get("tag_pos", "bottom-right")
        tx = m * 1.4 if "left" in pos else W - tw - m * 1.4
        ty = m if "top" in pos else H - m - H * 0.04
        dim = tuple(int(fg[i] * 0.8 + bg[i] * 0.2) for i in range(3))
        d.text((tx, ty), tag, font=tf, fill=dim)
    return img


def render_bumper(fonts, out_dir: Path, W, H, bumper, values, total=None):
    """Render every card and write an ffconcat playlist that ffmpeg plays as one clip. Returns the playlist path."""
    natural = sum(c["seconds"] for c in bumper["cards"]) + bumper.get("gap", 0) * (len(bumper["cards"]) + 1)
    scale = (total / natural) if total and natural else 1.0
    texts = [fill_vars(c["text"], values) for c in bumper["cards"]]
    key = hashlib.md5(repr((W, H, bumper.get("style"), bumper.get("gap"), [c["seconds"] for c in bumper["cards"]],
                            texts, fill_vars((bumper.get("style") or {}).get("tag", ""), values),
                            round(scale, 3))).encode()).hexdigest()[:16]
    folder = out_dir / f"bump-{key}"
    playlist = folder / "bumper.ffconcat"
    if playlist.exists():
        return playlist
    out_dir.mkdir(parents=True, exist_ok=True)
    _cleanup(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    bg = _hex((bumper.get("style") or {}).get("bg"), (0, 0, 0))
    Image.new("RGB", (W, H), bg).save(folder / "blank.png")
    lines = ["ffconcat version 1.0"]
    gap = bumper.get("gap", 0) * scale
    last = "blank.png"
    for n, c in enumerate(bumper["cards"]):
        if gap > 0.04:
            lines += ["file blank.png", f"duration {gap:.3f}"]
        name = f"card{n}.png"
        render_bumper_card(fonts, W, H, bumper, c["text"], values).save(folder / name)
        lines += [f"file {name}", f"duration {c['seconds'] * scale:.3f}"]
        last = name
    if gap > 0.04:
        lines += ["file blank.png", f"duration {gap:.3f}"]
        last = "blank.png"
    lines.append(f"file {last}")   # the concat demuxer needs the final entry repeated
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return playlist
