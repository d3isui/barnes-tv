"""Programming blocks: an optional, advanced way to program a channel (off by default).

A block is a repeating sequence of segments, for example "1 episode of The Simpsons, a station promo, 2 cartoons".
It can be the channel's regular programming (ch["regular_block"] = its id) or play in a time slot (slot["block"]).
Without either, the channel schedules exactly as it always has.

    block   = {"id", "name", "segments": [segment, ...], "between": [sources], "between_count": 0..5}
    segment = {"id", "label", "sources": [...],          # what it plays (any channel source)
               "role": "program" | "interstitial",        # interstitials: promos, bumpers, shorts (no breaks, not
                                                          # listed as programs in the guide)
               "count": 1..50, "minutes": 0..720,         # how many items each time round (or for how long)
               "order": "sequential" | "rotate" | "shuffle" | "random" | "fixed",
               "items": [item ids],                       # order == fixed: exactly these, in this order
               "start_id": "",                            # sequential: where a fresh start begins
               "on_end": "loop" | "drop" | "restart",     # what happens when it runs out (see below)
               "breaks": True}                            # the channel's commercial breaks inside programs

Orders: sequential = the collection in episode order; rotate = take turns between the shows in the collection, one
step each, every show keeping its own place (lockstep); shuffle = every item once before repeats; random = any item;
fixed = the listed items in order.

Running out: loop = start over on its own; drop = leave it out (a finished show leaves the rotation) until nothing
with "drop" is left, then everything in the block starts over; restart = everything in the block starts over together,
every show from its first episode, so shows stay lined up (the sequence itself carries on).

Places are kept per block: two segments of one block with the same sources share their place (A, promo, A plays
A1 then A2); another block keeps its own.

The YAML / JSON format for import and export is described in GUIDE.md ("Programming blocks"); `build()` turns a
document into channel settings with a list of problems, `export()` does the reverse.
"""
import difflib
import hashlib
import json
import re
import time
from datetime import date

ORDERS = ("sequential", "rotate", "shuffle", "random", "fixed")
ROLES = ("program", "interstitial")
ON_END = ("loop", "drop", "restart")
SOURCE_KINDS = ("library", "collection", "playlist", "series", "genre", "tag", "studio", "youtube")
SERVERS = ("jellyfin", "emby", "plex")
MAX_BLOCKS, MAX_SEGMENTS = 30, 40


def _int(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError):
        return default


def clean_sources(lst):
    return [x for x in (lst or []) if isinstance(x, dict) and x.get("type") and x.get("id")][:20]


def clean_segment(s, n=0):
    s = s if isinstance(s, dict) else {}
    out = {"id": str(s.get("id") or f"sg{int(time.time() * 1000) % 10 ** 9}{n}")[:40],
           "label": str(s.get("label") or "")[:80],
           "sources": clean_sources(s.get("sources")),
           "role": s.get("role") if s.get("role") in ROLES else "program",
           "count": _int(s.get("count"), 1, 50, 1),
           "minutes": _int(s.get("minutes"), 0, 720, 0),
           "order": s.get("order") if s.get("order") in ORDERS else "sequential",
           "items": [str(i)[:120] for i in (s.get("items") or []) if i][:200],
           "start_id": str(s.get("start_id") or "")[:120],
           "on_end": s.get("on_end") if s.get("on_end") in ON_END else "loop",
           "breaks": s.get("breaks", True) is not False}
    if out["role"] == "interstitial":
        out["breaks"] = False
    return out


def clean_block(b, n=0):
    b = b if isinstance(b, dict) else {}
    segs, seen = [], set()
    for k, s in enumerate(b.get("segments") or []):
        c = clean_segment(s, k)
        while c["id"] in seen:
            c["id"] += "x"
        seen.add(c["id"])
        segs.append(c)
    return {"id": str(b.get("id") or f"bk{int(time.time() * 1000) % 10 ** 9}{n}")[:40],
            "name": str(b.get("name") or "Block")[:80],
            "segments": segs[:MAX_SEGMENTS],
            "between": clean_sources(b.get("between")),
            "between_count": _int(b.get("between_count"), 0, 5, 1 if b.get("between") else 0),
            **({"hidden": True} if b.get("hidden") else {})}


def clean_blocks(blocks):
    seen, out = set(), []
    for n, b in enumerate(blocks if isinstance(blocks, list) else []):
        c = clean_block(b, n)
        while c["id"] in seen:
            c["id"] += "x"
        seen.add(c["id"])
        out.append(c)
    return out[:MAX_BLOCKS]


def set_key(sources):
    """A short fingerprint of a list of sources (segments with the same sources share their items and their place)."""
    norm = sorted(json.dumps([s.get("server") or "jellyfin", s.get("type"), str(s.get("id")), s.get("limit"),
                              s.get("min_minutes"), s.get("max_minutes")]) for s in sources or [])
    return "x" + hashlib.sha1("|".join(norm).encode()).hexdigest()[:10]


def all_sets(ch):
    """{set key: sources} for everything the channel's blocks play."""
    out = {}
    for b in ch.get("blocks") or []:
        for s in b.get("segments") or []:
            if s.get("sources"):
                out[set_key(s["sources"])] = s["sources"]
        if b.get("between"):
            out[set_key(b["between"])] = b["between"]
    return out


