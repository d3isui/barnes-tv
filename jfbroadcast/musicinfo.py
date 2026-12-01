"""Song credits for music channels: who and what is playing, for the corner credits (the way music video channels
showed artist / "title" / album / label) and the Now Playing / Up Next ticker.

Jellyfin music videos carry their artists, album, year and studio (record label). YouTube videos use YouTube's own
music details when it has them, and otherwise the usual "Artist - Song (Official Video)" title.
"""
import re

MUSIC_DEFAULT = {
    "enabled": False,               # this is a music channel
    "style": "both",                # corner | ticker | both
    "corner_position": "bottom-left",
    "corner_when": "start_end",     # start_end (like music video channels did) | always
    "corner_details": True,         # album, year and label under the artist and title
    "ticker_position": "bottom",    # top | bottom
    "show_next": True,              # the ticker also says what's up next
    "visualizer": True,             # viewers can switch the TV page / TV app to a visualizer
    "progress": {                   # how far into the song: a bar filling up and/or the time
        "enabled": True,
        "style": "bar_time",        # bar_time | bar | time
        "time_format": "elapsed_total",   # elapsed_total "1:23 / 3:45" | elapsed_remaining | remaining | elapsed
        "place": "bottom",          # bottom | top | corner | credits (under the corner credits)
        "corner": "bottom-right",
        "width": "medium",          # small | medium | large (corner / under the credits)
        "thickness": "medium",      # thin | medium | thick
        "color": "",                # "" = the theme's accent colour, else #rrggbb
        "text_size": "medium",      # small | medium | large
        "when": "always",           # always | credits (with the corner credits) | start_end | end (last 30 s)
    },
}

_NOISE = re.compile(
    r"\s*[\(\[]\s*(?:official\s*(?:hd\s*|4k\s*)?(?:music\s*|lyrics?\s*)?(?:video|audio|visualizer|clip)|"
    r"(?:hd|hq|4k)(?:\s*(?:video|remaster(?:ed)?))?|lyrics?(?:\s*video)?|audio|visualizer|music\s*video|m/?v|"
    r"remaster(?:ed)?(?:\s*\d{4})?|\d{4}\s*remaster(?:ed)?|video\s*oficial|clip\s*officiel)\s*[\)\]]",
    re.I)
_DASH = re.compile(r"\s+[-–—]\s+")


def uses_corner(overlay, corner):
    """Whether a music overlay puts its corner credits or its progress bar in this corner."""
    c, p = (overlay or {}).get("corner") or {}, (overlay or {}).get("progress") or {}
    return c.get("pos") == corner or (p.get("place") == "corner" and p.get("corner") == corner) or \
        (p.get("place") == "credits" and c.get("pos") == corner)


def clean_title(t):
    t = _NOISE.sub("", t or "")
    t = re.sub(r"\s*\|\s*.*$", "", t)            # "Song | Some Channel Presents"
    return t.strip(" -–—") or (t or "").strip()


def _uploader(name):
    name = re.sub(r"\s*-\s*Topic$", "", name or "")
    if name.endswith("VEVO") and " " not in name:          # "TaylorSwiftVEVO" -> "Taylor Swift"
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name[:-4])
    return name.strip()


def length(seconds):
    s = int(round(seconds or 0))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def credits(item, meta=None, yt=None):
    """{"title", "artist", "album", "year", "label", "length"} for a program on a music channel.
    meta: Jellyfin details (artists, album, year, studio); yt: a YouTube lookup (artist, track, album...)."""
    item = item or {}
    meta = meta or {}
    yt = yt or {}
    out = {"title": "", "artist": "", "album": "", "year": "", "label": "", "length": length(item.get("duration"))}
    if item.get("type") == "YouTube":
        if yt.get("track") and yt.get("artist"):
            out.update(title=yt["track"], artist=yt["artist"], album=yt.get("album") or "",
                       year=str(yt.get("release_year") or ""))
        else:
            t = item.get("title") or ""
            parts = _DASH.split(t, maxsplit=1)
            if len(parts) == 2:
                out.update(artist=parts[0].strip(), title=clean_title(parts[1]))
            else:
                out.update(title=clean_title(t), artist=_uploader(item.get("channel")))
        return out
    artists = [a for a in (meta.get("artists") or item.get("artists") or []) if a]
    out.update(title=(item.get("episode_title") or item.get("title") or "") if item.get("type") == "Episode"
               else clean_title(item.get("title")) if artists else (item.get("title") or ""),
               artist=", ".join(artists[:3]), album=meta.get("album") or "",
               year=str(meta.get("year") or item.get("year") or ""), label=meta.get("studio") or "")
    if not artists and item.get("type") in ("MusicVideo", "Video"):
        parts = _DASH.split(item.get("title") or "", maxsplit=1)
        if len(parts) == 2:                       # "Artist - Song" file names without tags
            out.update(artist=parts[0].strip(), title=clean_title(parts[1]))
    return out


def one_line(c):
    """'Song — Artist (3:45)' for the ticker."""
    if not c:
        return ""
    s = c["title"] + (f" — {c['artist']}" if c["artist"] else "")
    return s + (f"  ({c['length']})" if c.get("length") and c["length"] != "0:00" else "")


def corner_lines(c, details=True):
    """The corner credits, top to bottom: [(text, big)]. Artist big, then "Title", then album / year and label."""
    lines = []
    if c["artist"]:
        lines.append((c["artist"], True))
    if c["title"]:
        lines.append((f"“{c['title']}”" if c["artist"] else c["title"], not c["artist"]))
    if details:
        alb = c["album"] + (f" ({c['year']})" if c["album"] and c["year"] else "")
        if alb or (c["year"] and c["artist"]):
            lines.append((alb or c["year"], False))
        if c["label"]:
            lines.append((c["label"], False))
    return lines
