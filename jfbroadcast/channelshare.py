"""Sharing a channel: export it to a small file someone else can import on their own server.

Only what's on a channel's Appearance and Scheduling tabs travels: its name, number, look, logo, clock, banners,
subtitle and music-channel settings, sources, order, start times, balancing, time slots and marathons. Commercials,
bumpers and paths to files on this computer stay behind.

YouTube sources work anywhere. Media-server sources (Jellyfin, Emby or Plex libraries, shows, genres...) point at
items on the exporter's own servers by id, so they only find anything on a server connected to the same ones; the file
records which servers they came from so the import can say so, and offer to leave them out.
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
          "guide_display_font", "blocks", "regular_block")
SOURCE_LISTS = ("sources", "exclude", "filler_sources")


class ShareError(Exception):
    pass


def _jellyfin(src):
    return (src or {}).get("type") != "youtube"


def _kinds(chd):
    """The media servers ("jellyfin" / "emby" / "plex") a channel's sources come from."""
    out = set()
    for key in SOURCE_LISTS:
        out |= {(s.get("server") or "jellyfin") for s in chd.get(key) or [] if _jellyfin(s)}
    for sl in chd.get("slots") or []:
        out |= {(s.get("server") or "jellyfin") for s in sl.get("sources") or [] if _jellyfin(s)}
    for b in chd.get("blocks") or []:
        for sg in b.get("segments") or []:
            out |= {(s.get("server") or "jellyfin") for s in sg.get("sources") or [] if _jellyfin(s)}
    return sorted(out)


def _server(app, kind):
    """(id, name) of the media server of this kind this app uses, or (None, None)."""
    if kind not in app.media.configured():
        return None, None
    try:
        return app.media.client(kind).identity()
    except Exception:
        return None, None



def export(app, ch, version):
    if ch.get("type") in ("guide", "weather"):
        raise ShareError("The guide and weather channels can't be exported; they build themselves.")
    out = {k: copy.deepcopy(ch[k]) for k in FIELDS if k in ch}
    servers = {}
    for kind in _kinds(out):
        sid, sname = _server(app, kind)
        servers[kind] = {"id": sid, "name": sname}
    doc = {"bumperline_channel": FORMAT, "app_version": version, "exported": time.time(), "channel": out,
           "jellyfin": servers.get("jellyfin"), "servers": servers, "logo_png": None, "theme": None}
    logo = app.store.data_dir / "logos" / f"{ch['id']}.png"
    if (ch.get("logo") or {}).get("file") and logo.is_file():
        doc["logo_png"] = base64.b64encode(logo.read_bytes()).decode()
    theme = next((t for t in app.store.custom_themes() if t.get("id") == ch.get("theme")), None)
    if theme:                                     # a theme made in the theme builder travels with the channel
        doc["theme"] = theme
    return doc


def file_name(doc):
    name = "".join(c if c.isalnum() or c in " -_" else "" for c in doc["channel"].get("name") or "channel").strip()
    return f"{name or 'channel'}.bumperline-channel.json"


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
    for b in chd.get("blocks") or []:
        for sg in b.get("segments") or []:
            for s in sg.get("sources") or []:
                if _jellyfin(s):
                    jf += 1
                    where.add("programming blocks")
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
    if not isinstance(doc, dict) or not isinstance(doc.get("channel"), dict) or not (doc.get("bumperline_channel") or doc.get("barnes_channel")):   # (files from before the rename)
        raise ShareError("That isn't a channel file from this app.")
    if int(doc.get("bumperline_channel") or doc.get("barnes_channel") or 0) > FORMAT:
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
    from .mediaservers import LABELS
    kinds = _kinds(chd)
    theirs_all = doc.get("servers") or ({"jellyfin": doc["jellyfin"]} if doc.get("jellyfin") else {})
    ours, same = {}, bool(kinds)
    for kind in kinds:
        ours[kind] = _server(app, kind)
        if not (ours[kind][0] and (theirs_all.get(kind) or {}).get("id") == ours[kind][0]):
            same = False
    name = lambda k, n: f"{LABELS.get(k, k)} “{n}”" if n else LABELS.get(k, k)      # noqa: E731
    their_names = ", ".join(name(k, (theirs_all.get(k) or {}).get("name")) for k in kinds)
    our_names = ", ".join(name(k, ours[k][1]) for k in kinds if ours[k][1])
    nums = {str(x.get("number")) for x in app.store.channels()}
    want = chd.get("number")
    free = want if want and str(want) not in nums else next_number(app)
    return {"name": chd.get("name") or "Imported channel", "number": want, "number_free": free,
            "number_taken": bool(want) and str(want) in nums, "logo": bool(doc.get("logo_png")),
            "theme": (doc.get("theme") or {}).get("name") or chd.get("theme") or "",
            "youtube": c["youtube"], "jellyfin": c["jellyfin"], "jellyfin_in": c["jellyfin_in"],
            "same_jellyfin": same, "their_jellyfin": their_names, "our_jellyfin": our_names,
            "servers": [LABELS.get(k, k) for k in kinds],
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
        for b in chd.get("blocks") or []:
            for sg in b.get("segments") or []:
                sg["sources"] = [s for s in sg.get("sources") or [] if not _jellyfin(s)]
            b["segments"] = [sg for sg in b.get("segments") or [] if sg["sources"]]
        slots = []
        for sl in chd.get("slots") or []:
            sl["sources"] = [s for s in sl.get("sources") or [] if not _jellyfin(s)]
            if sl["sources"] or sl.get("block"):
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
