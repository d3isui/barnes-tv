"""Media servers: Jellyfin, Emby and Plex, side by side.

Every channel source says which server it comes from ("server": "jellyfin" | "emby" | "plex"; no field = Jellyfin,
as before), so one channel can mix shows from several servers. Item ids say where an item lives: Jellyfin ids are
unchanged (so existing channels, schedules and caches keep working), Emby ids start with "emby:" and Plex ids with
"plex:". The MediaHub turns an item id back into the right client.

All three clients answer the same questions in the same shapes (Jellyfin's): list_sources(), resolve_source() +
normalize(), item_details() (MediaStreams / MediaSources), stream(), subtitle_bytes(), image_bytes(), identity() and
test(). Emby's API is Jellyfin's ancestor, so its client is a small variation of Jellyfin's; Plex's is translated.
"""
import json
import logging
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import net, __version__, branding
from .jellyfin import Jellyfin, JellyfinError, _safe

log = logging.getLogger("media")

KINDS = ("jellyfin", "emby", "plex")
LABELS = {"jellyfin": "Jellyfin", "emby": "Emby", "plex": "Plex"}
TEXT_SUBS = {"srt", "subrip", "ass", "ssa", "webvtt", "vtt", "mov_text", "smi", "sami", "txt", "text"}


def fs_name(item_id):
    """An item id that's safe as part of a file name everywhere (Windows doesn't allow the ":" of "plex:123")."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(item_id))


def split_id(item_id):
    """("emby"|"plex"|"jellyfin", the id on that server)"""
    s = str(item_id or "")
    for k in ("emby", "plex"):
        if s.startswith(k + ":"):
            return k, s[len(k) + 1:]
    return "jellyfin", s


# ------------------------------------------------------------------------------------------------ Emby
class Emby(Jellyfin):
    """Emby's API is the one Jellyfin grew from: the same items, streams and subtitles, reached under /emby with an
    X-Emby-Token header, and with per-user item queries under /Users/{id}."""
    kind, label, prefix = "emby", "Emby", "emby:"

    def __init__(self, url, api_key, user_id="", timeout=30):
        url = (url or "").rstrip("/")
        if url and not url.lower().endswith("/emby"):
            url += "/emby"
        super().__init__(url, api_key, user_id, timeout)

    def headers(self):
        name = _safe(branding.short()) + " Broadcast"
        return {"X-Emby-Token": self.key, "Accept": "application/json",
                "X-Emby-Authorization": f'MediaBrowser Client="{name}", Device="{name} Server", DeviceId="bumperline-broadcast", '
                                        f'Version="{__version__}"'}

    @property
    def items_path(self):
        return f"/Users/{self.user_id}/Items"

    def _user_param(self, params):
        pass                                       # the user is in the path

    def libraries(self):
        views = self.get(f"/Users/{self.user_id}/Views") or {}
        return [{"id": v["Id"], "name": v["Name"], "kind": v.get("CollectionType", "")}
                for v in views.get("Items", []) if v.get("CollectionType") in (None, "", "movies", "tvshows", "musicvideos",
                                                                                "homevideos", "mixed", "boxsets")]

    def tags(self):
        try:
            res = self.get("/Tags", UserId=self.user_id, Recursive="true", IncludeItemTypes="Movie,Series,Episode,MusicVideo") or {}
            return [{"id": t["Name"], "name": t["Name"]} for t in res.get("Items", [])]
        except JellyfinError:
            return super().tags()

    def item_details(self, item_id):
        return self.get(f"/Users/{self.user_id}/Items/{item_id}", Fields="MediaStreams,MediaSources,Path,Studios")


# ------------------------------------------------------------------------------------------------ Plex
PLEX_TYPES = {"movie": "Movie", "episode": "Episode", "clip": "Video"}


class Plex:
    """Plex Media Server, through its JSON API (X-Plex-Token). Libraries are "sections"; items have ratingKeys;
    a video's file is a "part" that streams as-is from /library/parts/..."""
    kind, label, prefix = "plex", "Plex", "plex:"

    def __init__(self, url, token, timeout=30, ffmpeg=None, cache_dir=None):
        self.url = (url or "").rstrip("/")
        self.key = token or ""
        self.timeout = timeout
        self.ffmpeg = ffmpeg or (lambda: "ffmpeg")
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._sections = None

    # ---- plumbing
    def headers(self):
        return {"X-Plex-Token": self.key, "Accept": "application/json", "X-Plex-Client-Identifier": "bumperline-broadcast",
                "X-Plex-Product": _safe(branding.short()) + " Broadcast", "X-Plex-Version": __version__}

    def header_lines(self):
        return f"X-Plex-Token: {self.key}\r\n"

    def get(self, path, **params):
        if not self.url:
            raise JellyfinError("Plex isn't set up (Settings → Media servers)")
        q = {k: v for k, v in params.items() if v not in (None, "")}
        url = self.url + path + (("&" if "?" in path else "?") + urllib.parse.urlencode(q) if q else "")
        req = urllib.request.Request(url, headers=self.headers())
        try:
            with net.urlopen(req, timeout=self.timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            raise JellyfinError(f"Plex: {e.code} {e.reason} for {path}" + (" (check the token)" if e.code == 401 else "")) from e
        except urllib.error.URLError as e:
            raise JellyfinError(f"Cannot reach Plex at {self.url}: {e.reason}") from e
        try:
            return (json.loads(body) if body else {}).get("MediaContainer") or {}
        except ValueError as e:
            raise JellyfinError(f"Plex answered {path} with something that isn't JSON") from e

    def _all(self, path, **params):
        """Every Metadata entry of a list, a page at a time."""
        out, start, size = [], 0, 500
        while True:
            mc = self.get(path, **dict(params, **{"X-Plex-Container-Start": start, "X-Plex-Container-Size": size}))
            batch = mc.get("Metadata") or []
            out += batch
            start += len(batch)
            total = mc.get("totalSize")
            if not batch or len(batch) < size or (total is not None and start >= int(total)):
                return out

    def fetch_bytes(self, url, timeout=15):
        req = urllib.request.Request(url, headers={"X-Plex-Token": self.key})
        with net.urlopen(req, timeout=timeout) as r:
            return r.read()

    # ---- server
    def system_info(self):
        mc = self.get("/")
        return {"ServerName": mc.get("friendlyName"), "Version": mc.get("version"), "Id": mc.get("machineIdentifier"),
                "OperatingSystem": mc.get("platform")}

    def users(self):
        return []                                   # a Plex token is one account

    def identity(self):
        i = self.system_info()
        return i.get("Id"), i.get("ServerName")

    def test(self):
        i = self.system_info()
        libs = self.libraries()
        return {"server": i.get("ServerName"), "version": i.get("Version"), "os": i.get("OperatingSystem"), "users": [],
                "libraries": [x["name"] for x in libs]}

    # ---- browsing
    def sections(self):
        if self._sections is None:
            self._sections = [d for d in self.get("/library/sections").get("Directory") or [] if d.get("type") in ("movie", "show")]
        return self._sections

    def libraries(self):
        return [{"id": str(d["key"]), "name": d.get("title") or "?", "kind": {"movie": "movies", "show": "tvshows"}[d["type"]]}
                for d in self.sections()]

    def _filters(self, field):
        """{name: [(section, fastKey)]} for genre / studio / label across the movie and TV libraries."""
        out = {}
        for sec in self.sections():
            for d in self.get(f"/library/sections/{sec['key']}/{field}").get("Directory") or []:
                name = d.get("title")
                if name:
                    fast = d.get("fastKey") or f"/library/sections/{sec['key']}/all?{field}={urllib.parse.quote(str(d.get('key')))}"
                    out.setdefault(name, []).append((sec, fast))
        return out

    def genres(self):
        return [{"id": n, "name": n} for n in self._filters("genre")]

    def studios(self):
        return [{"id": n, "name": n} for n in self._filters("studio")]

    def tags(self):
        return [{"id": n, "name": n} for n in self._filters("label")]

    def collections(self):
        out = []
        for sec in self.sections():
            out += [{"id": str(m["ratingKey"]), "name": m.get("title") or "?"} for m in self._all(f"/library/sections/{sec['key']}/collections")]
        return out

    def playlists(self):
        return [{"id": str(m["ratingKey"]), "name": m.get("title") or "?"} for m in self._all("/playlists", playlistType="video")]

    def series(self, search=""):
        out = []
        for sec in self.sections():
            if sec["type"] == "show":
                out += [{"id": str(m["ratingKey"]), "name": (m.get("title") or "?") + (f" ({m['year']})" if m.get("year") else "")}
                        for m in self._all(f"/library/sections/{sec['key']}/all", type=2, title=search or None)]
        return sorted(out, key=lambda r: r["name"].lower())

    def list_sources(self, kind, search=""):
        fn = {"library": self.libraries, "genre": self.genres, "studio": self.studios, "tag": self.tags,
              "collection": self.collections, "playlist": self.playlists}.get(kind)
        if kind == "series":
            return self.series(search)
        if not fn:
            raise JellyfinError(f"Unknown source type {kind}")
        res = fn()
        if search:
            res = [r for r in res if search.lower() in r["name"].lower()]
        return sorted(res, key=lambda r: r["name"].lower())

    # ---- resolving sources
    def episodes_of(self, rating_key):
        eps = self._all(f"/library/metadata/{rating_key}/allLeaves")
        return sorted(eps, key=lambda m: (m.get("parentIndex") or 0, m.get("index") or 0))

    def _expand(self, items, depth=0):
        out = []
        for m in items:
            t = m.get("type")
            if t in PLEX_TYPES:
                out.append(m)
            elif t in ("show", "season"):
                out += self.episodes_of(m["ratingKey"])
            elif t in ("collection", "playlist") and depth < 3:
                kids = self._all(f"/library/collections/{m['ratingKey']}/children") if t == "collection" \
                    else self._all(f"/playlists/{m['ratingKey']}/items")
                out += self._expand(kids, depth + 1)
        return out

    def resolve_source(self, src, item_types):
        kind, sid, name = src.get("type"), str(src.get("id") or ""), src.get("name")
        if kind == "library":
            sec = next((s for s in self.sections() if str(s["key"]) == sid), None)
            if not sec:
                raise JellyfinError(f"Plex has no library {name or sid}")
            return self._all(f"/library/sections/{sid}/all", type=1 if sec["type"] == "movie" else 4)
        if kind == "series":
            return self.episodes_of(sid)
        if kind == "collection":
            return self._expand(self._all(f"/library/collections/{sid}/children"))
        if kind == "playlist":
            return self._expand(self._all(f"/playlists/{sid}/items"))
        if kind in ("genre", "tag", "studio"):
            field = {"genre": "genre", "tag": "label", "studio": "studio"}[kind]
            out = []
            for sec, fast in self._filters(field).get(name or sid, []):
                out += self._expand(self._all(fast))
            return out
        raise JellyfinError(f"Unknown source type {kind}")

    def normalize(self, m):
        t = PLEX_TYPES.get(m.get("type"), m.get("type") or "")
        is_ep = t == "Episode"
        media = (m.get("Media") or [{}])[0]
        part = (media.get("Part") or [{}])[0]
        dur = (m.get("duration") or media.get("duration") or part.get("duration") or 0) / 1000
        rk = str(m.get("ratingKey"))
        return {
            "id": "plex:" + rk,
            "type": t,
            "title": (m.get("grandparentTitle") if is_ep else m.get("title")) or "Untitled",
            "episode_title": m.get("title") if is_ep else "",
            "series_id": "plex:" + str(m["grandparentRatingKey"]) if is_ep and m.get("grandparentRatingKey") else "",
            "season": m.get("parentIndex"),
            "episode": m.get("index") if is_ep else None,
            "year": m.get("year"),
            "artists": [],
            "overview": (m.get("summary") or "")[:600],
            "genres": [g.get("tag") for g in (m.get("Genre") or []) if g.get("tag")][:4],
            "rating": m.get("contentRating") or "",
            "duration": round(dur, 3),
            "premiere": (m.get("originallyAvailableAt") or "")[:10],
            "image_id": "plex:" + rk,
            "path": part.get("file") or "",
            "part": part.get("key") or "",
            "location": "" if part.get("key") else "Virtual",
            "chapters": [],
        }

    def item_details(self, rating_key):
        """The item in Jellyfin's shape: MediaStreams (Type / Index / Language / Codec / IsDefault / IsForced / IsExternal /
        IsTextSubtitleStream / DisplayTitle / VideoRange), MediaSources [{Id}], Path, Studios."""
        m = (self.get(f"/library/metadata/{rating_key}", includeChapters=1).get("Metadata") or [{}])[0]
        media = (m.get("Media") or [{}])[0]
        part = (media.get("Part") or [{}])[0]
        streams, ext = [], 0
        for s in part.get("Stream") or []:
            kind = {1: "Video", 2: "Audio", 3: "Subtitle"}.get(int(s.get("streamType") or 0))
            if not kind:
                continue
            external = s.get("index") is None
            if external:
                ext += 1
            codec = (s.get("codec") or "").lower()
            trc = (s.get("colorTrc") or "").lower()
            streams.append({
                "Type": kind, "Index": 1000 + ext if external else int(s["index"]), "Codec": codec,
                "Language": (s.get("languageCode") or s.get("languageTag") or "").lower(),
                "IsDefault": bool(s.get("default") or s.get("selected")), "IsForced": bool(s.get("forced")),
                "IsExternal": external, "IsTextSubtitleStream": kind == "Subtitle" and codec in TEXT_SUBS,
                "DisplayTitle": s.get("extendedDisplayTitle") or s.get("displayTitle") or s.get("title") or "",
                "VideoRange": "HDR" if (s.get("DOVIPresent") or trc in ("smpte2084", "arib-std-b67")) else "SDR",
                "PlexKey": s.get("key") or "", "Channels": s.get("channels")})
        chapters = [{"StartPositionTicks": int((c.get("startTimeOffset") or 0) * 1e4)} for c in m.get("Chapter") or []]
        return {"Id": str(rating_key), "Name": m.get("title"), "Path": part.get("file") or "", "MediaStreams": streams,
                "MediaSources": [{"Id": str(part.get("id") or rating_key)}], "PartKey": part.get("key") or "",
                "ProductionYear": m.get("year"), "Studios": [{"Name": m["studio"]}] if m.get("studio") else [],
                "Chapters": chapters}

    # ---- media
    def stream(self, rating_key, item=None):
        key = (item or {}).get("part") or self.item_details(rating_key).get("PartKey")
        if not key:
            raise JellyfinError("Plex has no file for this item")
        return self.url + key, self.header_lines()

    def subtitle_bytes(self, rating_key, info, sub, fmt):
        """A sidecar subtitle file comes straight from Plex. Plex can't hand out a subtitle track that's inside the
        video file, so those are pulled out with ffmpeg in the background (once; cached) and show from then on."""
        if sub.get("key"):
            return self.fetch_bytes(self.url + sub["key"] + ("&" if "?" in sub["key"] else "?") + "encoding=utf-8", timeout=30)
        if not self.cache_dir:
            raise JellyfinError("Plex can't serve subtitles that are inside the video file")
        out = self.cache_dir / f"plex-{rating_key}-{sub['index']}.{fmt}"
        if out.is_file() and out.stat().st_size:
            return out.read_bytes()
        _extract(self, rating_key, sub["index"], fmt, out)
        raise JellyfinError("taking the subtitles out of the video file (Plex can't send them separately); "
                            "they show from the next time this plays")

    def image_bytes(self, rating_key, h, wide=False):
        """The poster, or with wide the background art (an episode's own thumbnail is already a wide still)."""
        if wide:
            for path, w in ((f"/library/metadata/{rating_key}/art", int(h * 16 / 9)),):
                try:
                    q = urllib.parse.urlencode({"width": w, "height": int(h), "minSize": 1, "upscale": 1, "url": path})
                    return self.fetch_bytes(f"{self.url}/photo/:/transcode?{q}")
                except Exception:
                    pass
        thumb = f"/library/metadata/{rating_key}/thumb"
        try:
            q = urllib.parse.urlencode({"width": int(h * (16 / 9 if wide else 2 / 3)), "height": int(h), "minSize": 1,
                                        "upscale": 1, "url": thumb})
            return self.fetch_bytes(f"{self.url}/photo/:/transcode?{q}")
        except Exception:
            return self.fetch_bytes(self.url + thumb)


_extracting = {}
_ext_lock = threading.Lock()


def _extract(plex, rating_key, index, fmt, out):
    """Pull one embedded subtitle track out of a Plex video with ffmpeg, in the background (one at a time per track)."""
    key = str(out)
    with _ext_lock:
        if _extracting.get(key, 0) > time.time() - 3600:
            return
        _extracting[key] = time.time()

    def run():
        try:
            url, headers = plex.stream(rating_key)
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.name + ".part")
            r = subprocess.run([plex.ffmpeg(), "-v", "error", "-y", "-headers", headers, "-i", url, "-map", f"0:{int(index)}",
                                "-f", "ass" if fmt == "ass" else "srt", str(tmp)], capture_output=True, timeout=1800)
            if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size:
                tmp.replace(out)
                log.info("took subtitle track %s out of Plex item %s", index, rating_key)
            else:
                log.warning("couldn't take subtitles out of Plex item %s: %s", rating_key, r.stderr[-300:].decode("utf-8", "replace"))
                tmp.unlink(missing_ok=True)
        except Exception as e:
            log.warning("couldn't take subtitles out of Plex item %s: %s", rating_key, e)
    threading.Thread(target=run, daemon=True, name="plex-subs").start()


