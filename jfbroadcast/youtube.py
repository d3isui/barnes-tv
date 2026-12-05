"""YouTube as a channel source: videos, playlists and whole channels, streamed straight from YouTube (nothing is
downloaded to disk).

yt-dlp does the talking to YouTube. It's run as a separate process (`python -m yt_dlp`), so updating it never needs
a server restart, and YouTube's JavaScript challenges are solved with the Deno runtime that comes with the `deno`
Python package. An optional cookies file (exported from a browser that's signed in to YouTube) is passed along for
age-restricted, members-only and private videos, and for YouTube Premium's higher-bitrate formats.

Items use ids like "yt-dQw4w9WgXcQ" (safe in file names) and type "YouTube".
"""
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from .config import NO_WINDOW

log = logging.getLogger("youtube")

PREFIX = "yt-"
LIST_LIMIT_DEFAULT = 500             # newest videos taken from a channel / playlist (set per source)
_state = {"data_dir": None, "settings": lambda: {}}
_resolved = {}                       # (video id, height) -> (expires, result)
_streams = {}                        # (video id, format id) -> {"url", "headers", "len", "exp", "attempt", "mime"}
_lock = threading.Lock()
_inflight = {}


def init(data_dir, settings_getter):
    _state["data_dir"] = Path(data_dir)
    _state["settings"] = settings_getter


def is_youtube(item_or_id):
    iid = item_or_id.get("id", "") if isinstance(item_or_id, dict) else (item_or_id or "")
    return str(iid).startswith(PREFIX)


def video_id(item_or_id):
    iid = item_or_id.get("id", "") if isinstance(item_or_id, dict) else item_or_id
    return str(iid)[len(PREFIX):]


def cookies_path():
    d = _state["data_dir"]
    return (d / "youtube" / "cookies.txt") if d else None


def has_cookies():
    p = cookies_path()
    return bool(p and p.is_file() and p.stat().st_size > 0)


# ---------------------------------------------------------------- running yt-dlp
def installed():
    """(yt-dlp version or None, JS runtime path or None)"""
    try:
        import yt_dlp.version as v
        ver = v.__version__
    except Exception:
        ver = None
    return ver, js_runtime()


def js_runtime():
    """Deno from the `deno` pip package, else a deno or node on PATH."""
    try:
        import deno
        p = deno.find_deno_bin()
        if p and os.path.isfile(p):
            return ("deno", p)
    except Exception:
        pass
    import shutil
    for name in ("deno", "node"):
        p = shutil.which(name)
        if p:
            return (name, p)
    home = Path.home() / ".deno" / "bin" / ("deno.exe" if os.name == "nt" else "deno")
    if home.is_file():
        return ("deno", str(home))
    return None


def _cmd(args):
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--ignore-config", "--no-cache-dir"]
    rt = js_runtime()
    if rt:
        cmd += ["--js-runtimes", f"{rt[0]}:{rt[1]}"]
    if has_cookies():
        cmd += ["--cookies", str(cookies_path())]
    return cmd + args


def _run(args, timeout):
    kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
    r = subprocess.run(_cmd(args), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, stdin=subprocess.DEVNULL, **kw)
    err = (r.stderr or "").strip().splitlines()
    msg = next((l for l in reversed(err) if "ERROR" in l), err[-1] if err else f"yt-dlp exited with {r.returncode}")
    if r.returncode != 0 and not r.stdout.strip():
        raise YouTubeError(clean_error(msg))
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise YouTubeError("YouTube didn't send anything readable back")
    if not isinstance(out, dict):           # yt-dlp prints "null" when it couldn't get the video
        raise YouTubeError(clean_error(msg) if err or r.returncode else "YouTube didn't return this video")
    return out


class YouTubeError(Exception):
    pass


def clean_error(msg):
    msg = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?", "", msg.strip())
    if "Sign in to confirm" in msg:
        return ("YouTube wants you to sign in to confirm you're not a bot. Add a cookies file under "
                "Settings → YouTube.")
    if "Private video" in msg or "members-only" in msg.lower():
        return msg + " (a cookies file from an account that can see it is needed: Settings → YouTube)"
    return msg[:300]


# ---------------------------------------------------------------- listing a source
_CHANNEL_RE = re.compile(r"^https?://(www\.|m\.)?youtube\.com/(@[^/?#]+|channel/[^/?#]+|c/[^/?#]+|user/[^/?#]+)/?$", re.I)


