"""The YouTube relay: ffmpeg reads a YouTube stream from this server instead of from YouTube.

ffmpeg on its own reads a YouTube stream as one long download. YouTube sometimes refuses a stream part-way through
(HTTP 403) or drops the connection, and ffmpeg then gives up on the video. The relay fetches the stream the way a
browser or yt-dlp does instead: in pieces of a few megabytes, one piece ahead of what ffmpeg is reading. When YouTube
refuses a piece, the relay gets a fresh address for the same stream (asking another of YouTube's players if needed)
and carries on from the same byte, so ffmpeg never notices.

Only this computer's own ffmpeg may use it (requests from anywhere else are refused), and only for videos this server
has looked up.
"""
import logging
import queue
import re
import threading
import time
import urllib.error
import urllib.request

from . import youtube

log = logging.getLogger("youtube")

CHUNK = 8 << 20                 # bytes per request to YouTube
AHEAD = 2                       # pieces fetched ahead of ffmpeg
MAX_REFRESH = 4                 # fresh addresses per piece before giving up, part-way through
FIRST_REFRESH = 2               # ...and for the first piece (then the channel's own retry, a whole new lookup, takes over)
TIMEOUT = 20
VID_RE = re.compile(r"[\w-]{6,20}")
FMT_RE = re.compile(r"[\w-]{1,20}")
_stats = {"pieces": 0, "refused": 0, "recovered": 0, "failed": 0}
_stats_lock = threading.Lock()


def url_for(base, vid, fmt, cid=""):
    return f"{base}/ytrelay/{vid}/{fmt}" + (f"?ch={cid}" if cid else "")


def stats():
    with _stats_lock:
        return dict(_stats)


def _count(k):
    with _stats_lock:
        _stats[k] += 1


class RelayError(Exception):
    def __init__(self, msg, refused=False):
        super().__init__(msg)
        self.refused = refused          # YouTube said no (403), rather than the connection failing


class Source:
    """One stream's address, replaced by a fresh one when YouTube refuses it."""

    def __init__(self, vid, fmt, say):
        self.vid, self.fmt, self.say = vid, fmt, say
        self.info = youtube.stream_info(vid, fmt)
        self.refreshes = 0
        if not self.info or self.info.get("exp", 0) < time.time() + 60:
            self.refresh("no address in hand")

    @property
    def length(self):
        return self.info.get("len")

    def refresh(self, why):
        """A fresh address for the same stream. The first retry asks the same player again (the address may just have
        gone stale); later ones ask other players. The new address must be the same file (same size)."""
        attempt = int((self.info or {}).get("attempt", 0)) + (1 if self.refreshes else 0)
        self.refreshes += 1
        try:
            new = youtube.refresh_stream(self.vid, self.fmt, attempt)
        except youtube.YouTubeError as e:
            raise RelayError(f"couldn't get a fresh address ({e})")
        if self.info and self.info.get("len") and new.get("len") and new["len"] != self.info["len"]:
            raise RelayError("YouTube's fresh address is for a different file")
        if self.info and not new.get("len"):
            new["len"] = self.info.get("len")
        self.info = new
        self.say(f"YouTube: got a fresh address for {self.vid} ({why}; {youtube.client_name(attempt)})")

    def fetch(self, start, last):
        """Bytes start..last (inclusive) of the stream, in one request. Raises urllib errors."""
        h = {k: v for k, v in (self.info.get("headers") or {}).items()
             if k.lower() in ("user-agent", "referer", "origin", "cookie", "accept", "accept-language")}
        h["Range"] = f"bytes={start}-{last}"
        req = urllib.request.Request(self.info["url"], headers=h)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            if not self.info.get("len"):
                m = re.search(r"/(\d+)$", r.headers.get("Content-Range") or "")
                if m:
                    self.info["len"] = int(m.group(1))
            out = bytearray()
            while True:
                b = r.read(256 << 10)
                if not b:
                    break
                out += b
            return bytes(out)

    def piece(self, start, last, max_refresh=MAX_REFRESH):
        """Bytes start..last, getting fresh addresses as needed. May return fewer bytes (the rest comes next time)."""
        tries = 0
        refused = False
        while True:
            try:
                data = self.fetch(start, last)
                if not data:
                    raise RelayError("YouTube sent nothing")
                _count("pieces")
                if tries:
                    _count("recovered")
                return data
            except urllib.error.HTTPError as e:
                why = f"HTTP {e.code} at {start / 1e6:.1f} MB"
                if e.code == 416:
                    return b""
                if e.code in (403, 404, 410):
                    refused = True
                    _count("refused")
                    self.say(f"YouTube refused {self.vid} ({why})")
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                why = f"{getattr(e, 'reason', None) or e} at {start / 1e6:.1f} MB"
            tries += 1
            if tries > max_refresh:
                _count("failed")
                raise RelayError(f"gave up after {max_refresh} fresh addresses ({why})", refused)
            time.sleep(min(4.0, 0.5 * 2 ** (tries - 1)))
            if tries == 1 and "HTTP" not in why:
                continue                        # a dropped connection: just ask again first
            self.refresh(why)