def find(ch, bid):
    return next((b for b in ch.get("blocks") or [] if b.get("id") == bid), None) if bid else None


def regular(ch):
    """The block that is the channel's regular programming, or None (the usual scheduling)."""
    b = find(ch, ch.get("regular_block"))
    return b if b and b.get("segments") else None


# ------------------------------------------------------------------------------------------------ import / export
class Report:
    def __init__(self):
        self.errors, self.warnings = [], []

    def err(self, where, msg):
        self.errors.append({"where": where, "msg": msg})

    def warn(self, where, msg):
        self.warnings.append({"where": where, "msg": msg})


def parse_text(text):
    """(document, error message). YAML when PyYAML is installed; JSON always works (JSON is also valid YAML)."""
    text = (text or "").lstrip("﻿")
    if not text.strip():
        return None, "The file is empty."
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is not None:
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
            return None, f"That isn't valid YAML{where}: {getattr(e, 'problem', None) or e}"
    else:
        try:
            doc = json.loads(text)
        except ValueError as e:
            return None, (f"Reading YAML needs the PyYAML package (run the update, or pip install PyYAML); "
                          f"JSON works without it, but this isn't valid JSON either: {e}")
    if not isinstance(doc, dict):
        return None, "The file should be a set of settings (collections:, blocks:, regular:, lineup:), not a single value or a list."
    return doc, ""


TOP_KEYS = ("version", "name", "collections", "blocks", "regular", "lineup", "days")
SEG_KEYS = ("collection", "sources", "label", "role", "count", "minutes", "order", "items", "item", "start", "on_end",
            "breaks", "id")
BLOCK_KEYS = ("name", "id", "segments", "between", "between_count")
LINEUP_KEYS = ("name", "date", "days", "at", "end", "block", "play", "collection", "order", "starts", "ends",
               "breaks", "from_date", "until_date", "exclusive")
DAY_KEYS = ("date", "days", "lineup", "from_date", "until_date")
STARTS = {"on_time": "fit", "cut": "cut", "late": "late", "fit": "fit"}
ENDS = {"on_time": "fit", "finish": "finish", "cut": "cut", "fit": "fit"}
DAY_WORDS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
DAY_SETS = {"daily": [0, 1, 2, 3, 4, 5, 6], "every day": [0, 1, 2, 3, 4, 5, 6], "weekdays": [0, 1, 2, 3, 4],
            "weekends": [5, 6]}


def _unknown(rep, where, d, allowed):
    for k in d:
        if k not in allowed:
            close = difflib.get_close_matches(str(k), allowed, 1, 0.6)
            rep.err(where, f"“{k}” isn't a setting here{f' (did you mean “{close[0]}”?)' if close else ''}. "
                           f"Allowed: {', '.join(allowed)}.")


def _choice(rep, where, key, val, allowed, default):
    if val is None:
        return default
    if isinstance(allowed, dict):
        if str(val) in allowed:
            return allowed[str(val)]
        opts = list(allowed)
    else:
        if val in allowed:
            return val
        opts = list(allowed)
    rep.err(where, f"{key}: “{val}” isn't supported. Use one of: {', '.join(opts)}.")
    return default


def _time(rep, where, key, v, required=True):
    if v is None:
        if required:
            rep.err(where, f"{key} is missing (a time like \"20:00\").")
        return ""
    if isinstance(v, int) and not isinstance(v, bool):     # YAML reads an unquoted 20:00 as 1200 (minutes)
        v = f"{v // 60:02d}:{v % 60:02d}"
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*", str(v), re.I)
    if not m or (m.group(2) is None and not m.group(3)):
        rep.err(where, f"{key}: “{v}” isn't a time. Write it like \"20:00\" or \"8:00 pm\" (in quotes).")
        return ""
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3):
        if not 1 <= h <= 12:
            rep.err(where, f"{key}: “{v}” isn't a time.")
            return ""
        h = h % 12 + (12 if m.group(3).lower().startswith("p") else 0)
    if h > 24 or mi > 59 or h * 60 + mi > 1440:
        rep.err(where, f"{key}: “{v}” isn't a time of day.")
        return ""
    return f"{h:02d}:{mi:02d}"


def _date(rep, where, key, v):
    if v is None or v == "":
        return ""
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        rep.err(where, f"{key}: “{v}” isn't a date. Write it like 1994-09-17.")
        return ""


def _days(rep, where, v):
    if v is None:
        return None
    if isinstance(v, str):
        if v.strip().lower() in DAY_SETS:
            return DAY_SETS[v.strip().lower()]
        v = [x for x in re.split(r"[,\s]+", v) if x]
    if not isinstance(v, list):
        rep.err(where, "days: list the days, like [Mon, Wed, Fri], or write weekdays, weekends or daily.")
        return []
    out = set()
    for d in v:
        k = str(d).strip().lower()[:3]
        if k in DAY_WORDS:
            out.add(DAY_WORDS[k])
        else:
            rep.err(where, f"days: “{d}” isn't a day of the week (Mon, Tue, Wed, Thu, Fri, Sat, Sun).")
    return sorted(out)