def normalize_url(url):
    url = (url or "").strip().strip('"')
    if url and not re.match(r"^https?://", url, re.I):
        if url.startswith("@"):
            url = "https://www.youtube.com/" + url
        elif re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
            url = "https://www.youtube.com/watch?v=" + url
        else:
            url = "https://" + url
    m = _CHANNEL_RE.match(url.split("?")[0])
    if m:                                         # a channel's home page: take its uploads ("Videos" tab)
        url = url.split("?")[0].rstrip("/") + "/videos"
    return url


def kind_of(url):
    u = url.lower()
    if "list=" in u and "watch?" not in u:
        return "playlist"
    if re.search(r"youtube\.com/(@|channel/|c/|user/)", u):
        return "channel"
    return "video"


def _item(e, channel=None, channel_id=None, pos=0):
    vid = e.get("id")
    if not vid or not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(vid)):
        return None
    if e.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        return None
    dur = e.get("duration")
    if not dur or dur < 5:
        return None
    ch = e.get("channel") or e.get("uploader") or channel or "YouTube"
    cid = e.get("channel_id") or e.get("uploader_id") or channel_id or ch
    date = str(e.get("upload_date") or e.get("release_date") or "")
    premiere = f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) == 8 else ""
    desc = (e.get("description") or "").strip()
    return {"id": PREFIX + vid, "type": "YouTube", "title": (e.get("title") or vid).strip(), "episode_title": "",
            "series_id": "yt:" + str(cid), "channel": ch, "season": None, "episode": None,
            "year": int(date[:4]) if len(date) == 8 else None,
            "overview": desc[:400] if desc else f"On YouTube from {ch}.", "genres": [], "rating": "",
            "duration": float(dur), "premiere": premiere, "image_id": PREFIX + vid, "path": "", "location": "Remote",
            "chapters": [c.get("start_time") for c in (e.get("chapters") or []) if c.get("start_time")], "pos": pos}


def source_limit(src_or_limit):
    """How many videos to take from a playlist / channel: a number, or 0 for all of them (default 500)."""
    v = src_or_limit.get("limit") if isinstance(src_or_limit, dict) else src_or_limit
    try:
        return max(0, int(v)) if v not in (None, "") else LIST_LIMIT_DEFAULT
    except (TypeError, ValueError):
        return LIST_LIMIT_DEFAULT


def length_filter(items, min_minutes=None, max_minutes=None):
    """(kept, dropped) by the source's own shortest/longest settings (minutes; empty or 0 = no limit)."""
    lo = float(min_minutes or 0) * 60
    hi = float(max_minutes or 0) * 60
    kept = [i for i in items if i["duration"] >= lo and (not hi or i["duration"] <= hi)]
    return kept, len(items) - len(kept)


def list_source(url, limit=None):
    """Every playable video of a YouTube URL, in viewing order (playlists as listed, channels oldest first).
    limit: how many to take (the newest of a channel, the first of a playlist); 0 = all. Returns (title, items, skipped)."""
    url = normalize_url(url)
    limit = source_limit(limit)
    end = ["--playlist-end", str(limit)] if limit else []
    wait = 300 if limit and limit <= 1000 else 1800        # every video of a big channel takes a while to list
    kind = kind_of(url)
    if kind == "video":
        d = _run(["-J", "--no-playlist", url], timeout=90)
        it = _item(d)
        return d.get("title") or url, ([it] if it else []), (0 if it else 1)
    d = _run(["-J", "--flat-playlist", *end, url], timeout=wait)
    entries = d.get("entries") or []
    # a channel URL that still came back as a list of tabs: use its Videos tab
    if entries and all((e.get("_type") == "playlist" or e.get("ie_key") == "YoutubeTab") and not e.get("duration")
                       for e in entries if e):
        vids = next((e for e in entries if e and "videos" in str(e.get("url", "")).lower()), entries[0])
        d = _run(["-J", "--flat-playlist", *end, vids.get("url")], timeout=wait)
        entries = d.get("entries") or []
    owner, owner_id = d.get("channel") or d.get("uploader"), d.get("channel_id") or d.get("uploader_id")
    items, skipped = [], 0
    for n, e in enumerate(entries):
        it = _item(e or {}, owner, owner_id, n)
        if it:
            items.append(it)
        else:
            skipped += 1
    if kind == "channel":
        items.reverse()                               # uploads come newest first: play a channel oldest first
        for n, it in enumerate(items):
            it["pos"] = n
    title = d.get("title") or owner or url
    title = re.sub(r"\s*-\s*Videos$", "", title)
    return title, items, skipped