def serve(handler, vid, fmt, cid, say):
    """Answer one request from ffmpeg (which asks for byte ranges as it seeks)."""
    if not VID_RE.fullmatch(vid) or not FMT_RE.fullmatch(fmt):
        return handler.error(400, "bad request")
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (handler.headers.get("Range") or "").strip())
    first = None
    try:
        src = Source(vid, fmt, say)
        # the first piece before answering: if YouTube won't give it, ffmpeg hears so at once (and the channel tries
        # a whole new lookup) instead of waiting on a stream that never comes
        start0 = int(m.group(1)) if m and m.group(1) else 0
        if src.length is None or start0 < src.length:
            first = src.piece(start0, start0 + CHUNK - 1, max_refresh=FIRST_REFRESH)
    except (RelayError, youtube.YouTubeError) as e:
        say(f"YouTube relay: {vid}: {e}")
        # 403 (not 5xx): ffmpeg doesn't keep reconnecting to a refusal, it stops, and the channel takes over
        return handler.error(403 if getattr(e, "refused", False) else 502, str(e))
    total = src.length
    if not total:
        return handler.error(502, "unknown stream size")
    start = int(m.group(1)) if m and m.group(1) else 0
    end = min(int(m.group(2)), total - 1) if m and m.group(2) else total - 1
    if first is not None and len(first) > end - start + 1:
        first = first[:end - start + 1]
    if start >= total:
        handler.send_response(416)
        handler.send_header("Content-Range", f"bytes */{total}")
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return
    handler.send_response(206 if m else 200)
    handler.send_header("Content-Type", src.info.get("mime") or "application/octet-stream")
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Length", str(end - start + 1))
    if m:
        handler.send_header("Content-Range", f"bytes {start}-{end}/{total}")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.close_connection = True

    q = queue.Queue(maxsize=AHEAD)
    stop = threading.Event()

    def fetcher():
        pos = start
        try:
            if first:
                q.put(first)
                pos += len(first)
            while pos <= end and not stop.is_set():
                data = src.piece(pos, min(pos + CHUNK - 1, end))
                if not data:
                    break
                pos += len(data)
                while not stop.is_set():
                    try:
                        q.put(data, timeout=1)
                        break
                    except queue.Full:
                        pass
        except RelayError as e:
            say(f"YouTube relay: {vid}: {e}")
        except Exception as e:
            log.warning("YouTube relay %s/%s failed: %s", vid, fmt, e)
        finally:
            while not stop.is_set():
                try:
                    q.put(None, timeout=1)
                    break
                except queue.Full:
                    pass

    threading.Thread(target=fetcher, daemon=True, name="yt-relay").start()
    try:
        while True:
            data = q.get()
            if data is None:
                break                               # done, or gave up: ffmpeg sees the end and reconnects or stops
            for i in range(0, len(data), 64 << 10):
                handler.wfile.write(data[i:i + (64 << 10)])
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
        pass                                        # ffmpeg closed it (it seeked, or the channel moved on)
    finally:
        stop.set()
