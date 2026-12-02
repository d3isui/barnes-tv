"""Still previews of the guide channel and slates for the theme picker (no Jellyfin needed)."""
import hashlib
import io
import random
import time

from PIL import Image, ImageDraw, ImageFilter

from .graphics import GuideRenderer, default_logo, render_slate

SAMPLE = [
    ("c-s1", 2, "Cartoon Corner", [("Space Pups", "S2E4 · The Moon Is Cheese", 22, ["Animation", "Kids"]),
                                   ("Robo Racers", "S1E9 · Pit Stop", 22, ["Animation"]),
                                   ("Space Pups", "S2E5 · Comet Chase", 22, ["Animation", "Kids"])]),
    ("c-s2", 3, "Japan Station", [("となりのアニメ", "第12話 · 夏祭り", 24, ["Anime"]),
                                  ("Tokyo Night Drive", "S1E3", 45, ["Drama"]),
                                  ("深夜ニュース", "", 30, ["News"])]),
    ("c-s3", 4, "Movie Palace", [("The Long Weekend", "1987 · PG · Comedy", 104, ["Comedy"]),
                                 ("Midnight Express Train", "1974 · Thriller", 118, ["Thriller"])]),
    ("c-s4", 5, "Sci-Fi Zone", [("Starship Delta", "S4E1 · New Frontiers", 44, ["Science Fiction"]),
                                ("The Last Signal", "S1E7 · Static", 44, ["Mystery"])]),
    ("c-s5", 6, "Retro TV", [("Family Hour", "S3E14 · The Bake Sale", 25, ["Comedy"]),
                             ("Detective Lane", "S1E2 · Smoke", 50, ["Crime"])]),
    ("c-s6", 7, "Nature & Docs", [("Ocean Giants", "Episode 3", 52, ["Documentary"]),
                                  ("Desert Bloom", "", 48, ["Documentary"])]),
]


class _SampleImages:
    """Made-up artwork for the sample listings, so the preview shows where the Now On picture goes: a dusk sky over
    a city skyline, in colours picked from the title."""

    def __init__(self):
        self.mem = {}

    def get(self, item_id, max_h, wide=False):
        if not item_id:
            return None
        key = (item_id, max_h, wide)
        if key not in self.mem:
            self.mem[key] = _sample_art(item_id, int(max_h * (16 / 9 if wide else 2 / 3)), int(max_h))
        return self.mem[key]


def _sample_art(seed, w, h):
    rnd = random.Random(int(hashlib.md5(seed.encode()).hexdigest()[:8], 16))
    hue = rnd.random()
    import colorsys
    top = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(hue, 0.75, 0.35))
    low = tuple(int(v * 255) for v in colorsys.hsv_to_rgb((hue + 0.12) % 1, 0.6, 0.85))
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line((0, y, w, y), fill=tuple(int(top[i] * (1 - t) + low[i] * t) for i in range(3)))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((w * 0.55, h * 0.15, w * 0.85, h * 0.15 + w * 0.3), fill=(255, 230, 180, 150))
    img = img.convert("RGBA")
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(max(2, w // 30))))
    d = ImageDraw.Draw(img)
    x = 0
    while x < w:                                   # the skyline, windows lit here and there
        bw, bh = rnd.uniform(0.05, 0.12) * w, rnd.uniform(0.25, 0.7) * h
        d.rectangle((x, h - bh, x + bw, h), fill=(12, 14, 28, 255))
        for wy in range(int(h - bh + 6), h - 4, max(4, h // 40)):
            for wx in range(int(x + 4), int(x + bw - 4), max(4, w // 70)):
                if rnd.random() < 0.3:
                    d.rectangle((wx, wy, wx + max(1, w // 180), wy + max(1, h // 120)), fill=(255, 214, 120, 255))
        x += bw + rnd.uniform(0, 0.02) * w
    return img.convert("RGB")


def _rows(fonts, now):
    win0 = now - ((now + time.localtime(now).tm_gmtoff) % 1800)
    rows, spots = [], []
    for k, (cid, num, name, progs) in enumerate(SAMPLE):
        ch = {"id": cid, "number": num, "name": name}
        t = win0 - (7 + k * 9) * 60
        entries = []
        for j in range(8):
            title, sub, mins, genres = progs[j % len(progs)]
            se = sub.split(" · ")
            item = {"title": title, "type": "Movie" if mins > 90 else "Episode", "genres": genres, "image_id": "sample:" + title}
            if item["type"] == "Episode":
                item["episode_title"] = se[-1] if len(se) > 1 else ""
                if se and se[0].startswith("S") and "E" in se[0]:
                    try:
                        item["season"], item["episode"] = (int(x) for x in se[0][1:].split("E"))
                    except ValueError:
                        pass
                elif se and se[0]:
                    item["episode_title"] = sub
            else:
                item["year"] = sub.split(" · ")[0] if sub else ""
            e = {"s": t, "d": mins * 60, "k": "program", "i": item}
            entries.append(e)
            if e["s"] <= now < e["s"] + e["d"]:
                spots.append((ch, e))
            t += mins * 60
            if k == 4 and j == 0:
                entries.append({"s": t, "d": 240, "k": "commercial", "i": None})
                t += 240
        logo = Image.open(io.BytesIO(default_logo(fonts, ch, 160))).convert("RGBA")
        rows.append((ch, logo, entries))
    return rows, spots


def guide_preview(T, Ft, Fd, system_fonts, W=1280, H=720, station="", clock_fmt="12h", rows=None, spots=None, header=None,
                  layout=None, spot_index=1):
    now = time.time()
    if rows is None:
        rows, spots = _rows(system_fonts, now)
    r = GuideRenderer(Ft, _SampleImages(), W, H, station, clock_fmt, T, Fd, header, layout)
    if spots:                       # a recognisable sample in the box (Tokyo Night Drive), rather than the first one
        r.spot_idx, r.spot_switch = spot_index % len(spots), now + 60
    raw, canvas_h, lay = r.frame(rows, now, None, spots or [])
    img = Image.frombytes("RGB", (W, canvas_h), raw).crop((0, 0, W, H))
    return img


def slate_preview(T, Ft, Fd, out_dir, W=1280, H=720):
    ch = {"name": "Cartoon Corner", "number": 2, "clock": {"format": "12h"}}
    nxt = {"s": time.time() + 600, "d": 1800, "k": "program",
           "i": {"title": "Space Pups", "type": "Episode", "season": 2, "episode": 5, "episode_title": "Comet Chase"}}
    return Image.open(render_slate(Ft, out_dir, W, H, "upnext", ch, nxt, None, T, Fd))


def jpeg(img, size=(960, 540), quality=86):
    img = img.convert("RGB")
    if size:
        img = img.resize(size, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()