# ---------------------------------------------------------------- playing a video
FORMAT = ("bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={h}][vcodec^=avc1]+ba/"
          "bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b")


def _expiry(u):
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
        return float(q.get("expire", [0])[0]) or time.time() + 3 * 3600
    except Exception:
        return time.time() + 3 * 3600


def _headers(h):
    h = dict(h or {})
    return "".join(f"{k}: {v}\r\n" for k, v in h.items() if k.lower() in ("user-agent", "referer", "origin", "cookie",
                                                                              "accept", "accept-language"))


# YouTube hands out its streams through several "players" (the website, the TV app, the phone site...). A stream
# address from one of them is sometimes refused (HTTP 403) while another's works, so a retry asks another player.
# None = yt-dlp's own choice (usually the best); yt-dlp skips any that can't be used with a cookies file.
CLIENTS = (None, "tv", "web_safari", "mweb")
# lookups that fail like this won't work with another player either
PERMANENT = ("private video", "video unavailable", "has been removed", "members-only", "join this channel",
             "confirm your age", "copyright", "not available in your country", "this live event", "premieres in")


def _client_args(attempt):
    c = CLIENTS[attempt % len(CLIENTS)]
    return ["--extractor-args", f"youtube:player_client={c}"] if c else []


def client_name(attempt):
    return CLIENTS[attempt % len(CLIENTS)] or "yt-dlp's choice"


def _clen(fmt):
    """A format's size in bytes, from yt-dlp or the address itself (clen=)."""
    n = fmt.get("filesize")
    if not n:
        try:
            n = int(urllib.parse.parse_qs(urllib.parse.urlparse(fmt.get("url") or "").query).get("clen", [0])[0])
        except (ValueError, TypeError):
            n = 0
    return int(n or 0) or None


def resolve(item_or_id, height=720, attempt=0):
    """Stream addresses for a video: {"video": url, "audio": url or None, "headers": str, "title": ...}.
    Cached until shortly before YouTube's links expire; concurrent calls for the same video share one lookup.
    `attempt` > 0 (a retry after the stream was refused) asks another of YouTube's players. A lookup that fails for
    a reason another player could get around is tried once more that way before giving up."""
    vid = video_id(item_or_id) if is_youtube(item_or_id) else str(item_or_id)
    try:
        return _resolve(vid, height, attempt)
    except YouTubeError as e:
        if any(p in str(e).lower() for p in PERMANENT):
            raise
        log.info("looking up YouTube video %s with %s failed (%s); asking %s instead", vid, client_name(attempt), e,
                 client_name(attempt + 1))
        return _resolve(vid, height, attempt + 1)