class Lookup:
    """What validation asks the media servers. The server passes one that queries them; tests pass a fake."""

    def find_source(self, server, kind, name):      # [{"id", "name"}] with that name
        return []

    def items(self, sources):                       # the playable items of a list of sources (normalized)
        return []

    def servers(self):                              # connected server kinds
        return ["jellyfin"]


def _source(rep, where, spec, look, cache):
    """One source spec ({series: "The Simpsons"}, {series: {id, name}}, {youtube: URL, limit: 200}) -> source dict."""
    if not isinstance(spec, dict):
        rep.err(where, f"“{spec}” should look like {{series: \"Show Name\"}} or {{collection: \"Name\"}}.")
        return None
    kinds = [k for k in spec if k in SOURCE_KINDS]
    extra = [k for k in spec if k not in SOURCE_KINDS + ("id", "server", "name", "limit", "min_minutes", "max_minutes")]
    if not kinds:
        guess = [difflib.get_close_matches(str(k), SOURCE_KINDS, 1, 0.6) for k in spec]
        guess = [g[0] for g in guess if g]
        if guess:
            rep.err(where, f"“{next(k for k in spec if difflib.get_close_matches(str(k), SOURCE_KINDS, 1, 0.6))}” isn't a "
                           f"kind of source (did you mean “{guess[0]}”?). Kinds: {', '.join(SOURCE_KINDS)}.")
            return None
    if len(kinds) != 1:
        rep.err(where, f"Say what kind of source this is with one of: {', '.join(SOURCE_KINDS)} "
                       f"(for example series: \"The Simpsons\").")
        return None
    if extra:
        _unknown(rep, where, {k: 1 for k in extra}, SOURCE_KINDS + ("id", "server", "limit", "min_minutes", "max_minutes"))
    kind = kinds[0]
    val = spec[kind]
    sid = spec.get("id")
    name = spec.get("name")
    if isinstance(val, dict):
        sid, name = val.get("id") or sid, val.get("name") or name
    elif val is not None:
        name = str(val)
    server = str(spec.get("server") or "jellyfin").lower()
    if server not in SERVERS:
        rep.err(where, f"server: “{server}” isn't supported (jellyfin, emby or plex).")
        return None
    if kind == "youtube":
        url = str(sid or name or "")
        if not re.search(r"(youtube\.com|youtu\.be)/", url):
            rep.err(where, f"youtube: “{url}” isn't a YouTube link.")
            return None
        src = {"type": "youtube", "id": url, "name": str(spec.get("name") or url)[:120],
               "limit": _int(spec.get("limit"), 0, 100000, 500)}
        for k in ("min_minutes", "max_minutes"):
            if spec.get(k):
                src[k] = _int(spec[k], 0, 10000, 0)
        return src
    if server not in look.servers():
        rep.err(where, f"{server.title()} isn't set up on this server (Settings → Media servers).")
        return None
    src = {"type": kind, "id": str(sid or ""), "name": str(name or "")}
    if server != "jellyfin":
        src["server"] = server
    if sid:
        if not name:
            src["name"] = str(sid)
        return src
    if not name:
        rep.err(where, f"{kind}: give the name (or the id) of the {kind}.")
        return None
    key = (server, kind, name.lower())
    if key not in cache:
        try:
            cache[key] = look.find_source(server, kind, name)
        except Exception as e:
            cache[key] = e
    hits = cache[key]
    if isinstance(hits, Exception):
        rep.err(where, f"Couldn't look up {kind} “{name}” on {server.title()}: {hits}")
        return None
    plain = lambda s: re.sub(r"\s*\(\d{4}\)$", "", s).strip().lower()
    exact = [h for h in hits if h["name"].lower() == name.lower()] or [h for h in hits if plain(h["name"]) == name.lower()]
    if len(exact) == 1:
        src["id"], src["name"] = exact[0]["id"], exact[0]["name"]
        return src
    if len(exact) > 1:
        rep.err(where, f"There's more than one {kind} called “{name}” ({', '.join(h['name'] for h in exact[:4])}). "
                       f"Add its id to say which: {{ {kind}: \"{name}\", id: \"{exact[0]['id']}\" }}")
        return None
    near = difflib.get_close_matches(name, [h["name"] for h in hits], 3, 0.5)
    rep.err(where, f"No {kind} called “{name}” on {server.title()}" +
            (f". Did you mean {', '.join('“' + n + '”' for n in near)}?" if near else "."))
    return None


def _sources(rep, where, spec, look, cache):
    specs = spec if isinstance(spec, list) else [spec]
    out = []
    for n, s in enumerate(specs):
        src = _source(rep, f"{where}[{n}]" if isinstance(spec, list) else where, s, look, cache)
        if src:
            out.append(src)
    return out


EP_RE = re.compile(r"^(.*?)[\s·:-]*\b[Ss](\d{1,3})\s*[Ee](\d{1,4})\b\s*$|^(.*?)[\s·:-]*\b(\d{1,3})x(\d{1,4})\s*$")


