"""Minimal Jellyfin REST client (standard library only)."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from . import net, __version__, branding


def _safe(text):
    """Header-safe ASCII (Jellyfin's auth header can't carry quotes, commas or non-ASCII)."""
    return "".join(c for c in str(text) if c.isascii() and c not in '",=\r\n').strip() or "Bumperline"

ITEM_FIELDS = "Path,Genres,Overview,PremiereDate,OfficialRating,ProductionYear,ParentId,Chapters"
PLAYABLE = {"Movie", "Episode", "MusicVideo", "Video"}


class JellyfinError(Exception):
    """Any media server problem (Jellyfin, Emby or Plex): can't reach it, refused, not set up..."""
    pass


class Jellyfin:
    kind, label, prefix = "jellyfin", "Jellyfin", ""     # prefix: what this server's item ids start with in pools
    items_path = "/Items"

    def __init__(self, url, api_key, user_id="", timeout=30):
        self.url = (url or "").rstrip("/")
        self.key = api_key or ""
        self._user_id = user_id or ""
        self.timeout = timeout

    # ---------- plumbing ----------
    @property
    def auth_header(self):
        return (f'MediaBrowser Client="{_safe(branding.short())} Broadcast", Device="{_safe(branding.short())} Broadcast Server", '
                f'DeviceId="jellyfin-broadcast", Version="{__version__}", Token="{self.key}"')

    def headers(self):
        return {"Authorization": self.auth_header, "Accept": "application/json"}

    def header_lines(self):
        """The auth headers for ffmpeg's -headers."""
        return "".join(f"{k}: {v}\r\n" for k, v in self.headers().items() if k != "Accept")

    def _request(self, path, params=None, method="GET"):
        if not self.url:
            raise JellyfinError(f"{self.label} isn't set up (Settings → Media servers)")
        q = {k: v for k, v in (params or {}).items() if v not in (None, "", [])}
        url = f"{self.url}{path}"
        if q:
            url += "?" + urllib.parse.urlencode(q, doseq=False)
        req = urllib.request.Request(url, method=method, headers=self.headers())
        try:
            with net.urlopen(req, timeout=self.timeout) as r:
                body = r.read()
                return json.loads(body) if body else None
        except urllib.error.HTTPError as e:
            raise JellyfinError(f"{self.label}: {e.code} {e.reason} for {path}") from e
        except urllib.error.URLError as e:
            raise JellyfinError(f"Cannot reach {self.label} at {self.url}: {e.reason}") from e

    def get(self, path, **params):
        return self._request(path, params)

    # ---------- server / users ----------
    def system_info(self):
        return self.get("/System/Info")

    def users(self):
        return self.get("/Users") or []

    @property
    def user_id(self):
        if not self._user_id:
            users = self.users()
            admin = [u for u in users if (u.get("Policy") or {}).get("IsAdministrator")]
            pick = (admin or users or [None])[0]
            if not pick:
                raise JellyfinError(f"No {self.label} users found")
            self._user_id = pick["Id"]
        return self._user_id

    # ---------- browsing ----------
    def items(self, **params):
        """Paged /Items query; returns every matching item."""
        self._user_param(params)
        params.setdefault("Fields", ITEM_FIELDS)
        params.setdefault("EnableUserData", "false")
        params.setdefault("EnableImageTypes", "Primary,Thumb,Backdrop")
        params.setdefault("ImageTypeLimit", 1)
        out, start, page = [], 0, 1000
        while True:
            res = self.get(self.items_path, StartIndex=start, Limit=page, **params) or {}
            batch = res.get("Items", [])
            out += batch
            start += len(batch)
            if not batch or start >= res.get("TotalRecordCount", 0):
                return out

    def _user_param(self, params):
        params.setdefault("userId", self.user_id)

    def libraries(self):
        try:
            views = self.get("/UserViews", userId=self.user_id) or {}
        except JellyfinError:
            views = self.get(f"/Users/{self.user_id}/Views") or {}
        return [{"id": v["Id"], "name": v["Name"], "kind": v.get("CollectionType", "")}
                for v in views.get("Items", []) if v.get("CollectionType") in (None, "", "movies", "tvshows",
                                                                                "musicvideos", "homevideos", "mixed",
                                                                                "boxsets")]

    def _named(self, path, **params):
        res = self.get(path, userId=self.user_id, Recursive="true", **params) or {}
        return [{"id": i.get("Id", i["Name"]), "name": i["Name"]} for i in res.get("Items", [])]

    def genres(self):
        return self._named("/Genres", IncludeItemTypes="Movie,Series,MusicVideo")

    def studios(self):
        return self._named("/Studios", IncludeItemTypes="Movie,Series")

    def tags(self):
        res = self.get("/Items/Filters", userId=self.user_id, IncludeItemTypes="Movie,Series,Episode,MusicVideo") or {}
        return [{"id": t, "name": t} for t in res.get("Tags", [])]

    def collections(self):
        return [{"id": i["Id"], "name": i["Name"]} for i in
                self.items(IncludeItemTypes="BoxSet", Recursive="true", Fields="", EnableImageTypes="")]

    def playlists(self):
        return [{"id": i["Id"], "name": i["Name"]} for i in
                self.items(IncludeItemTypes="Playlist", Recursive="true", Fields="", EnableImageTypes="")]

    def series(self, search=""):
        return [{"id": i["Id"], "name": i["Name"] + (f" ({i['ProductionYear']})" if i.get("ProductionYear") else "")}
                for i in self.items(IncludeItemTypes="Series", Recursive="true", SearchTerm=search or None,
                                    Fields="", EnableImageTypes="", SortBy="SortName")]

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

    # ---------- resolving sources into playable items ----------
    def episodes_of(self, series_id):
        return self.items(ParentId=series_id, Recursive="true", IncludeItemTypes="Episode",
                          SortBy="ParentIndexNumber,IndexNumber,SortName")

    def _expand(self, items, depth=0):
        out = []
        for it in items:
            t = it.get("Type")
            if t in PLAYABLE:
                out.append(it)
            elif t in ("Series", "Season"):
                out += self.episodes_of(it["Id"])
            elif t in ("BoxSet", "Folder", "CollectionFolder", "Playlist") and depth < 3:
                out += self._expand(self.items(ParentId=it["Id"]), depth + 1)
        return out

    def resolve_source(self, src, item_types):
        kind, sid, name = src.get("type"), src.get("id"), src.get("name")
        types = ",".join(item_types or ["Movie", "Episode"])
        if kind == "library":
            return self.items(ParentId=sid, Recursive="true", IncludeItemTypes=types)
        if kind == "series":
            return self.episodes_of(sid)
        if kind == "collection":
            return self._expand(self.items(ParentId=sid))
        if kind == "playlist":
            res = self.get(f"/Playlists/{sid}/Items", userId=self.user_id, Fields=ITEM_FIELDS) or {}
            return self._expand(res.get("Items", []))
        if kind in ("genre", "tag", "studio"):
            key = {"genre": "Genres", "tag": "Tags", "studio": "Studios"}[kind]
            top = self.items(Recursive="true", IncludeItemTypes="Movie,Series,MusicVideo,Video", **{key: name or sid})
            return self._expand(top)
        raise JellyfinError(f"Unknown source type {kind}")

    def item_details(self, item_id):
        try:
            return self.get(f"/Items/{item_id}", userId=self.user_id, Fields="MediaStreams,MediaSources,Path,Studios")
        except JellyfinError:
            return self.get(f"/Users/{self.user_id}/Items/{item_id}")

    # ---------- URLs ----------
    def stream_url(self, item_id):
        return f"{self.url}/Videos/{item_id}/stream?static=true"

    def subtitle_url(self, item_id, source_id, index, fmt="srt"):
        """A subtitle track as a text file (Jellyfin extracts / converts it; works for embedded and sidecar files)."""
        return f"{self.url}/Videos/{item_id}/{source_id or item_id}/Subtitles/{index}/Stream.{fmt}"

    def image_url(self, item_id, kind="Primary", max_height=360):
        return f"{self.url}/Items/{item_id}/Images/{kind}?maxHeight={max_height}&quality=85"

    def fetch_bytes(self, url, timeout=15):
        req = urllib.request.Request(url, headers={k: v for k, v in self.headers().items() if k != "Accept"})
        with net.urlopen(req, timeout=timeout) as r:
            return r.read()

    # ---------- the common interface the rest of the app uses (see mediaservers.py) ----------
    def normalize(self, raw):
        it = normalize_item(raw)
        if self.prefix:
            it["id"] = self.prefix + it["id"]
            it["image_id"] = self.prefix + it["image_id"]
            if it.get("series_id"):
                it["series_id"] = self.prefix + it["series_id"]
        return it

    def stream(self, raw_id, item=None):
        """(address ffmpeg reads the original file from, its HTTP headers)"""
        return self.stream_url(raw_id), self.header_lines()

    def subtitle_bytes(self, raw_id, info, sub, fmt):
        return self.fetch_bytes(self.subtitle_url(raw_id, info.get("source_id"), sub["index"], fmt), timeout=30)

    def image_bytes(self, raw_id, h, wide=False):
        """The poster, or with wide a landscape picture: the backdrop, else the "thumb", else the primary image (which
        for an episode is already a wide still)."""
        if wide:
            for kind in ("Backdrop", "Thumb"):
                try:
                    return self.fetch_bytes(self.image_url(raw_id, kind, h))
                except Exception:
                    pass
        return self.fetch_bytes(self.image_url(raw_id, "Primary", h))

    def identity(self):
        """(server id, server name): tells two servers apart (channel sharing)."""
        info = self.system_info() or {}
        return info.get("Id"), info.get("ServerName")

    def test(self):
        info = self.system_info() or {}
        users = [{"id": u["Id"], "name": u["Name"], "admin": (u.get("Policy") or {}).get("IsAdministrator")} for u in self.users()]
        return {"server": info.get("ServerName"), "version": info.get("Version"),
                "os": info.get("OperatingSystem") or info.get("OperatingSystemDisplayName"), "users": users}