def _resolve(vid, height, attempt):
    key = (vid, int(height))
    with _lock:
        hit = _resolved.get(key)
        if hit and hit[0] > time.time() + 600 and hit[1].get("attempt", 0) >= attempt:
            return hit[1]
        ev = _inflight.get(key)
        owner = ev is None
        if owner:
            ev = _inflight[key] = threading.Event()
    if not owner:
        ev.wait(240)
        with _lock:
            hit = _resolved.get(key)
        if hit:
            return hit[1]
        raise YouTubeError("looking up the video took too long")
    try:
        d = _run(["-J", "--no-playlist", "-f", FORMAT.format(h=int(height))] + _client_args(attempt) +
                 ["https://www.youtube.com/watch?v=" + vid], timeout=90)
        fmts = d.get("requested_formats") or [d]
        v = fmts[0]
        a = fmts[1] if len(fmts) > 1 else None
        if not v.get("url"):
            raise YouTubeError("YouTube didn't give a playable stream for this video")
        out = {"video": v["url"], "audio": a["url"] if a else None, "headers": _headers(v.get("http_headers") or d.get("http_headers")),
               "audio_headers": _headers((a or {}).get("http_headers")), "title": d.get("title"),
               "format": "+".join(str(f.get("format_id")) for f in fmts), "height": v.get("height"),
               "language": (d.get("language") or "").lower(), "subs": _sub_tracks(d),
               "artist": d.get("artist") or ", ".join(d.get("artists") or []) or None, "track": d.get("track"),
               "album": d.get("album"), "release_year": d.get("release_year"),
               "sub_headers": dict(d.get("http_headers") or {}), "duration": d.get("duration"),
               "v_fmt": str(v.get("format_id")), "a_fmt": str(a.get("format_id")) if a else None, "attempt": attempt}
        exp = min(_expiry(out["video"]), time.time() + 5 * 3600)
        with _lock:
            _resolved[key] = (exp, out)
            # what the relay needs to fetch these streams (and to fetch them again if YouTube refuses)
            for f in (v, a):
                if f:
                    _streams[(vid, str(f.get("format_id")))] = {
                        "url": f["url"], "headers": dict(f.get("http_headers") or d.get("http_headers") or {}),
                        "len": _clen(f), "exp": _expiry(f["url"]), "attempt": attempt,
                        "mime": ("audio/" if f is a or f.get("vcodec") == "none" else "video/") + (f.get("ext") or "mp4")}
            if len(_resolved) > 300:
                for k in sorted(_resolved, key=lambda k: _resolved[k][0])[:100]:
                    _resolved.pop(k, None)
        return out
    finally:
        with _lock:
            _inflight.pop(key, None)
        ev.set()


# ---------------------------------------------------------------- subtitles and captions
def _set_query(url, **params):
    p = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if k not in params]
    q += [(k, v) for k, v in params.items() if v is not None]
    return urllib.parse.urlunsplit(p._replace(query=urllib.parse.urlencode(q)))


def _track_url(fmts):
    fmts = [f for f in fmts or [] if f.get("url")]
    f = next((f for f in fmts if f.get("ext") == "json3"), fmts[0] if fmts else None)
    return f and f["url"]


def _sub_tracks(d):
    """The video's caption tracks: the uploader's own ("manual") and YouTube's automatic speech-to-text in the video's
    language ("auto"). YouTube also offers machine translations of any track (the `tlang` parameter), made on request."""
    out = []
    for lang, fmts in (d.get("subtitles") or {}).items():
        url = _track_url(fmts)
        if url and lang != "live_chat":
            out.append({"lang": lang.lower(), "kind": "manual", "name": (fmts[0].get("name") or lang), "url": url})
    for lang, fmts in (d.get("automatic_captions") or {}).items():
        url = _track_url(fmts)
        # the original speech-to-text track is the one that isn't a translation (no tlang in its address)
        if url and "tlang=" not in url.split("?", 1)[-1]:
            out.append({"lang": re.sub(r"-orig$", "", lang.lower()), "kind": "auto",
                        "name": (fmts[0].get("name") or lang), "url": url})
    seen, uniq = set(), []
    for t in out:                       # "en" and "en-orig" can both be the same original track
        if (t["kind"], t["lang"]) not in seen:
            seen.add((t["kind"], t["lang"]))
            uniq.append(t)
    return uniq


def _srt_time(ms):
    ms = max(0, int(ms))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def json3_to_srt(data, rolling=False):
    """YouTube's caption format (json3) as SRT. Automatic captions arrive a line at a time; `rolling` shows them the
    way TV captions roll up: the line before stays above the new one until it would have gone anyway."""
    d = json.loads(data)
    cues = []
    for ev in d.get("events") or []:
        segs = ev.get("segs")
        if not segs or "tStartMs" not in ev:
            continue
        text = re.sub(r"[ \t]+", " ", "".join(s.get("utf8", "") for s in segs)).strip()
        start = int(ev["tStartMs"])
        end = start + int(ev.get("dDurationMs") or 0)
        if text and end > start:
            cues.append((start, end, text))
    if not cues:
        raise YouTubeError("the captions are empty")
    out = []
    for i, (s, e, t) in enumerate(cues):
        nxt = cues[i + 1][0] if i + 1 < len(cues) else None
        end = min(e, nxt) if nxt and nxt > s else e
        if rolling and i and cues[i - 1][1] > s and "\n" not in t:
            t = cues[i - 1][2].split("\n")[-1] + "\n" + t
        out.append(f"{len(out) + 1}\n{_srt_time(s)} --> {_srt_time(max(end, s + 200))}\n{t}\n")
    return "\n".join(out)


