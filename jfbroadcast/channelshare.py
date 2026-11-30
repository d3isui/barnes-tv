"""Sharing a channel: export it to a small file someone else can import on their own server.

Only what's on a channel's Appearance and Scheduling tabs travels: its name, number, look, logo, clock, banners,
subtitle and music-channel settings, sources, order, start times, balancing, time slots and marathons. Commercials,
bumpers and paths to files on this computer stay behind.

YouTube sources work anywhere. Jellyfin sources (libraries, shows, genres...) point at items on the exporter's own
Jellyfin server by id, so they only find anything on a server that uses the same Jellyfin; the file records which
server it came from so the import can say so, and offer to leave them out.
"""
import base64
import binascii
import copy
import json
import time

FORMAT = 1
FIELDS = ("kids", "screen_off_minutes", "number", "name", "group", "sources", "exclude", "item_types", "include_specials",
          "min_minutes", "max_minutes", "order", "no_repeat_show", "slots", "balance", "padding_minutes", "filler_sources",
          "audio_language", "subtitles", "normalize_audio", "logo", "clock", "up_next", "music", "theme", "guide_font",
          "guide_display_font")
SOURCE_LISTS = ("sources", "exclude", "filler_sources")


class ShareError(Exception):
    pass


def _jellyfin(src):
    return (src or {}).get("type") != "youtube"


def _jellyfin_server(app):
    """(id, name) of the Jellyfin server this app uses, or (None, None)."""
    if not app.store.settings.get("jellyfin_api_key"):
        return None, None
    try:
        info = app.sched.jellyfin().system_info() or {}
        return info.get("Id"), info.get("ServerName")
    except Exception:
        return None, None


def export(app, ch, version):
    if ch.get("type") in ("guide", "weather"):
        raise ShareError("The guide and weather channels can't be exported; they build themselves.")
    out = {k: copy.deepcopy(ch[k]) for k in FIELDS if k in ch}
    sid, sname = _jellyfin_server(app) if uses_jellyfin(out) else (None, None)
    doc = {"barnes_channel": FORMAT, "app_version": version, "exported": time.time(), "channel": out,
           "jellyfin": {"id": sid, "name": sname} if uses_jellyfin(out) else None, "logo_png": None, "theme": None}
    logo = app.store.data_dir / "logos" / f"{ch['id']}.png"
    if (ch.get("logo") or {}).get("file") and logo.is_file():
        doc["logo_png"] = base64.b64encode(logo.read_bytes()).decode()
    theme = next((t for t in app.store.custom_themes() if t.get("id") == ch.get("theme")), None)
    if theme:                                     # a theme made in the theme builder travels with the channel
        doc["theme"] = theme
    return doc


def file_name(doc):
    name = "".join(c if c.isalnum() or c in " -_" else "" for c in doc["channel"].get("name") or "channel").strip()
    return f"{name or 'channel'}.barnes-channel.json"


def counts(chd):
    """How many YouTube and Jellyfin sources a channel has, and in which places."""
    yt = jf = 0
    where = set()
    for key in SOURCE_LISTS:
        for s in chd.get(key) or []:
            if _jellyfin(s):
                jf += 1
                where.add({"sources": "programming", "exclude": "never play", "filler_sources": "filler"}[key])
            else:
                yt += 1
    for sl in chd.get("slots") or []:
        for s in sl.get("sources") or []:
            if _jellyfin(s):
                jf += 1
                where.add("marathons" if sl.get("kind") == "marathon" else "time slots")
            else:
                yt += 1
    return {"youtube": yt, "jellyfin": jf, "jellyfin_in": sorted(where)}


def uses_jellyfin(chd):
    return counts(chd)["jellyfin"] > 0


def parse(raw):
    try:
        doc = json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        raise ShareError("That isn't a channel file.")
    if not isinstance(doc, dict) or not isinstance(doc.get("channel"), dict) or "barnes_channel" not in doc:
        raise ShareError("That isn't a channel file from this app.")
    if int(doc.get("barnes_channel") or 0) > FORMAT:
        raise ShareError("That channel was exported by a newer version of the app. Update this server first.")
    if doc.get("logo_png"):
        try:
            png = base64.b64decode(doc["logo_png"], validate=True)
            if not png.startswith(b"\x89PNG"):
                raise ValueError
        except (ValueError, binascii.Error):
            raise ShareError("The logo in that channel file is damaged.")
    return doc


def inspect(app, doc):
    """What importing would do: for the confirmation dialog."""
    chd = doc["channel"]
    c = counts(chd)
    sid, sname = _jellyfin_server(app) if c["jellyfin"] else (None, None)
    theirs = doc.get("jellyfin") or {}
    same = bool(c["jellyfin"] and sid and theirs.get("id") == sid)
    nums = {str(x.get("number")) for x in app.store.channels()}
    want = chd.get("number")
    free = want if want and str(want) not in nums else next_number(app)
    return {"name": chd.get("name") or "Imported channel", "number": want, "number_free": free,
            "number_taken": bool(want) and str(want) in nums, "logo": bool(doc.get("logo_png")),
            "theme": (doc.get("theme") or {}).get("name") or chd.get("theme") or "",
            "youtube": c["youtube"], "jellyfin": c["jellyfin"], "jellyfin_in": c["jellyfin_in"],
            "same_jellyfin": same, "their_jellyfin": theirs.get("name") or "", "our_jellyfin": sname or "",
            "slots": len([s for s in chd.get("slots") or [] if s.get("kind") != "marathon"]),
            "marathons": len([s for s in chd.get("slots") or [] if s.get("kind") == "marathon"]),
            "exported": doc.get("exported"), "app_version": doc.get("app_version"), "kids": bool(chd.get("kids")),
            "music": bool((chd.get("music") or {}).get("enabled"))}


def next_number(app):
    nums = [float(c.get("number") or 0) for c in app.store.channels()] or [1]
    return int(max(nums)) + 1


def import_channel(app, doc, youtube_only=False, number=None):
    chd = {k: copy.deepcopy(doc["channel"][k]) for k in FIELDS if k in doc["channel"]}
    if youtube_only:
        for key in SOURCE_LISTS:
            chd[key] = [s for s in chd.get(key) or [] if not _jellyfin(s)]
        slots = []
        for sl in chd.get("slots") or []:
            sl["sources"] = [s for s in sl.get("sources") or [] if not _jellyfin(s)]
            if sl["sources"]:
                slots.append(sl)
        chd["slots"] = slots
    if number not in (None, ""):
        chd["number"] = number
    elif str(chd.get("number")) in {str(x.get("number")) for x in app.store.channels()}:
        chd["number"] = next_number(app)
    theme = doc.get("theme")
    if theme and theme.get("id"):
        mine = next((t for t in app.store.custom_themes()
                     if t.get("name") == theme.get("name") and t.get("c") == theme.get("c")), None)
        chd["theme"] = (mine or app.store.save_theme(dict(theme, id=None)))["id"]
    elif chd.get("theme"):
        from . import themes
        if chd["theme"] not in themes.THEMES:
            chd.pop("theme")                       # someone's custom theme that didn't come along: station theme
    chd["type"] = "standard"
    chd["enabled"] = True
    logo = chd.setdefault("logo", {})
    logo["file"] = ""
    ch = app.store.add_channel(chd)
    if doc.get("logo_png"):
        p = app.store.data_dir / "logos" / f"{ch['id']}.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(base64.b64decode(doc["logo_png"]))
        ch = app.store.update_channel(ch["id"], {"logo": dict(ch.get("logo") or {}, file=f"{ch['id']}.png")})
    return ch