def normalize_item(it):
    """Reduce a Jellyfin item to what the scheduler needs."""
    dur = (it.get("RunTimeTicks") or 0) / 1e7
    is_ep = it.get("Type") == "Episode"
    return {
        "id": it["Id"],
        "type": it.get("Type"),
        "title": (it.get("SeriesName") if is_ep and it.get("SeriesName") else it.get("Name")) or "Untitled",
        "episode_title": it.get("Name") if is_ep else "",
        "series_id": it.get("SeriesId") or "",
        "season": it.get("ParentIndexNumber"),
        "episode": it.get("IndexNumber"),
        "year": it.get("ProductionYear"),
        "artists": (it.get("Artists") or [])[:3] if it.get("Type") in ("MusicVideo", "Audio") else [],
        "overview": (it.get("Overview") or "")[:600],
        "genres": (it.get("Genres") or [])[:4],
        "rating": it.get("OfficialRating") or "",
        "duration": round(dur, 3),
        "premiere": (it.get("PremiereDate") or "")[:10],
        "image_id": it["Id"] if (it.get("ImageTags") or {}).get("Primary") else (it.get("SeriesId") or it["Id"]),
        "path": it.get("Path") or "",
        "location": it.get("LocationType") or "",
        "chapters": sorted({round((c.get("StartPositionTicks") or 0) / 1e7, 1) for c in it.get("Chapters") or []
                            if 30 < (c.get("StartPositionTicks") or 0) / 1e7 < dur - 30}),
    }


def map_path(path, mappings):
    for m in mappings or []:
        src, dst = m.get("from") or "", m.get("to") or ""
        if src and path.lower().startswith(src.lower()):
            rest = path[len(src):].lstrip("/\\")
            sep = "\\" if os.name == "nt" else "/"
            return dst.rstrip("/\\") + sep + rest.replace("/" if sep == "\\" else "\\", sep)
    return path