def caption_srt(track, tlang=None, headers=None):
    """Download one caption track (optionally machine-translated into `tlang`) and return it as SRT text."""
    import urllib.request
    from . import net
    url = _set_query(track["url"], fmt="json3", tlang=tlang)
    req = urllib.request.Request(url, headers={k: v for k, v in (headers or {}).items()
                                               if k.lower() in ("user-agent", "accept-language")})
    with net.urlopen(req, timeout=20) as r:
        data = r.read()
    if not data.strip():
        raise YouTubeError("YouTube sent empty captions (it sometimes refuses them; try again later)")
    return json3_to_srt(data, rolling=track.get("kind") == "auto")


def forget(item_or_id):
    """Drop a video's looked-up links (at every height), so the next play asks YouTube again: after a stall, the
    links may have expired or the server they point at gone bad."""
    vid = video_id(item_or_id) if is_youtube(item_or_id) else str(item_or_id)
    with _lock:
        for key in [k for k in _resolved if k[0] == vid]:
            _resolved.pop(key, None)
        for key in [k for k in _streams if k[0] == vid]:
            _streams.pop(key, None)


def cached(item_or_id, height=720):
    """A lookup already done (and not expired), or None. Never asks YouTube."""
    vid = video_id(item_or_id) if is_youtube(item_or_id) else str(item_or_id)
    with _lock:
        hit = _resolved.get((vid, int(height)))
    return hit[1] if hit and hit[0] > time.time() else None


def prefetch(item, height=720):
    """Look a video up in the background (the streamer calls this for what's on next)."""
    if not is_youtube(item):
        return
    key = (video_id(item), int(height))
    with _lock:
        hit = _resolved.get(key)
        if (hit and hit[0] > time.time() + 900) or key in _inflight:
            return

    def run():
        try:
            resolve(item, height)
        except Exception as e:
            log.info("couldn't look up YouTube video %s ahead of time: %s", key[0], e)
    threading.Thread(target=run, daemon=True, name="yt-prefetch").start()


# ---------------------------------------------------------------- the relay's side
def stream_info(vid, fmt):
    """What the relay knows about one of a video's streams (from the last lookup), or None."""
    with _lock:
        return dict(_streams.get((vid, str(fmt))) or {}) or None


def refresh_stream(vid, fmt, attempt):
    """A fresh address for exactly this stream (the same format), asking YouTube player number `attempt`. Used when
    the address in hand is refused part-way through: the same format from any player is the same file, so the relay
    carries on at the same byte."""
    d = _run(["-J", "--no-playlist", "-f", str(fmt)] + _client_args(attempt) + ["https://www.youtube.com/watch?v=" + vid],
             timeout=90)
    f = (d.get("requested_formats") or [d])[0]
    if not f.get("url"):
        raise YouTubeError("no address for this stream")
    info = {"url": f["url"], "headers": dict(f.get("http_headers") or d.get("http_headers") or {}), "len": _clen(f),
            "exp": _expiry(f["url"]), "attempt": attempt,
            "mime": ("audio/" if f.get("vcodec") == "none" else "video/") + (f.get("ext") or "mp4")}
    with _lock:
        _streams[(vid, str(fmt))] = info
    return dict(info)


# ---------------------------------------------------------------- downloading what's on next
# On a channel someone is watching, the next YouTube video is downloaded while the current one plays; it then plays
# from this server's disk (no address to be refused). Files go once they've played (or weren't needed), and the folder
# never grows past the size set in Settings -> YouTube.
_dl = {"queue": [], "running": None, "meta": {}, "failed": {}, "why": {}}
_dl_lock = threading.Lock()
KEEP_AFTER = 2 * 3600          # a file is kept this long after it was last needed (more for long videos)
UNUSED_KEEP = 4 * 3600         # one downloaded for a video that never played
VIDEO_EXTS = (".mkv", ".mp4", ".webm")


def default_cache_dir():
    d = _state.get("data_dir")
    return (Path(d) / "cache" / "youtube") if d else None


def cache_dir():
    """Where downloads go: Settings → YouTube → Download folder, or the data folder's cache/youtube."""
    custom = str((_state["settings"]() or {}).get("youtube_cache_dir") or "").strip()
    if custom:
        return Path(os.path.expandvars(os.path.expanduser(custom)))
    return default_cache_dir()