def _match_item(spec, items):
    """(item ids matching an item spec, description) - ids: exactly one match is what we want."""
    if isinstance(spec, dict):
        if spec.get("id"):
            return [i["id"] for i in items if i["id"] == str(spec["id"])] or [str(spec["id"])], "id"
        spec = spec.get("episode") or spec.get("title") or ""
    s = str(spec).strip()
    m = EP_RE.match(s)
    if m:
        show = (m.group(1) if m.group(2) else m.group(4) or "").strip().lower()
        se, ep = (int(m.group(2)), int(m.group(3))) if m.group(2) else (int(m.group(5)), int(m.group(6)))
        hits = [i for i in items if i["type"] == "Episode" and i.get("season") == se and i.get("episode") == ep
                and (not show or i["title"].lower() == show or i["title"].lower().startswith(show))]
        return [i["id"] for i in hits], "episode"
    low = s.lower()
    hits = [i for i in items if (i.get("episode_title") or "").lower() == low or
            (i["type"] != "Episode" and i["title"].lower() == low)]
    return [i["id"] for i in hits], "title"


def _items(rep, where, specs, sources, look, cache):
    if not sources:
        return []
    key = set_key(sources)
    if key not in cache:
        try:
            cache[key] = look.items(sources)
        except Exception as e:
            cache[key] = e
    items = cache[key]
    if isinstance(items, Exception):
        rep.err(where, f"Couldn't read the collection to find the items: {items}")
        return []
    out = []
    for n, spec in enumerate(specs if isinstance(specs, list) else [specs]):
        ids, how = _match_item(spec, items)
        label = spec if not isinstance(spec, dict) else (spec.get("label") or spec.get("id") or spec)
        if isinstance(spec, dict) and spec.get("id"):
            if not any(i["id"] == str(spec["id"]) for i in items):
                rep.err(f"{where}[{n}]", f"The item with id “{spec['id']}” isn't in this collection.")
                continue
        if not ids:
            rep.err(f"{where}[{n}]", f"“{label}” isn't in this collection" +
                    (" (write episodes like S02E05, or “Show Name S02E05” when the collection has several shows)."
                     if how == "title" else "."))
        elif len(ids) > 1:
            names = [f"{i['title']} {i.get('season')}x{i.get('episode')}" for i in items if i["id"] in ids[:4]]
            rep.err(f"{where}[{n}]", f"“{label}” matches {len(ids)} items ({', '.join(names)}). "
                                     f"Add the show's name (“Show Name S02E05”) or use the item's id.")
        else:
            out.append(ids[0])
    return out


def _segment(rep, where, s, cols, look, cache, n):
    if isinstance(s, str):                  # shorthand: just a collection name
        s = {"collection": s}
    if not isinstance(s, dict):
        rep.err(where, "Each segment should be a set of settings, like {collection: simpsons, count: 1}.")
        return None
    _unknown(rep, where, s, SEG_KEYS)
    if "collection" in s and "sources" in s:
        rep.err(where, "Use either collection: (a name from collections:) or sources:, not both.")
    sources, label = [], str(s.get("label") or "")
    if "collection" in s:
        name = str(s["collection"])
        if cols.get(name, 0) is None:          # its own problem is reported under collections:
            pass
        elif name not in cols:
            close = difflib.get_close_matches(name, list(cols), 1, 0.5)
            rep.err(where, f"collection: there's no collection called “{name}” under collections:" +
                    (f" (did you mean “{close[0]}”?)" if close else "") + ".")
        else:
            sources = cols[name]
            label = label or name
    elif "sources" in s:
        sources = _sources(rep, f"{where}.sources", s["sources"], look, cache)
    else:
        rep.err(where, "Say what the segment plays: collection: (a name from collections:) or sources:.")
    seg = {"id": str(s.get("id") or f"sg{n + 1}"), "label": label, "sources": sources,
           "role": _choice(rep, where, "role", s.get("role"), ROLES, "program"),
           "order": _choice(rep, where, "order", s.get("order"), ORDERS, "sequential"),
           "on_end": _choice(rep, where, "on_end", s.get("on_end"), ON_END, "loop"),
           "breaks": s.get("breaks", True) is not False}
    for key, lo, hi in (("count", 1, 50), ("minutes", 0, 720)):
        if key in s:
            v = s[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                rep.err(where, f"{key}: should be a number from {lo} to {hi}.")
            else:
                seg[key] = int(v)
    if "count" in s and s.get("minutes"):
        rep.warn(where, "Both count and minutes are set: minutes wins (it plays for that long).")
    item_specs = s.get("items") if "items" in s else ([s["item"]] if "item" in s else None)
    if item_specs is not None:
        if seg["order"] not in ("fixed",) and "order" in s:
            rep.err(where, f"items: are only for order: fixed (this segment is order: {seg['order']}).")
        seg["order"] = "fixed"
        if not isinstance(item_specs, list) or not item_specs:
            rep.err(where, "items: list one or more episodes or titles, like [S01E01, S01E02].")
        elif sources:
            seg["items"] = _items(rep, f"{where}.items", item_specs, sources, look, cache)
        if "count" not in s and not s.get("minutes") and isinstance(item_specs, list):
            seg["count"] = max(1, min(50, len(item_specs)))
    elif seg["order"] == "fixed":
        rep.err(where, "order: fixed needs items: (the episodes or titles to play, in order).")
    if s.get("start") is not None:
        if seg["order"] != "sequential":
            rep.err(where, "start: only works with order: sequential.")
        elif sources:
            ids = _items(rep, f"{where}.start", [s["start"]], sources, look, cache)
            if ids:
                seg["start_id"] = ids[0]
    if seg["role"] == "interstitial" and seg["order"] in ("sequential", "rotate") and "order" not in s:
        seg["order"] = "shuffle"         # promos and bumpers: a fresh one each time unless asked otherwise
    if seg["order"] == "rotate" and seg["on_end"] == "drop" and seg["role"] == "interstitial":
        rep.warn(where, "on_end: drop on an interstitial rotation: it stops once every show has run out.")
    return clean_segment(seg, n)


def _slug(name, taken):
    base = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:30] or "block"
    sid, k = "b-" + base, 2
    while sid in taken:
        sid, k = f"b-{base}-{k}", k + 1
    taken.add(sid)
    return sid