# ------------------------------------------------------------------------------------------------ the hub
class MediaHub:
    """The connected media servers, built from the settings, and routing by item id / source."""

    def __init__(self, store, ffmpeg=None):
        self.store = store
        self.ffmpeg = ffmpeg
        self._cache = {}

    def creds(self, kind):
        s = self.store.settings
        if kind == "plex":
            return (s.get("plex_url") or "").strip(), (s.get("plex_token") or "").strip(), ""
        return ((s.get(f"{kind}_url") or "").strip(), (s.get(f"{kind}_api_key") or "").strip(), s.get(f"{kind}_user_id") or "")

    def configured(self):
        """The servers that are set up, in order: Jellyfin, Emby, Plex."""
        return [k for k in KINDS if all(self.creds(k)[:2])]

    def any(self):
        return bool(self.configured())

    def client(self, kind="jellyfin"):
        kind = kind if kind in KINDS else "jellyfin"
        c = self.creds(kind)
        hit = self._cache.get(kind)
        if hit and hit[0] == c:
            return hit[1]
        if kind == "plex":
            cli = Plex(c[0], c[1], ffmpeg=self.ffmpeg, cache_dir=self.store.data_dir / "cache" / "subs")
        else:
            cli = (Emby if kind == "emby" else Jellyfin)(c[0], c[1], c[2])
        self._cache[kind] = (c, cli)
        return cli

    def for_item(self, item_id):
        kind, raw = split_id(item_id)
        return self.client(kind), raw

    def source_client(self, src):
        kind = (src or {}).get("server") or "jellyfin"
        if kind not in KINDS:
            raise JellyfinError(f"Unknown media server {kind}")
        if kind not in self.configured():
            raise JellyfinError(f"{LABELS[kind]} isn't set up any more (Settings → Media servers), so "
                                f"“{(src or {}).get('name') or (src or {}).get('id')}” can't be read")
        return self.client(kind)

    # ---- one call each for the rest of the app
    def resolve(self, src, types):
        """[(normalized item, raw)] for a channel source."""
        cli = self.source_client(src)
        return [(cli.normalize(raw), raw) for raw in cli.resolve_source(src, types)]

    def details(self, item_id):
        cli, raw = self.for_item(item_id)
        return cli.item_details(raw)

    def stream(self, item):
        """(address ffmpeg reads the original file from, HTTP header lines)"""
        cli, raw = self.for_item(item["id"])
        return cli.stream(raw, item)

    def subtitle_bytes(self, item, info, sub, fmt):
        cli, raw = self.for_item(item["id"])
        return cli.subtitle_bytes(raw, info, sub, fmt)

    def image_bytes(self, item_id, h, wide=False):
        cli, raw = self.for_item(item_id)
        return cli.image_bytes(raw, h, wide) if wide else cli.image_bytes(raw, h)

    def servers(self):
        """[{kind, label}] of the connected servers (for the source picker and the status panel)."""
        return [{"kind": k, "label": LABELS[k]} for k in self.configured()]