def check_folder(path):
    """None if downloads can go in this folder (it's made if needed), else what's wrong, in words."""
    path = str(path or "").strip()
    if not path:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(path)))
    if not p.is_absolute():
        return f"“{path}” isn't a full path. Write the whole path, like D:\\YouTube or /mnt/ssd/youtube."
    try:
        p.mkdir(parents=True, exist_ok=True)
        t = p / f".bumperline-write-test-{os.getpid()}"
        t.write_bytes(b"ok")
        t.unlink()
    except OSError as e:
        return f"Can't write to “{path}”: {e.strerror or e}"
    return None


OUR_FILE = re.compile(r"^[A-Za-z0-9_-]{11}-\d{3,4}\.")      # {video id}-{height}.mkv and its partial files


def sweep_folder(path):
    """Remove this app's downloads from a folder that isn't the download folder any more (only files named like
    ours: anything else in it is left alone)."""
    p = Path(os.path.expandvars(os.path.expanduser(str(path)))) if path else default_cache_dir()
    n = 0
    if p and p.is_dir() and p != cache_dir():
        for f in p.iterdir():
            if f.is_file() and OUR_FILE.match(f.name):
                try:
                    f.unlink()
                    n += 1
                except OSError:
                    pass
    if n:
        log.info("removed %d downloaded YouTube files from the old download folder %s", n, p)
    return n


def download_mode(st=None):
    """"watching" (the default), "ahead" (the old way) or "off"."""
    st = st or (_state["settings"]() or {})
    m = st.get("youtube_download_mode")
    if m not in ("watching", "ahead", "off"):
        m = "watching" if st.get("youtube_download_next", True) else "off"
    return m


def _final_name(vid, height):
    return f"{vid}-{int(height)}"


def downloaded(item_or_id, height=720, mark_used=True):
    """The complete downloaded file for this video at this height, or None."""
    vid = video_id(item_or_id) if is_youtube(item_or_id) else str(item_or_id)
    d = cache_dir()
    if not d:
        return None
    for ext in VIDEO_EXTS:
        p = d / (_final_name(vid, height) + ext)
        if p.is_file() and p.stat().st_size > 100_000:
            if mark_used:
                with _dl_lock:
                    _dl["meta"].setdefault(str(p), {})["used"] = time.time()
            return p
    return None


def downloading(item_or_id):
    """Is this video being downloaded now (or waiting to be)?"""
    vid = video_id(item_or_id) if is_youtube(item_or_id) else str(item_or_id)
    with _dl_lock:
        return (_dl["running"] or {}).get("vid") == vid or any(q["vid"] == vid for q in _dl["queue"])


def touch(path):
    """A downloaded file is playing: keep it (cleanup never removes one used in the last 10 minutes)."""
    with _dl_lock:
        _dl["meta"].setdefault(str(path), {})["used"] = time.time()


def discard(path):
    """A downloaded copy that wouldn't play: delete it (the video streams instead, and can be downloaded again)."""
    try:
        Path(path).unlink()
        log.info("removed the downloaded YouTube video %s (it wouldn't play)", Path(path).name)
    except OSError:
        pass
    with _dl_lock:
        _dl["meta"].pop(str(path), None)


def _cache_bytes():
    d = cache_dir()
    return sum(p.stat().st_size for p in d.iterdir() if p.is_file()) if d and d.is_dir() else 0


GB_PER_HOUR = ((360, 0.3), (480, 0.4), (720, 0.7), (1080, 1.4), (1440, 3.0), (2160, 6.0))   # H.264 + AAC, roughly


def estimate_gb(duration, height):
    """About how big a download of this video at this height will be."""
    rate = next((r for h, r in GB_PER_HOUR if height <= h), GB_PER_HOUR[-1][1])
    return float(duration or 0) / 3600 * rate