def _ranges(sl):
    """Minutes-of-the-week ranges [(a, b)] of a weekly slot (for overlap checks)."""
    def hm(x):
        h, m = map(int, x.split(":"))
        return h * 60 + m
    s, e = hm(sl["start"]), hm(sl["end"])
    length = 1 if sl["play"] == "one" else ((e - s) % 1440 or 1440)
    return [(d * 1440 + s, d * 1440 + s + length) for d in sl["days"]]


def _overlap(a, b):
    """Do two time slots overlap? (dates for once slots, weekdays for weekly ones)"""
    def abs_range(sl):
        d = date.fromisoformat(sl["date"])
        h, m = map(int, sl["start"].split(":"))
        start = d.toordinal() * 1440 + h * 60 + m
        eh, em = map(int, sl["end"].split(":"))
        length = 1 if sl["play"] == "one" else (((eh * 60 + em) - (h * 60 + m)) % 1440 or 1440)
        return start, start + length
    if a["repeat"] == "once" and b["repeat"] == "once":
        (s1, e1), (s2, e2) = abs_range(a), abs_range(b)
        return s1 < e2 and s2 < e1
    if a["repeat"] == "once":
        a, b = b, a
    if b["repeat"] == "once":                     # a weekly, b once
        d = date.fromisoformat(b["date"])
        if (a.get("from_date") and b["date"] < a["from_date"]) or (a.get("until_date") and b["date"] > a["until_date"]):
            return False
        s, e = abs_range(b)
        week = d.toordinal() * 1440 - d.weekday() * 1440      # Monday 00:00 of that week
        return any(w + x < e and s < w + y for x, y in _ranges(a) for w in (week, week - 7 * 1440, week + 7 * 1440))
    return any(x1 < y2 + sh and x2 + sh < y1 for x1, y1 in _ranges(a) for x2, y2 in _ranges(b) for sh in (0, 7 * 1440, -7 * 1440))