def want_download(item, height, ffmpeg, duration=None, first=False, why=""):
    """Start downloading this video in the background (one at a time), unless it's already here or on its way, or
    downloading is turned off. first: ahead of anything waiting (the video that's on now).
    Returns "queued", "here" (downloaded or on its way), "busy" (several others waiting), or why it won't: "off", "too_big" (more than half the
    download folder's size limit), "failed" (it failed in the last half hour) or "full" (the folder is full of
    videos still in use)."""
    st = _state["settings"]() or {}
    if not is_youtube(item) or download_mode(st) == "off" or not ffmpeg:
        return "off"
    vid = video_id(item)
    if downloaded(vid, height, mark_used=False):
        return "here"
    import shutil
    ffmpeg = shutil.which(str(ffmpeg)) or str(ffmpeg)      # yt-dlp wants a path, not just a name
    limit = float(st.get("youtube_cache_gb") or 10) * 1e9
    dur = float(duration or item.get("duration") or 0)
    if estimate_gb(dur, height) * 1e9 > limit * 0.5:
        return "too_big"                    # it would push everything else out of the folder: stream it
    with _dl_lock:
        if time.time() - _dl["failed"].get(vid, 0) < 1800:
            return _dl["why"].get(vid, "failed")       # don't hammer YouTube (or a full disk)
        if (_dl["running"] or {}).get("vid") == vid or any(q["vid"] == vid for q in _dl["queue"]):
            return "here"
        job = {"vid": vid, "h": int(height), "ffmpeg": ffmpeg, "dur": dur, "limit": limit,
               "title": item.get("title") or vid}
        if first:
            _dl["queue"].insert(0, job)
            del _dl["queue"][4:]            # only the next few matter (the ones dropped are asked for again)
        elif len(_dl["queue"]) >= 4:
            return "busy"                   # plenty waiting already: ask again later
        else:
            _dl["queue"].append(job)
        if why:
            log.info("downloading %s (%s)", job["title"], why)
        if _dl["running"] is None:
            _dl["running"] = {"vid": None}
            threading.Thread(target=_download_worker, daemon=True, name="yt-download").start()
    return "queued"


def _download_worker():
    while True:
        with _dl_lock:
            if not _dl["queue"]:
                _dl["running"] = None
                return
            job = _dl["queue"].pop(0)
            _dl["running"] = job
        try:
            _download(job)
        except Exception as e:
            log.warning("downloading YouTube video %s failed: %s", job["vid"], e)
            with _dl_lock:
                _dl["failed"][job["vid"]] = time.time()
                _dl["why"][job["vid"]] = "failed"
        cleanup()


def _download(job):
    d = cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    vid, h = job["vid"], job["h"]
    if downloaded(vid, h, mark_used=False):
        return
    cleanup(make_room=job["limit"] * 0.85)
    if _cache_bytes() > job["limit"] * 0.85:
        log.info("not downloading %s: the YouTube download folder is full of videos still in use", job["title"])
        with _dl_lock:
            _dl["failed"][vid] = time.time() - 1200        # try again in 10 minutes
            _dl["why"][vid] = "full"
        return
    base = _final_name(vid, h)
    args = ["--no-playlist", "-f", FORMAT.format(h=h), "--merge-output-format", "mkv", "--remux-video", "mkv",
            "-o", str(d / (base + ".%(ext)s")), "--ffmpeg-location", str(job["ffmpeg"]),
            "--retries", "10", "--fragment-retries", "10", "--http-chunk-size", "10M", "--no-progress",
            "--no-mtime", "--no-write-subs", "--no-write-thumbnail", "https://www.youtube.com/watch?v=" + vid]
    t0 = time.time()
    kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
    timeout = max(1800, job["dur"] * 1.5)
    r = None
    for attempt in (0, 1):
        r = subprocess.run(_cmd(args[:-1] + _client_args(attempt) + args[-1:]), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, **kw)
        if r.returncode == 0 and downloaded(vid, h, mark_used=False):
            break
        _remove_partials(vid, h)
        err = [l for l in (r.stderr or "").splitlines() if "ERROR" in l]
        msg = clean_error(err[-1]) if err else f"yt-dlp exited with {r.returncode}"
        if attempt == 0 and not any(p in msg.lower() for p in PERMANENT):
            log.info("downloading %s ahead failed (%s); trying %s", job["title"], msg, client_name(1))
            continue
        raise YouTubeError(msg)
    p = downloaded(vid, h, mark_used=False)
    with _dl_lock:
        _dl["meta"][str(p)] = {"got": time.time(), "dur": job["dur"]}
    log.info("downloaded %s ahead (%.0f MB in %.0f s)", job["title"], p.stat().st_size / 1e6, time.time() - t0)


def _remove_partials(vid, h):
    d = cache_dir()
    for p in d.glob(_final_name(vid, h) + ".*") if d and d.is_dir() else []:
        if p.suffix not in VIDEO_EXTS or ".f" in p.name[len(_final_name(vid, h)):] or ".temp" in p.name:
            p.unlink(missing_ok=True)


def cleanup(make_room=None):
    """Delete downloads that aren't needed any more: played a while ago, or downloaded but never played. With
    make_room, also the least recently needed ones until the folder is under that many bytes."""
    d = cache_dir()
    if not d or not d.is_dir():
        return
    now = time.time()
    st = _state["settings"]() or {}
    limit = make_room or float(st.get("youtube_cache_gb") or 10) * 1e9
    if not make_room and str(st.get("youtube_cache_dir") or "").strip():
        sweep_folder(None)                          # moved to its own folder: nothing stays in the old one
    with _dl_lock:
        busy = (_dl["running"] or {}).get("vid")
        meta = {k: dict(v) for k, v in _dl["meta"].items()}
    files = []
    for p in d.iterdir():
        if not p.is_file():
            continue
        if busy and p.name.startswith(busy + "-"):
            continue                                      # being downloaded right now
        m = meta.get(str(p), {})
        mt = p.stat().st_mtime
        if p.suffix not in VIDEO_EXTS or ".temp" in p.name or ".f" in p.stem.split("-")[-1]:
            if now - mt > 6 * 3600:                         # left over from an interrupted download
                p.unlink(missing_ok=True)
            continue
        used = m.get("used")
        keep = (KEEP_AFTER + float(m.get("dur") or 0)) if used else UNUSED_KEEP
        if now - (used or m.get("got") or mt) > keep:
            try:
                p.unlink()
                log.info("removed the downloaded YouTube video %s (not needed any more)", p.name)
            except OSError:
                pass                                        # still open (Windows): next time
            continue
        files.append((used or m.get("got") or mt, p))
    total = sum(p.stat().st_size for _, p in files)
    for _, p in sorted(files):                           # over the limit: least recently needed first
        if total <= limit:
            break
        if now - (meta.get(str(p), {}).get("used") or 0) < 600:
            continue                                     # playing now
        try:
            size = p.stat().st_size
            p.unlink()
            total -= size
        except OSError:
            pass


def download_status():
    with _dl_lock:
        run = _dl["running"] or {}
        out = {"downloading": run.get("title"), "queued": len(_dl["queue"]), "mode": download_mode()}
    try:
        out["folder_mb"] = round(_cache_bytes() / 1e6)
        out["folder"] = str(cache_dir() or "")
        out["free_gb"] = round(shutil.disk_usage(cache_dir()).free / 1e9, 1) if cache_dir() and cache_dir().is_dir() else None
    except OSError as e:
        out["folder_error"] = str(e)
    return out


def thumbnail_bytes(item_id, h):
    """The video's thumbnail from YouTube's image server."""
    from . import net
    vid = video_id(item_id)
    for name in (("maxresdefault", "hqdefault") if h > 360 else ("hqdefault", "mqdefault")):
        try:
            with net.urlopen(f"https://i.ytimg.com/vi/{vid}/{name}.jpg", timeout=15) as r:
                data = r.read()
            if len(data) > 2000:                       # YouTube's grey "no thumbnail" placeholder is tiny
                return data
        except Exception:
            continue
    raise YouTubeError("no thumbnail")


# ---------------------------------------------------------------- keeping yt-dlp current
_update = {"running": False, "last": None, "message": ""}


def update(packages=("yt-dlp", "yt-dlp-ejs", "deno")):
    """pip install -U yt-dlp (YouTube changes often; a new yt-dlp is usually the fix)."""
    if _update["running"]:
        return False
    _update["running"] = True

    def run():
        try:
            kw = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-U", *packages],
                               capture_output=True, text=True, timeout=600, **kw)
            ok = r.returncode == 0
            _update["message"] = "Up to date." if ok else (r.stderr or r.stdout or "pip failed").strip()[-400:]
            if ok:
                import importlib
                import yt_dlp.version
                importlib.reload(yt_dlp.version)
        except Exception as e:
            _update["message"] = str(e)
        finally:
            _update["running"], _update["last"] = False, time.time()
            with _lock:
                _resolved.clear()
    threading.Thread(target=run, daemon=True, name="yt-update").start()
    return True


def update_status():
    return dict(_update)