def build(doc, look=None, existing_slots=(), existing_blocks=()):
    """A parsed document -> (channel settings patch, Report). The patch has "blocks", "regular_block" and "slots"
    (only the ones from this file, marked "yaml": True; the caller keeps the channel's own)."""
    from .timeslots import clean_slot
    look = look or Lookup()
    rep, cache = Report(), {}
    _unknown(rep, "file", doc, TOP_KEYS)
    if doc.get("version") not in (None, 1):
        rep.err("version", f"version: {doc.get('version')} isn't supported (this server reads version: 1).")
    # collections
    cols = {}
    raw_cols = doc.get("collections") or {}
    if not isinstance(raw_cols, dict):
        rep.err("collections", "collections: should be names with what they hold, like  simpsons: {series: \"The Simpsons\"}")
        raw_cols = {}
    for name, spec in raw_cols.items():
        srcs = _sources(rep, f"collections.{name}", spec, look, cache)
        cols[str(name)] = srcs or None
        if srcs:
            pass
        elif not any(e["where"].startswith(f"collections.{name}") for e in rep.errors):
            rep.err(f"collections.{name}", "This collection doesn't say what it holds.")
    # blocks
    blocks, by_name, taken = [], {}, set()
    raw_blocks = doc.get("blocks") or []
    if isinstance(raw_blocks, dict):          # blocks: {Prime Time: {segments: ...}}
        raw_blocks = [dict(v or {}, name=v.get("name", k)) if isinstance(v, dict) else {"name": k, "segments": v}
                      for k, v in raw_blocks.items()]
    if not isinstance(raw_blocks, list):
        rep.err("blocks", "blocks: should be a list of blocks.")
        raw_blocks = []

    def make_block(where, b, name_hint):
        if isinstance(b, list):
            b = {"segments": b}
        if not isinstance(b, dict):
            rep.err(where, "A block needs segments: (what it plays, in order).")
            return None
        _unknown(rep, where, b, BLOCK_KEYS)
        name = str(b.get("name") or name_hint)
        segs_raw = b.get("segments")
        if not isinstance(segs_raw, list) or not segs_raw:
            rep.err(where, f"Block “{name}” needs segments: (a list of what it plays, in order).")
            segs_raw = []
        if len(segs_raw) > MAX_SEGMENTS:
            rep.err(where, f"Block “{name}” has {len(segs_raw)} segments; the most is {MAX_SEGMENTS}.")
        segs = [x for x in (_segment(rep, f"{where}.segments[{n}]", s, cols, look, cache, n)
                            for n, s in enumerate(segs_raw[:MAX_SEGMENTS])) if x]
        if segs and not any(s["role"] == "program" for s in segs):
            rep.warn(where, f"Block “{name}” has only interstitials: it plays them back to back and the guide shows "
                            f"no programs while it's on.")
        same = next((x["id"] for x in existing_blocks or () if x.get("name", "").lower() == name.lower()
                     and not x.get("hidden") and x["id"] not in taken), None)
        out = {"id": str(b.get("id") or same or _slug(name, taken)), "name": name, "segments": segs}
        taken.add(out["id"])
        if b.get("between") is not None:
            bt = b["between"]
            if isinstance(bt, str):
                if bt not in cols:
                    rep.err(f"{where}.between", f"between: there's no collection called “{bt}” under collections:.")
                else:
                    out["between"] = cols[bt] or []
            else:
                out["between"] = _sources(rep, f"{where}.between", bt, look, cache)
            out["between_count"] = _int(b.get("between_count"), 0, 5, 1)
        return clean_block(out)

    for n, b in enumerate(raw_blocks):
        blk = make_block(f"blocks[{n}]", b, f"Block {n + 1}")
        if not blk:
            continue
        if blk["name"].lower() in by_name:
            rep.err(f"blocks[{n}]", f"Two blocks are called “{blk['name']}”: give each its own name.")
            continue
        by_name[blk["name"].lower()] = blk
        by_name.setdefault(blk["id"].lower(), blk)
        blocks.append(blk)
    if len(blocks) > MAX_BLOCKS:
        rep.err("blocks", f"{len(blocks)} blocks; the most is {MAX_BLOCKS}.")

    def ref_block(where, name):
        b = by_name.get(str(name).lower())
        if not b:
            close = difflib.get_close_matches(str(name), [x["name"] for x in blocks], 1, 0.5)
            rep.err(where, f"There's no block called “{name}”" + (f" (did you mean “{close[0]}”?)" if close else "") + ".")
        return b

    # regular programming
    regular_id = ""
    reg = doc.get("regular")
    if reg not in (None, "", "standard"):
        b = ref_block("regular", reg)
        regular_id = b["id"] if b else ""
    # lineup (+ days: groups whose entries end where the next one starts)
    entries = []
    raw_line = doc.get("lineup") or []
    if not isinstance(raw_line, list):
        rep.err("lineup", "lineup: should be a list of airings (each with at: and a date or days).")
        raw_line = []
    for n, e in enumerate(raw_line):
        entries.append((f"lineup[{n}]", e, None, None))
    raw_days = doc.get("days") or []
    if not isinstance(raw_days, list):
        rep.err("days", "days: should be a list of days, each with date: (or days:) and lineup:.")
        raw_days = []
    for n, d in enumerate(raw_days):
        where = f"days[{n}]"
        if not isinstance(d, dict):
            rep.err(where, "Each day needs date: (or days:) and lineup:.")
            continue
        _unknown(rep, where, d, DAY_KEYS)
        lst = d.get("lineup")
        if not isinstance(lst, list) or not lst:
            rep.err(where, "lineup: list what airs that day, each with at: \"HH:MM\".")
            continue
        for k, e in enumerate(lst):
            if not isinstance(e, dict):
                rep.err(f"{where}.lineup[{k}]", "Each airing needs at: and what plays (block:, play: or collection:).")
                continue
            ctx = {x: d[x] for x in ("date", "days", "from_date", "until_date") if x in d}
            nxt = lst[k + 1].get("at") if k + 1 < len(lst) and isinstance(lst[k + 1], dict) else None
            entries.append((f"{where}.lineup[{k}]", e, ctx, nxt))
    slots, anon = [], 0
    for where, e, ctx, nxt in entries:
        if not isinstance(e, dict):
            rep.err(where, "Each airing needs at: and what plays (block:, play: or collection:).")
            continue
        _unknown(rep, where, e, LINEUP_KEYS)
        e = dict(ctx or {}, **e)
        what = [k for k in ("block", "play", "collection") if k in e]
        if len(what) != 1:
            rep.err(where, "Say what plays with exactly one of: block: (a block's name), play: (segments) or "
                           "collection: (a name from collections:).")
            continue
        start = _time(rep, where, "at", e.get("at"))
        end = _time(rep, where, "end", e.get("end") if e.get("end") is not None else nxt, required=False)
        if bool(e.get("date")) == (e.get("days") is not None):
            rep.err(where, "Give either date: (one day, like 1994-09-17) or days: (every week, like [Sat, Sun]).")
            continue
        sl = {"id": "", "name": str(e.get("name") or ""), "yaml": True, "enabled": True,
              "repeat": "once" if e.get("date") else "weekly",
              "date": _date(rep, where, "date", e.get("date")),
              "days": _days(rep, where, e.get("days")) or [],
              "from_date": _date(rep, where, "from_date", e.get("from_date")),
              "until_date": _date(rep, where, "until_date", e.get("until_date")),
              "start": start or "00:00", "end": end or start or "00:00", "play": "fill" if end else "one",
              "lead_in": _choice(rep, where, "starts", e.get("starts"), STARTS, "fit"),
              "overrun": _choice(rep, where, "ends", e.get("ends"), ENDS, "fit"),
              "breaks": e.get("breaks", True) is not False, "exclusive": bool(e.get("exclusive")), "sources": []}
        if not sl["date"] and sl["repeat"] == "once":
            continue
        if what[0] == "block":
            b = ref_block(where, e["block"])
            if not b:
                continue
            sl["block"] = b["id"]
            sl["name"] = sl["name"] or b["name"]
        elif what[0] == "play":
            anon += 1
            label = sl["name"] or f"{sl['date'] or 'Weekly'} {start}"
            b = make_block(where, {"segments": e["play"], "name": label}, label)
            if not b:
                continue
            b["id"] = _slug("lineup-" + (sl["date"] or "weekly") + "-" + (start or str(anon)), taken)
            b["hidden"] = True               # made for this airing: not offered as regular programming
            blocks.append(b)
            sl["block"] = b["id"]
        else:
            name = str(e["collection"])
            if not cols.get(name):
                if name not in cols:
                    rep.err(where, f"collection: there's no collection called “{name}” under collections:.")
                continue
            sl["sources"] = cols[name]
            sl["name"] = sl["name"] or name
            sl["order"] = _choice(rep, where, "order", e.get("order"), ("sequential", "shuffle", "random"), "sequential")
        sl["id"] = "y" + hashlib.sha1(f"{where}|{sl['date']}|{sl['days']}|{start}|{sl['name']}".encode()).hexdigest()[:10]
        c = clean_slot(sl)
        c["yaml"] = True
        if sl.get("block"):
            c["block"] = sl["block"]
        c["_where"] = where
        slots.append(c)
    # conflicts: two airings from this file at the same time
    for i, a in enumerate(slots):
        for b in slots[i + 1:]:
            try:
                hit = _overlap(a, b)
            except (ValueError, KeyError):
                hit = False
            if hit and (a["repeat"] == "once") != (b["repeat"] == "once"):     # a one-off day vs a weekly airing
                rep.warn(b["_where"], f"Overlaps “{a['name'] or a['start']}” ({a['_where']}) on "
                                      f"{(a if a['repeat'] == 'once' else b)['date']}: that day the one that starts first "
                                      f"plays and the other is skipped.")
            elif hit:
                rep.err(b["_where"], f"Overlaps “{a['name'] or a['start']}” ({a['_where']}): two airings can't share the "
                                     f"same time. Change a time, or an end:.")
    own = [s for s in existing_slots or () if not s.get("yaml") and s.get("enabled", True) and s.get("kind") != "marathon"]
    for a in slots:
        for b in own:
            try:
                if _overlap(a, b):
                    rep.warn(a["_where"], f"Overlaps the channel's own time slot “{b.get('name') or b.get('start')}”: "
                                          f"when they overlap, the one that starts first plays.")
            except (ValueError, KeyError):
                pass
    for s in slots:
        s.pop("_where", None)
    if not blocks and not slots and not rep.errors:
        rep.warn("file", "There's nothing to import: no blocks: and no lineup:.")
    return {"blocks": clean_blocks(blocks), "regular_block": regular_id, "slots": slots}, rep


def summary(patch):
    segs = sum(len(b["segments"]) for b in patch["blocks"])
    shown = [b for b in patch["blocks"] if not b.get("hidden")]
    reg = find(patch, patch["regular_block"])
    return {"blocks": len(shown), "segments": segs, "airings": len(patch["slots"]),
            "regular": reg["name"] if reg else "",
            "lines": [f"{b['name']}: " + ", ".join(seg_text(s) for s in b["segments"]) for b in shown][:20]}


def seg_text(s):
    what = s.get("label") or ", ".join(x.get("name") or x.get("id") for x in s.get("sources") or []) or "nothing yet"
    n = f"{s['minutes']} min of" if s.get("minutes") else f"{s.get('count', 1)} ×"
    return f"{n} {what}{' (' + s['order'] + ')' if s['order'] != 'sequential' else ''}" + \
        (" [interstitial]" if s.get("role") == "interstitial" else "")


def merge_slots(current, imported):
    """The channel's own time slots and marathons stay; airings from an earlier import are replaced."""
    return [s for s in current or [] if not s.get("yaml")] + list(imported)


# ---------------------------------------------------------------------------------------------------- export
def _src_spec(src):
    spec = {src["type"]: src.get("name") or src.get("id")}
    if src["type"] == "youtube":
        spec = {"youtube": src["id"], "name": src.get("name") or src["id"]}
        for k in ("limit", "min_minutes", "max_minutes"):
            if src.get(k) is not None:
                spec[k] = src[k]
        return spec
    spec["id"] = src.get("id")
    if src.get("server") and src["server"] != "jellyfin":
        spec["server"] = src["server"]
    return spec


def export(ch, item_label=lambda iid: None):
    """The channel's blocks, regular programming and time slots that play blocks or came from a file, as a document
    (dump it with to_text). Ids are kept, so importing it again gives exactly the same thing."""
    names, cols = {}, {}

    def col(sources, hint):
        k = set_key(sources)
        if k not in names:
            base = re.sub(r"[^a-z0-9]+", "_", (hint or "collection").lower()).strip("_")[:30] or "collection"
            name, n = base, 2
            while name in cols:
                name, n = f"{base}_{n}", n + 1
            names[k] = name
            cols[name] = [_src_spec(s) for s in sources]
            if len(cols[name]) == 1:
                cols[name] = cols[name][0]
        return names[k]

    def seg_doc(s):
        d = {"collection": col(s["sources"], s.get("label") or (s["sources"][0].get("name") if s["sources"] else ""))}
        if s.get("label") and s["label"] != d["collection"]:
            d["label"] = s["label"]
        if s["role"] != "program":
            d["role"] = s["role"]
        if s.get("minutes"):
            d["minutes"] = s["minutes"]
        elif s["count"] != 1:
            d["count"] = s["count"]
        if s["order"] != "sequential" or s["role"] == "interstitial":
            d["order"] = s["order"]
        if s["order"] == "fixed":
            d["items"] = [{"id": i, **({"label": item_label(i)} if item_label(i) else {})} for i in s["items"]]
            d.pop("count", None) if s["count"] == len(s["items"]) else None
        if s.get("start_id") and s["order"] == "sequential":
            d["start"] = {"id": s["start_id"], **({"label": item_label(s["start_id"])} if item_label(s["start_id"]) else {})}
        if s["on_end"] != "loop":
            d["on_end"] = s["on_end"]
        if not s["breaks"] and s["role"] == "program":
            d["breaks"] = False
        return d

    def block_doc(b):
        d = {"name": b["name"], "id": b["id"], "segments": [seg_doc(s) for s in b["segments"]]}
        if b.get("between"):
            d["between"] = col(b["between"], "between")
            if b.get("between_count", 1) != 1:
                d["between_count"] = b["between_count"]
        return d

    doc = {"version": 1, "name": ch.get("name", "")}
    blocks = [block_doc(b) for b in ch.get("blocks") or [] if not b.get("hidden")]
    hidden = {b["id"]: b for b in ch.get("blocks") or [] if b.get("hidden")}
    shown = {b["id"]: b for b in ch.get("blocks") or [] if not b.get("hidden")}
    reg = regular(ch)
    lineup = []
    for sl in ch.get("slots") or []:
        if sl.get("kind") == "marathon" or not (sl.get("yaml") or sl.get("block")):
            continue
        e = {}
        if sl.get("name"):
            e["name"] = sl["name"]
        if sl["repeat"] == "once":
            e["date"] = sl["date"]
        else:
            e["days"] = [k.title() for k, v in DAY_WORDS.items() if v in sl["days"]]
            for k in ("from_date", "until_date"):
                if sl.get(k):
                    e[k] = sl[k]
        e["at"] = sl["start"]
        if sl["play"] == "fill":
            e["end"] = sl["end"]
        if sl.get("block") in shown:
            e["block"] = shown[sl["block"]]["name"]
        elif sl.get("block") in hidden:
            e["play"] = [seg_doc(s) for s in hidden[sl["block"]]["segments"]]
        elif sl.get("sources"):
            e["collection"] = col(sl["sources"], sl.get("name") or sl["sources"][0].get("name"))
            if sl.get("order") != "sequential":
                e["order"] = sl["order"]
        else:
            continue
        inv_s = {v: k for k, v in STARTS.items() if k != "fit"}
        inv_e = {v: k for k, v in ENDS.items() if k != "fit"}
        if sl.get("lead_in", "fit") != "fit":
            e["starts"] = inv_s[sl["lead_in"]]
        if sl.get("overrun", "fit") != "fit" and sl["play"] == "fill":
            e["ends"] = inv_e[sl["overrun"]]
        if not sl.get("breaks", True):
            e["breaks"] = False
        lineup.append(e)
    if cols:
        doc["collections"] = cols
    if blocks:
        doc["blocks"] = blocks
    doc["regular"] = reg["name"] if reg and not reg.get("hidden") else "standard"
    if lineup:
        doc["lineup"] = lineup
    return doc


HEADER = ("# Bumperline programming blocks (see GUIDE.md, \"Programming blocks\").\n"
          "# regular: standard keeps the channel's usual scheduling; a block's name makes that block the regular programming.\n")


def to_text(doc):
    try:
        import yaml
    except ImportError:
        return json.dumps(doc, indent=2, ensure_ascii=False)

    class Dumper(yaml.SafeDumper):
        pass

    def _str(dumper, data):          # times like 20:00 stay quoted (unquoted they'd read back as a number)
        style = '"' if re.fullmatch(r"\d{1,2}:\d{2}|\d{4}-\d{2}-\d{2}|[Ss]\d+[Ee]\d+|yes|no|on|off|true|false|null", data) else None
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)
    Dumper.add_representer(str, _str)
    return HEADER + yaml.dump(doc, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=120, default_flow_style=False)
