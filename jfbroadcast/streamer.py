"""Live channel sessions.

A session starts when the first viewer tunes in and stops shortly after the last one leaves, so idle channels cost
nothing. While running, it walks the channel timeline: one ffmpeg process per program (started at the right offset so
you join mid-show), each writing MPEG-TS with a running timestamp offset. The pieces are stitched into one continuous
transport stream (continuity counters rewritten) and fanned out to every viewer of that channel.
"""
import hashlib
import io
import json
import logging
import os
import queue
import random
import re
import subprocess
import threading
import time
from .mediaservers import fs_name
from collections import deque
from pathlib import Path

from PIL import Image

from .config import NO_WINDOW
from .ffmpeg import HWDEC_CODECS, hwdec_kind
from .epg import guide_entries
from . import branding, musicinfo, themes, youtube, ytrelay
from .graphics import (readable, GuideRenderer, ImageCache, bumper_vars, bumper_needs_weather, bumper_time_ok,
                       bumper_weather_ok, default_logo, program_label, render_bumper,
                       render_slate)
from .jellyfin import JellyfinError, map_path
from .scheduler import show_key

log = logging.getLogger("streamer")

EARLY_END = 3.0         # a segment that ends this much before plan gets the remainder filled with a slate
GUARD = 0.1             # tiny timestamp gap between segments so audio/video never overlap
# Running a little behind the schedule is normal (every hand-over costs a moment). Ads, bumpers and the rest of a
# show after a break always play from their first frame; the lag is won back by dropping a whole commercial when
# we're more than CATCH_UP seconds behind, and only past MAX_LAG does anything get cut into.
CATCH_UP = 6.0
MAX_LAG = 60.0
AUDIO_EXT = (".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav")


VIDEO_PID = 0x100   # ffmpeg's first stream (we always map video first)
PAT_PID, PMT_PID = 0x0000, 0x1000


class CCFixer:
    """Rewrites MPEG-TS continuity counters so concatenated segments look like one stream, and notes where
    video keyframes begin so late joiners can start cleanly on one."""

    def __init__(self):
        self.cc = {}
        self.buf = bytearray()
        self.psi = {}        # last PAT / PMT packets, replayed to new viewers
        self.pcr = None      # latest program clock reference, in seconds (used to pace output to real time)
        self.seg_pcr0 = None # first PCR of the current segment
        self._wrap = 0.0

    def boundary(self):
        self.buf.clear()
        self.seg_pcr0 = None

    def segment_media_seconds(self):
        """How much media of the current segment has gone out, measured by the stream clock."""
        if self.pcr is None or self.seg_pcr0 is None:
            return None
        return max(0.0, self.pcr - self.seg_pcr0)

    def feed(self, data):
        """Returns (bytes, [byte offsets of video keyframe starts])."""
        buf = self.buf
        buf += data
        if buf and buf[0] != 0x47:
            i = buf.find(b"\x47")
            del buf[:i if i >= 0 else len(buf)]
        n = len(buf) // 188 * 188
        if not n:
            return b"", []
        out = buf[:n]
        del buf[:n]
        cc, keys = self.cc, []
        for i in range(0, n, 188):
            if out[i] != 0x47:
                continue
            b1, b3 = out[i + 1], out[i + 3]
            pid = ((b1 & 0x1F) << 8) | out[i + 2]
            if pid == 0x1FFF:
                continue
            if b3 & 0x10:  # has payload
                c = (cc.get(pid, -1) + 1) & 0x0F
                cc[pid] = c
                out[i + 3] = (b3 & 0xF0) | c
            if b3 & 0x20 and out[i + 4] >= 7 and out[i + 5] & 0x10:      # adaptation field carrying a PCR
                base = (out[i + 6] << 25) | (out[i + 7] << 17) | (out[i + 8] << 9) | (out[i + 9] << 1) | (out[i + 10] >> 7)
                pcr = base / 90000.0 + self._wrap
                if self.pcr is not None and pcr < self.pcr - 40000:     # 33-bit clock wrapped (~26.5 h)
                    self._wrap += (1 << 33) / 90000.0
                    pcr += (1 << 33) / 90000.0
                self.pcr = pcr
                if self.seg_pcr0 is None:
                    self.seg_pcr0 = pcr
            if pid == VIDEO_PID:
                if b1 & 0x40 and b3 & 0x20 and out[i + 4] and out[i + 5] & 0x40:
                    keys.append(i)
            elif pid in (PAT_PID, PMT_PID) and b1 & 0x40:
                self.psi[pid] = bytes(out[i:i + 188])
        return bytes(out), keys


class Broadcast:
    """Fan-out of one byte stream to many HTTP clients.

    Keeps the last ~20 s of the channel as whole GOPs (keyframe to keyframe). Live viewers start at the newest
    keyframe; HLS (Chromecast) gets the whole backlog so its player starts with a healthy buffer."""

    BACKLOG_SECONDS = 20
    MAX_BACKLOG_BYTES = 48_000_000

    def __init__(self):
        self.subs = set()
        self.who = {}            # queue -> description of the viewer (see viewers.describe)
        self.lock = threading.Lock()
        self.gops = deque()      # [pcr_at_start, [chunks], bytes]
        self.backlog_bytes = 0
        self.psi = b""
        self.empty_since = time.time()
        self.total = 0

    def subscribe(self, backlog=False, who=None):
        q = queue.Queue(maxsize=2000 if backlog else 800)
        info = dict(who or {}, since=time.time(), bytes=0, last=time.time(), id=f"v{id(q):x}")
        with self.lock:
            # the same device tuning in again (a player that gave up waiting and reconnected) replaces its old
            # connection if that one hasn't received anything for a while: otherwise a stall leaves a pile of
            # "viewers" that are really one TV
            if info.get("ip"):
                for old, w in list(self.who.items()):
                    if w.get("ip") == info["ip"] and w.get("ua") == info.get("ua") and time.time() - w.get("last", 0) > 8:
                        self._drop(old)
            gops = list(self.gops) if backlog else list(self.gops)[-1:]
            if gops:
                q.put_nowait(self.psi)
                for g in gops:
                    for chunk in g[1]:
                        q.put_nowait(chunk)
            self.subs.add(q)
            self.who[q] = info
        q.who = info
        return q

    def _drop(self, q):
        """(lock held) Let a viewer go: its connection ends when it next looks at its queue."""
        self.subs.discard(q)
        self.who.pop(q, None)
        try:
            while True:
                q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(None)
        except queue.Full:
            pass

    def unsubscribe(self, q):
        with self.lock:
            self.subs.discard(q)
            self.who.pop(q, None)
            if not self.subs:
                self.empty_since = time.time()

    @property
    def count(self):
        return len(self.subs)

    def viewers(self):
        with self.lock:
            return [dict(w) for w in self.who.values()]

    def kick(self, vid):
        """Disconnect one viewer (its connection ends; a real player reconnects by itself)."""
        with self.lock:
            for q, w in list(self.who.items()):
                if w.get("id") == vid:
                    self._drop(q)
                    if not self.subs:
                        self.empty_since = time.time()
                    return True
        return False

    def _keep(self, data, keys, pcr):
        """Append to the GOP backlog, starting a new GOP at each keyframe and trimming old ones."""
        pos = 0
        for k in keys:
            if k > pos and self.gops:
                self.gops[-1][1].append(data[pos:k])
                self.gops[-1][2] += k - pos
            self.gops.append([pcr, [], 0])
            pos = k
        if pos < len(data) and self.gops:
            self.gops[-1][1].append(data[pos:])
            self.gops[-1][2] += len(data) - pos
        self.backlog_bytes = sum(g[2] for g in self.gops)
        while len(self.gops) > 1 and (
                self.backlog_bytes > self.MAX_BACKLOG_BYTES or
                (pcr is not None and self.gops[1][0] is not None and pcr - self.gops[1][0] > self.BACKLOG_SECONDS)):
            self.backlog_bytes -= self.gops.popleft()[2]

    def publish(self, data, keys=(), psi=b"", pcr=None):
        if not data:
            return
        self.total += len(data)
        with self.lock:
            if psi:
                self.psi = psi
            self._keep(data, keys, pcr)
            dead = []
            for q in self.subs:
                try:
                    q.put_nowait(data)
                except queue.Full:
                    dead.append(q)
            for q in dead:  # a viewer that can't keep up gets disconnected rather than stalling everyone
                self.subs.discard(q)
                self.who.pop(q, None)
                try:
                    q.get_nowait()
                    q.put_nowait(None)
                except Exception:
                    pass

    def close(self):
        with self.lock:
            for q in self.subs:
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass
            self.subs.clear()


class Proc:
    """An ffmpeg process whose stdout is drained into a queue and stderr into the channel log."""

    def __init__(self, cmd, logf, label, stdin=False):
        self.label = label
        self.started = time.time()
        self.first_byte = None
        self.waiting_since = time.time()    # when the reader last started waiting on ffmpeg (None: it's waiting on us)
        self.bytes = 0
        self.q = queue.Queue(maxsize=400)   # backpressure: a too-fast ffmpeg simply waits on its pipe
        self.logf = logf
        self.killed = False
        self.errors = deque(maxlen=20)
        self._mirrored = 0
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                                     bufsize=0, creationflags=NO_WINDOW)
        threading.Thread(target=self._out, daemon=True).start()
        threading.Thread(target=self._err, daemon=True).start()

    def _out(self):
        try:
            while True:
                self.waiting_since = time.time()
                data = self.proc.stdout.read(65536)
                self.waiting_since = None
                if not data:
                    break
                if self.first_byte is None:
                    self.first_byte = time.time()
                self.bytes += len(data)
                if not self._put(data):
                    return
        except Exception:
            pass
        self._put(None)

    def _put(self, item):
        while True:
            try:
                self.q.put(item, timeout=1)
                return True
            except queue.Full:
                if self.killed:
                    return False

    def _err(self):
        try:
            for line in iter(self.proc.stderr.readline, b""):
                txt = line.decode("utf-8", "replace").rstrip()
                if txt:
                    self.errors.append(txt)
                    self.logf(f"[{self.label}] {txt}")
                    if self._mirrored < 8:          # surface the first few ffmpeg complaints in broadcast.log too
                        self._mirrored += 1
                        log.warning("ffmpeg (%s): %s", self.label, txt[:300])
        except Exception:
            pass

    def kill(self):
        self.killed = True
        try:
            if self.proc.poll() is None:
                self.proc.kill()
        except Exception:
            pass


class Play:
    def __init__(self, proc, entry, offset, duration, ts, kind):
        self.proc, self.entry, self.offset, self.duration, self.ts, self.kind = proc, entry, offset, duration, ts, kind
        self.next_at = entry["s"] + entry["d"]          # schedule time of the entry that follows this one
        self.local = None                               # a YouTube video playing from its downloaded copy (path)

    def media_elapsed(self, now=None):
        return ((now or time.time()) - self.proc.first_byte) if self.proc.first_byte else 0.0


TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "webvtt", "vtt", "mov_text", "text", "ttml", "microdvd", "smi", "sami"}
_LANG_NAMES = {"en": "English", "ja": "Japanese", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
               "pt": "Portuguese", "zh-Hans": "Chinese", "ko": "Korean", "ru": "Russian", "nl": "Dutch", "sv": "Swedish"}
_LANG_ALIASES = {"eng": "en", "jpn": "ja", "spa": "es", "fre": "fr", "fra": "fr", "ger": "de", "deu": "de", "ita": "it",
                 "por": "pt", "chi": "zh", "zho": "zh", "kor": "ko", "rus": "ru", "dut": "nl", "nld": "nl", "swe": "sv"}


def _lang_match(a, b):
    a, b = (a or "").lower(), (b or "").lower()
    return bool(a and b) and (a == b or _LANG_ALIASES.get(a, a[:2]) == _LANG_ALIASES.get(b, b[:2]))


def pick_music(path):
    if not path:
        return None
    p = Path(path)
    if p.is_file():
        return str(p)
    if p.is_dir():
        files = [str(f) for f in p.rglob("*") if f.suffix.lower() in AUDIO_EXT]
        return random.choice(files) if files else None
    return None


class BaseSession(threading.Thread):
    def __init__(self, app, ch):
        super().__init__(daemon=True, name=f"ch-{ch['number']}")
        self.app = app
        self.cid = ch["id"]
        self.ch = ch
        self.broadcast = Broadcast()
        self.fixer = CCFixer()
        self.stop_evt = threading.Event()
        self.started_at = time.time()
        self.now_playing = None
        self.last_error = ""
        logdir = app.store.data_dir / "logs"
        self.log_path = logdir / f"channel-{ch['id']}.log"
        try:
            if self.log_path.exists() and self.log_path.stat().st_size > 2_000_000:
                self.log_path.unlink()
        except OSError:
            pass
        self._log_lock = threading.Lock()

    def logf(self, msg):
        if msg.startswith("start "):
            log.info("ch %s: %s", self.ch.get("number"), msg[6:])
        with self._log_lock:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
            except OSError:
                pass

    def idle(self):
        timeout = float(self.app.store.settings.get("idle_timeout_seconds") or 30)
        return self.broadcast.count == 0 and time.time() - self.broadcast.empty_since > timeout

    def stop(self):
        self.stop_evt.set()

    LEAD = 12.0     # never run more than this many seconds ahead of real time (room for the start-up burst)

    def publish(self, chunk):
        data, keys = self.fixer.feed(chunk)
        self._pace()
        self.broadcast.publish(data, keys, b"".join(self.fixer.psi.get(p, b"") for p in (PAT_PID, PMT_PID)),
                               self.fixer.pcr)

    def _pace(self):
        """Hold output to real time using the stream's own clock (PCR). Some ffmpeg builds/encoders, especially when
        seeking into the middle of a file, send far faster than real time; players then overflow and drop."""
        pcr = self.fixer.pcr
        if pcr is None:
            return
        now = time.monotonic()
        p0 = getattr(self, "_pcr0", None)
        if p0 is None or pcr < self._pcr_last - 5 or pcr - self._pcr_last > 30:
            self._pcr0, self._wall0 = pcr, now          # start, or a clock jump: re-anchor
        else:
            ahead = (pcr - self._pcr0) - (now - self._wall0)
            if ahead < -5:                               # we fell behind (stall): re-anchor, don't race to catch up
                self._pcr0, self._wall0 = pcr, now
            elif ahead > self.LEAD:
                self.stop_evt.wait(min(5.0, ahead - self.LEAD + 0.5))
        self._pcr_last = pcr
        # encoding speed: media seconds produced per wall second, measured over ~20 s windows
        w = getattr(self, "_speed_w", None)
        if w is None or pcr < w[0]:
            self._speed_w = (pcr, now)
        elif now - w[1] >= 20:
            self.speed = round((pcr - w[0]) / (now - w[1]), 2)
            self._speed_w = (pcr, now)
            self._slow_windows = getattr(self, "_slow_windows", 0) + 1 if self.speed < 0.8 else 0
            if self.speed < 0.95 and time.time() - getattr(self, "_speed_warned", 0) > 120:
                self._speed_warned = time.time()
                log.warning("ch %s is only encoding at %.2fx real time - viewers will buffer. Use a faster preset, "
                            "a lower resolution, or a GPU encoder in Settings.", self.ch.get("number"), self.speed)


class ChannelSession(BaseSession):
    def __init__(self, app, ch):
        super().__init__(app, ch)
        self.recoveries = []          # when the stall watchdog restarted the program (see _stalled)
        self._slow_retried = None     # the play started after a restart for slowness (not retried for that again)
        self.last_recovery = None
        self.reload_evt = threading.Event()
        self.details = {}
        self.no_subs = set()       # items whose subtitles made ffmpeg fail: play them without
        self.no_hwdec = set()      # items the NVIDIA card wouldn't decode: the processor decodes them

    # ------------------------------------------------------------------ helpers
    def _channel(self):
        return self.app.store.channel(self.cid) or self.ch

    def _item_info(self, item):
        """Which audio track to use, whether there is audio, and whether the video is HDR."""
        iid = item["id"]
        if iid in self.details:
            return self.details[iid]
        info = {"audio_index": None, "has_audio": True, "hdr": False}
        if youtube.is_youtube(item):
            info["subs"] = []
            return info
        try:
            d = self.app.media.details(iid) or {}
            streams = d.get("MediaStreams") or []
            if not streams and d.get("MediaSources"):
                streams = d["MediaSources"][0].get("MediaStreams") or []
            audio = [s for s in streams if s.get("Type") == "Audio" and not s.get("IsExternal")]
            audio.sort(key=lambda s: s.get("Index", 0))
            info["has_audio"] = bool(audio) or not streams
            lang = (self._channel().get("audio_language") or "").lower()
            idx = None
            if lang and audio:
                idx = next((n for n, s in enumerate(audio) if (s.get("Language") or "").lower().startswith(lang[:2])
                            or (s.get("Language") or "").lower() == lang), None)
            if idx is None and audio:
                idx = next((n for n, s in enumerate(audio) if s.get("IsDefault")), 0)
            info["audio_index"] = idx
            info["audio_lang"] = ((audio[idx].get("Language") or "") if (audio and idx is not None) else "").lower()
            src0 = (d.get("MediaSources") or [{}])[0]
            info["source_id"] = src0.get("Id") or iid
            # which file this is: a replaced episode (an upgrade, a re-rip) gets the same item but other subtitles
            info["file_tag"] = str(src0.get("ETag") or src0.get("Size") or d.get("DateModified") or d.get("DateCreated") or "")
            embedded = sorted((s for s in streams if s.get("Type") == "Subtitle" and not s.get("IsExternal")),
                              key=lambda s: s.get("Index", 0))
            info["subs"] = [{"index": s.get("Index"), "codec": (s.get("Codec") or "").lower(),
                             "lang": (s.get("Language") or "").lower(), "forced": bool(s.get("IsForced")),
                             "default": bool(s.get("IsDefault")), "external": bool(s.get("IsExternal")),
                             "text": bool(s.get("IsTextSubtitleStream")) or (s.get("Codec") or "").lower() in TEXT_SUBS,
                             "rel": next((n for n, e in enumerate(embedded) if e is s), None),
                             "title": s.get("DisplayTitle") or s.get("Title") or "", "key": s.get("PlexKey") or "",
                             "path": s.get("Path") or ""}
                            for s in streams if s.get("Type") == "Subtitle"]
            video = next((s for s in streams if s.get("Type") == "Video"), {})
            vr = f"{video.get('VideoRange', '')} {video.get('VideoRangeType', '')}".upper()
            info["hdr"] = "HDR" in vr or "DOVI" in vr or "HLG" in vr
            info["vcodec"] = (video.get("Codec") or "").lower()
            info["meta"] = {"artists": d.get("Artists") or ([d["AlbumArtist"]] if d.get("AlbumArtist") else []),
                            "album": d.get("Album") or "", "year": d.get("ProductionYear"),
                            "studio": ((d.get("Studios") or [{}])[0] or {}).get("Name") or ""}
            if d.get("Path"):
                info["path"] = d["Path"]
        except (JellyfinError, OSError, ValueError) as e:
            self.logf(f"metadata lookup failed for {item.get('title')}: {e}")
        self.details[iid] = info
        if len(self.details) > 200:
            self.details.pop(next(iter(self.details)))
        return info

    def _subtitle(self, item, info, kind):
        return self.subtitle_choice(item, info, kind)[0]

    def subtitle_choice(self, item, info, kind, use_override=True):
        """(subtitle to burn in or None, plain-language reason): the choice made on a TV for this show if there is one,
        otherwise the channel's subtitle settings."""
        cfg = self._channel().get("subtitles") or {}
        ov = getattr(self, "sub_override", None)
        if use_override and ov and kind == "program" and ov["show"] == show_key(item) and item["id"] not in self.no_subs:
            if ov["id"] == "off":
                return None, "Turned off on the TV for this show."
            sub, why = self.subtitle_by_id(item, info, cfg, ov)
            if sub:
                return sub, why + " Chosen on the TV."
            # this episode doesn't have that track: fall back to the channel's settings
        mode = cfg.get("mode", "off")
        if mode == "off":
            return None, "Subtitles are off for this channel."
        if cfg.get("programs_only", True) and kind != "program":
            return None, "Not a show or movie (commercials and filler don't get subtitles)."
        if item["id"] in self.no_subs:
            return None, "Turned off for this item after its subtitles made playback fail (see the channel Log)."
        if youtube.is_youtube(item):
            return self._youtube_subtitle(item, info, cfg, mode)
        subs = info.get("subs") or []
        if not subs:
            return None, "This video has no subtitle tracks in Jellyfin."
        want = (cfg.get("language") or "").lower()
        audio = info.get("audio_lang") or ""
        if mode == "foreign" and want and audio and _lang_match(audio, want):
            return None, f"The audio is already in your language ({audio})."
        picked = [x for x in subs if not want or _lang_match(x["lang"], want)]
        note = ""
        if not picked:
            # many files don't label their subtitle tracks: use unlabelled ones rather than nothing
            picked = [x for x in subs if x["lang"] in ("", "und", "unk", "unknown", "mis", "zxx")]
            note = " (unlabelled track)" if picked else ""
        if not picked:
            have = ", ".join(sorted({x["lang"] or "?" for x in subs}))
            return None, f"No {want} subtitles. This video has: {have}."
        if mode == "forced":
            picked = [x for x in picked if x["forced"]]
            if not picked:
                return None, "No forced subtitle track (only full tracks)."
        else:
            picked = sorted(picked, key=lambda x: (x["forced"], not x["text"], not x["default"]))   # full, text first
        why = []
        for x in picked:
            sub, msg = self._jf_track_sub(item, info, cfg, x, note)
            if sub:
                return sub, msg
            why.append(msg)
        return None, "Couldn't use the subtitles: " + "; ".join(why) + "."

    def _jf_track_sub(self, item, info, cfg, x, note=""):
        """One Jellyfin subtitle track ready to burn in: (subtitle, message) or (None, why not)."""
        if x["text"]:
            if not self.app.ffmpeg_has_filter("subtitles"):
                return None, "text subtitles need an ffmpeg with libass (Jellyfin's own ffmpeg has it)"
            path = self._fetch_subtitle(item, info, x)
            if path:
                sub = {"kind": "text", "file": path, "title": (x["title"] or x["lang"]) + note,
                       **self.app.subtitle_style(cfg, x["lang"], x["codec"])}
                where = "a separate subtitle file" if x.get("external") else "inside the video file"
                return sub, f"Using {x['title'] or x['lang'] or 'subtitle'} ({x['codec']}, text, {where}){note}."
            return None, f"couldn't download {x['title'] or x['codec']} from Jellyfin (see the channel Log)"
        if x["rel"] is not None and not x["external"]:
            return ({"kind": "image", "rel": x["rel"], "title": (x["title"] or x["lang"]) + note},
                    f"Using {x['title'] or x['lang'] or 'subtitle'} ({x['codec']}, picture){note}.")
        return None, f"{x['title'] or x['codec']} is a separate picture-subtitle file, which isn't supported"

    # ---------- choosing subtitles on the TV (the Subtitles button)
    def subtitle_options(self, item, info):
        """Every subtitle track a viewer can pick for this program: [{"id", "label", "lang", ...}]."""
        cfg = self._channel().get("subtitles") or {}
        out = []
        if youtube.is_youtube(item):
            try:
                r = youtube.resolve(item, self.app.builder().H)
            except youtube.YouTubeError:
                return out
            tracks = r.get("subs") or []
            for t in tracks:
                out.append({"id": f"yt:{t['kind']}:{t['lang']}", "lang": t["lang"], "kind": t["kind"],
                            "label": f"{self._yt_name(t)} ({self.YT_KIND[t['kind']]})"})
            want = (cfg.get("language") or "eng").lower()
            tl = self._yt_tlang(want)
            if tracks and not any(_lang_match(t["lang"], want) for t in tracks):
                t = sorted(tracks, key=lambda t: t["kind"] != "manual")[0]
                out.append({"id": f"yt:tr:{t['kind']}:{t['lang']}:{tl}", "lang": tl, "kind": "translated",
                            "label": f"{self._yt_name(t)} → {_LANG_NAMES.get(tl, tl)} (auto-translated)"})
            return out
        for x in info.get("subs") or []:
            if not x["text"] and (x["rel"] is None or x["external"]):
                continue                                   # separate picture-subtitle files can't be drawn
            extra = ", ".join((["forced"] if x["forced"] else [])
                              + ([] if x["text"] else ["picture"]))
            out.append({"id": f"jf:{x['index']}", "lang": x["lang"], "forced": x["forced"], "text": x["text"],
                        "label": (x["title"] or x["lang"] or "Subtitles") + (f" ({extra})" if extra else "")})
        return out

    def subtitle_by_id(self, item, info, cfg, ov):
        """The track a viewer picked (ov: {"id", "lang", ...}). For the next episode of the same show the exact track
        won't exist, so the closest one (same language, forced or not) is used."""
        oid = ov["id"]
        if oid.startswith("yt:") and youtube.is_youtube(item):
            try:
                r = youtube.resolve(item, self.app.builder().H)
            except youtube.YouTubeError as e:
                return None, str(e)
            tracks = r.get("subs") or []
            parts = oid.split(":")
            if parts[1] == "tr" and len(parts) == 5:
                base = next((t for t in tracks if t["kind"] == parts[2] and t["lang"] == parts[3]), None) or \
                    (sorted(tracks, key=lambda t: t["kind"] != "manual") or [None])[0]
                return self._yt_track_sub(item, r, cfg, base, parts[4], "translated") if base else (None, "no captions")
            t = next((t for t in tracks if t["kind"] == parts[1] and t["lang"] == parts[2]), None) or \
                next((t for t in tracks if _lang_match(t["lang"], parts[2])), None)
            return self._yt_track_sub(item, r, cfg, t, None, t["kind"]) if t else (None, "no such captions")
        if oid.startswith("jf:") and not youtube.is_youtube(item):
            subs = info.get("subs") or []
            lang, forced = ov.get("lang") or "", bool(ov.get("forced"))
            x = next((x for x in subs if str(x["index"]) == oid[3:] and x["lang"] == lang), None) or \
                next((x for x in subs if _lang_match(x["lang"], lang) and x["forced"] == forced
                      and x["text"] == bool(ov.get("text", True))), None) or \
                next((x for x in subs if _lang_match(x["lang"], lang) and x["forced"] == forced), None)
            if x:
                return self._jf_track_sub(item, info, cfg, x)
        return None, "That subtitle track isn't available."

    def set_subtitle_override(self, item, choice):
        """A viewer picked subtitles for what's on: 'auto' (the channel's settings), 'off' or a track id. It sticks
        for this show (the following episodes too) until it's changed or the channel stops."""
        if choice in (None, "", "auto"):
            self.sub_override = None
        else:
            opt = {"id": choice}
            if choice != "off":
                o = next((o for o in self.subtitle_options(item, self._item_info(item)) if o["id"] == choice), None)
                if not o:
                    raise ValueError("That subtitle track isn't available")
                opt.update({k: o.get(k) for k in ("lang", "forced", "text")})
            self.sub_override = dict(opt, show=show_key(item))
            self.no_subs.discard(item["id"])
        self.reload()

    def subtitle_delay(self, item):
        """Seconds the viewer moved this show's subtitles (+ = later), set on a TV; 0 when not set."""
        d = getattr(self, "sub_delay", None)
        return float(d["seconds"]) if d and d["show"] == show_key(item) else 0.0

    def set_subtitle_delay(self, item, seconds):
        """Subtitles early or late on this show (their file is from another cut of it, say): show them `seconds`
        later (negative: earlier), for this show's episodes until it's changed or the channel stops."""
        seconds = max(-600.0, min(600.0, round(float(seconds), 1)))
        self.sub_delay = {"show": show_key(item), "seconds": seconds} if seconds else None
        self.reload()

    YT_KIND = {"manual": "made by the uploader", "auto": "auto-generated", "translated": "auto-translated"}

    def _youtube_subtitle(self, item, info, cfg, mode):
        """YouTube videos: the uploader's subtitles, else YouTube's automatic captions, else (if allowed) a machine
        translation, under the channel's subtitle settings. Fetched as text and burned in like any SRT."""
        use = cfg.get("youtube") or "auto"          # manual | auto | translate
        if mode == "forced":
            return None, "YouTube videos don't have forced subtitles."
        try:
            r = youtube.resolve(item, self.app.builder().H)
        except youtube.YouTubeError as e:
            return None, f"Couldn't look the video up on YouTube: {e}"
        tracks = r.get("subs") or []
        info["subs"] = [{"lang": t["lang"], "codec": self.YT_KIND[t["kind"]], "forced": False, "text": True, "external": False,
                         "title": t["name"]} for t in tracks]
        info["youtube"] = True
        want = (cfg.get("language") or "eng").lower()
        vlang = r.get("language") or next((t["lang"] for t in tracks if t["kind"] == "auto"), "")
        info["audio_lang"] = vlang
        if mode == "foreign" and vlang and _lang_match(vlang, want):
            return None, f"The video is already in your language ({vlang})."
        if not self.app.ffmpeg_has_filter("subtitles"):
            return None, "Text subtitles need an ffmpeg with libass (Jellyfin's own ffmpeg has it)."
        tl = self._yt_tlang(want)
        options = [(t, None, "manual") for t in tracks if t["kind"] == "manual" and _lang_match(t["lang"], want)]
        if use in ("auto", "translate"):
            options += [(t, None, "auto") for t in tracks if t["kind"] == "auto" and _lang_match(t["lang"], want)]
        if use == "translate":
            base = sorted(tracks, key=lambda t: t["kind"] != "manual")      # translate the uploader's own if there are any
            options += [(t, tl, "translated") for t in base[:1]]
        if not options:
            if not tracks:
                return None, "This video has no subtitles or captions on YouTube."
            have = ", ".join(f"{t['lang']} ({self.YT_KIND[t['kind']]})" for t in tracks)
            hint = {"manual": " Allow auto-generated or auto-translated captions in the Subtitles settings to use them.",
                    "auto": " Allow auto-translated captions in the Subtitles settings to have them translated."}.get(use, "")
            return None, f"No {want} subtitles. This video has: {have}.{hint}"
        errors = []
        for t, tlang, how in options:
            sub, msg = self._yt_track_sub(item, r, cfg, t, tlang, how)
            if sub:
                return sub, msg
            errors.append(msg)
        return None, "Couldn't download the captions: " + "; ".join(errors) + "."

    @staticmethod
    def _yt_name(t):
        return re.sub(r"\s*\((Original|auto-generated)\)$", "", t["name"], flags=re.I)

    @staticmethod
    def _yt_tlang(want):
        tl = _LANG_ALIASES.get(want, want[:2])
        return {"zh": "zh-Hans", "he": "iw"}.get(tl, tl)     # YouTube's own codes for these

    def _yt_track_sub(self, item, r, cfg, t, tlang, how):
        """One YouTube caption track (or its translation) ready to burn in: (subtitle, message) or (None, why not)."""
        if not self.app.ffmpeg_has_filter("subtitles"):
            return None, "text subtitles need an ffmpeg with libass (Jellyfin's own ffmpeg has it)"
        folder = self.app.store.data_dir / "cache" / "subs"
        path = folder / f"{fs_name(item['id'])}-{how}-{t['lang']}{'-' + tlang if tlang else ''}.srt"
        label = (f"{self._yt_name(t)} → {_LANG_NAMES.get(tlang, tlang)} (auto-translated)" if tlang
                 else f"{self._yt_name(t)} ({self.YT_KIND[how]})")
        try:
            if not (path.exists() and path.stat().st_size > 0):
                srt = youtube.caption_srt(t, tlang, r.get("sub_headers"))
                folder.mkdir(parents=True, exist_ok=True)
                path.write_text(srt, "utf-8")
        except Exception as e:
            self.logf(f"couldn't get YouTube captions for {item.get('title')}: {e}")
            return None, f"{label}: {e}"
        sub = {"kind": "text", "file": str(path), "title": label, **self.app.subtitle_style(cfg, tlang or t["lang"], "srt")}
        return sub, f"Using {label}."

    # ---------- music channels: song credits and the Now Playing ticker
    def song_credits(self, item, info=None):
        info = info if info is not None else self._item_info(item)
        yt = youtube.cached(item, self.app.builder().H) if youtube.is_youtube(item) else None
        return musicinfo.credits(item, info.get("meta"), yt)

    def music_overlay(self, ch, entry, item, info, media0, duration, always=False):
        """What a music channel draws over this video: {"corner": ..., "ticker": ...} or None.
        media0 = the video's own time at the start of this segment (we may join halfway through)."""
        mc = dict(musicinfo.MUSIC_DEFAULT, **(ch.get("music") or {}))
        if not mc.get("enabled"):
            return None
        T = self.app.theme(ch)
        Ft, _ = self.app.theme_fonts(T)
        now = self.song_credits(item, info)
        out = {}
        style = mc.get("style") or "both"
        if style in ("corner", "both"):
            lines = [(Ft.text(t, b), b) for t, b in musicinfo.corner_lines(now, mc.get("corner_details", True))]
            D = float(item.get("duration") or 0) or (media0 + duration)
            if always:                       # the editor's preview: fully faded in
                windows = [(-1.0, duration + 1.0)]
            elif mc.get("corner_when") == "always":
                windows = [(0.0, duration)]
            else:
                windows = []
                if D > 30:
                    a, b = (3.0, 13.0) if D > 60 else (2.0, 9.0)
                    windows.append((a - media0, b - media0))              # as the video starts
                    if D > 60 and entry.get("last", True):
                        windows.append((D - 20 - media0, D - 8 - media0))  # and again near its end
                windows = [(max(0.0, a), min(duration, b)) for a, b in windows if b > 0 and a < duration]
            joined = " ".join(t for t, _ in lines)
            if lines and windows:
                out["corner"] = {"lines": lines, "windows": windows, "pos": mc.get("corner_position") or "bottom-left",
                                 "font": Ft.path_for(joined, False), "bold": Ft.path_for(joined, True)}
        if style in ("ticker", "both"):
            text = musicinfo.one_line(now)
            nxt = None
            if mc.get("show_next", True):
                n = self.app.sched.next_program(ch, entry["s"] + entry["d"])
                if n and n.get("i"):
                    nxt = musicinfo.one_line(self.song_credits(n["i"]))
                    text += f"          UP NEXT:  {nxt}"
            text = Ft.text(text)
            out["ticker"] = {"text": text, "next": bool(nxt), "pos": mc.get("ticker_position") or "bottom",
                             "label": "NOW PLAYING", "font": Ft.path_for(text, False), "bold": Ft.path_for("NOW PLAYING", True),
                             "band": T.hex["head1"], "accent": T.hex["accent"], "on_accent": T.hex["on_accent"],
                             "fg": T.hex["text"]}
        pg = dict(musicinfo.MUSIC_DEFAULT["progress"], **(mc.get("progress") or {}))
        D = float(item.get("duration") or 0)
        if pg.get("enabled") and D > 0:
            when = pg.get("when") or "always"
            if always or when == "always":
                windows = None
            elif when == "credits":
                windows = (out.get("corner") or {}).get("windows")      # with the corner credits (or always without)
            else:
                spans = [(D - 30, D + 1)] + ([(-1, 15)] if when == "start_end" else [])
                windows = [(max(0.0, a - media0), min(duration + 1, b - media0)) for a, b in spans]
                windows = [(a, b) for a, b in windows if b > 0 and a < duration] or [(-2.0, -1.0)]
            color = pg.get("color") or T.hex["accent"]
            out["progress"] = dict(pg, media0=media0, length=D, duration=duration, windows=windows, color=color,
                                   font=Ft.path_for("0123456789:/-", True))
        return out or None

    SUB_CACHE_DAYS = 3

    def _fetch_subtitle(self, item, info, s):
        """The track as a file in the cache. Its name carries a fingerprint of the video file and the track, so a
        replaced episode, a re-downloaded or edited subtitle, or tracks renumbered by a new one are fetched afresh
        (an old copy from another cut of the episode would be off by however much that cut differs), and copies are
        refreshed after a few days anyway."""
        ass = s["codec"] in ("ass", "ssa")
        folder = self.app.store.data_dir / "cache" / "subs"
        fp = hashlib.md5("|".join(str(x) for x in (info.get("file_tag"), s.get("index"), s.get("codec"), s.get("lang"),
                                                    s.get("title"), s.get("path"), s.get("forced"))).encode()).hexdigest()[:10]
        path = folder / f"{fs_name(item['id'])}-{s['index']}-{fp}.{'ass' if ass else 'srt'}"
        try:
            if path.stat().st_size > 0 and time.time() - path.stat().st_mtime < self.SUB_CACHE_DAYS * 86400:
                return str(path)
        except OSError:
            pass
        try:
            data = self.app.media.subtitle_bytes(item, info, s, "ass" if ass else "srt")
            if not data.strip():
                raise ValueError("empty subtitle file")
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            stem = f"{fs_name(item['id'])}-{s['index']}"
            for old in [*folder.glob(stem + ".*"), *folder.glob(stem + "-*")]:      # earlier copies of this track
                if old != path:
                    old.unlink(missing_ok=True)
            return str(path)
        except Exception as e:
            self.logf(f"couldn't get subtitles for {item.get('title')}: {e}")
            return None

    def _source(self, item, info):
        """(media address, HTTP headers, separate audio address or None, its headers)"""
        self._src_local = None
        if youtube.is_youtube(item):
            H = self.app.builder().H
            f = youtube.downloaded(item, H)
            if f:
                self.logf(f"YouTube: playing {item.get('title')} from the downloaded copy")
                self._src_local = str(f)
                return str(f), None, None, None
            attempt = self._yt_tries.get(item["id"], 0)
            r = youtube.resolve(item, H, attempt=attempt)
            if self.app.store.settings.get("youtube_relay", True) and r.get("v_fmt"):
                # through this server, which fetches in pieces and gets fresh addresses when YouTube refuses one
                base, vid, cid = self.app.local_base(), youtube.video_id(item), self.cid
                return (ytrelay.url_for(base, vid, r["v_fmt"], cid), None,
                        ytrelay.url_for(base, vid, r["a_fmt"], cid) if r.get("a_fmt") else None, None)
            return r["video"], r["headers"] or None, r.get("audio"), r.get("audio_headers") or None
        return self._source_media(item, info) + (None, None)

    def _source_media(self, item, info):
        st = self.app.store.settings
        if st.get("media_access") == "direct":
            path = map_path(info.get("path") or item.get("path") or "", st.get("path_mappings"))
            if path and os.path.isfile(path):
                return path, None
            self.logf(f"direct path not found, streaming from the media server instead: {path}")
        return self.app.media.stream(item)

    def _weather_swap(self, bumper, entry, now):
        """A weather bumper whose weather isn't happening (or with no forecast to quote): play another one of the
        same kind instead, the closest in length."""
        if not bumper_needs_weather(bumper):
            return bumper
        values, tags = self.app.weather.bumper_info()
        if bumper_weather_ok(bumper, values, tags):
            return bumper
        ch = self._channel()
        ids = set((ch.get("bumpers") or {}).get("ids") or [])
        place = entry.get("place")
        pool = [b for b in self.app.store.bumpers() if (not ids or b["id"] in ids) and b["kind"] in (place, "any")
                and bumper_time_ok(b, now) and bumper_weather_ok(b, values, tags)]
        if not pool:
            return None
        want = entry.get("d") or 8
        pool.sort(key=lambda b: abs(self.app.store.bumper_duration(b) - want))
        swap = random.choice(pool[:4])
        self.logf(f"bumper '{bumper['name']}' doesn't fit the weather right now: playing '{swap['name']}' instead")
        return swap

    def _logo(self, ch):
        p = self.app.store.data_dir / "logos" / f"{ch['id']}.png"
        return str(p) if (ch.get("logo") or {}).get("file") and p.exists() else None

    YT_RETRIES = 2            # fresh lookups for a YouTube video that fails as it starts, before moving on

    @property
    def _yt_tries(self):
        d = self.__dict__.get("_yt_tries_d")
        if d is None:
            d = self.__dict__["_yt_tries_d"] = {}
        return d

    @staticmethod
    def _yt_failure(play):
        """Why a YouTube video stopped, in words: where a refusal happened tells what to fix."""
        errs = " ".join(play.proc.errors)
        if "403" in errs:
            return "YouTube refused the stream (HTTP 403)"
        if re.search(r"HTTP error 5\d\d|502|Bad Gateway", errs):
            return "the relay couldn't get the stream from YouTube" if "/ytrelay/" in errs or "502" in errs else "YouTube's server failed"
        if re.search(r"(timed out|Connection reset|I/O error|End of file)", errs, re.I):
            return "the connection to YouTube dropped"
        return (list(play.proc.errors)[-1:] or ["it stopped early"])[0][:160]

    def _yt_downloads(self, cur, now):
        """YouTube downloads the default way ("watching"): a video streams at first; once someone has watched it for
        a while (Settings → YouTube, 10 minutes), the rest is downloaded and playback moves to the copy on disk as soon
        as it's there. While someone is still watching, the next YouTube video is downloaded a few minutes before it
        airs. Nobody watching, or only flicking past: nothing is downloaded. Returns True to switch to a finished
        download now."""
        if self.broadcast.count == 0:
            self._watch_since = None
            return False
        if getattr(self, "_watch_since", None) is None:
            self._watch_since = now
        if now - getattr(self, "_yt_check", 0) < 3:
            return False
        self._yt_check = now
        if cur.local and now - getattr(cur, "touched", 0) > 60:     # playing from disk: keep it from being cleaned up
            cur.touched = now
            youtube.touch(cur.local)
        st = self.app.store.settings
        mode = youtube.download_mode(st)
        e = cur.entry or {}
        item = e.get("i") or {}
        H = self.app.builder().H
        if youtube.is_youtube(item) and cur.kind in ("program", "filler") and not cur.local:
            pos = float(e.get("o") or 0) + cur.offset + cur.media_elapsed(now)
            left = float(item.get("duration") or 0) - pos
            if youtube.downloaded(item, H, mark_used=False):
                if cur.duration - cur.media_elapsed(now) > 30:
                    self.logf(f"YouTube: {item.get('title')} is downloaded now; switching to the copy on disk")
                    return True
            elif mode == "watching" and left > 180 and not youtube.downloading(item):
                seen = getattr(self, "_yt_seen", None)
                if not seen or seen[0] != item.get("id"):
                    seen = self._yt_seen = (item.get("id"), now)
                after = max(0.0, float(st.get("youtube_download_after_minutes") or 0)) * 60
                watched = now - max(seen[1], self._watch_since)
                if watched >= after:
                    got = youtube.want_download(item, H, self.app.ffmpeg_path(), item.get("duration"), first=True,
                                                why=f"watched for {watched / 60:.0f} min on channel {self.ch.get('number')}")
                    self._yt_say(item, got, f"someone has watched it for {watched / 60:.0f} min")
        if mode == "watching" and now - self._watch_since >= 120:
            # the next YouTube video(s), a few minutes before they air
            lead = max(0.0, float(st.get("youtube_download_lead_minutes") or 0)) * 60
            if getattr(cur, "yt_next", None) is None:
                cands = [cur.upcoming] if getattr(cur, "upcoming", None) else []
                try:
                    cands.append(self.app.sched.next_program(self._channel(), cur.next_at))
                except Exception:
                    pass
                cur.yt_next = [x for x in cands if x and youtube.is_youtube(x.get("i") or {})]
            for x in cur.yt_next:
                if x["s"] - now <= lead and not youtube.downloaded(x["i"], H, mark_used=False) and \
                        not youtube.downloading(x["i"]):
                    got = youtube.want_download(x["i"], H, self.app.ffmpeg_path(), x["i"].get("duration"),
                                                why=f"airs in {max(0, x['s'] - now) / 60:.0f} min on channel "
                                                    f"{self.ch.get('number')}, which someone is watching")
                    self._yt_say(x["i"], got, f"it airs in {max(0, x['s'] - now) / 60:.0f} min")
        return False

    def _yt_say(self, item, got, because):
        """The channel log line for a download request: once per video and outcome (it's asked every few seconds)."""
        said = self.__dict__.setdefault("_yt_said", {})
        key = (item.get("id"), got)
        if got in ("here", "busy", "off") or key in said:
            return
        if len(said) > 200:
            said.clear()
        said[key] = True
        st = self.app.store.settings
        t = item.get("title")
        if got == "queued":
            self.logf(f"YouTube: downloading {t} to play it from disk ({because})")
        elif got == "too_big":
            gb = youtube.estimate_gb(item.get("duration"), self.app.builder().H)
            self.logf(f"YouTube: {t} is too long to download with a {st.get('youtube_cache_gb', 10)} GB download folder "
                      f"(about {gb:.1f} GB); it keeps streaming. A bigger size limit (Settings → YouTube) lets long "
                      f"videos download")
        elif got == "full":
            self.logf(f"YouTube: not downloading {t} yet: the download folder is full of videos still in use; "
                      f"trying again in a few minutes")
        elif got == "failed":
            self.logf(f"YouTube: downloading {t} failed a moment ago (the server log has why); it keeps streaming "
                      f"and tries again in half an hour")

    def _download_ahead(self, cur):
        """The old way ("ahead"): as soon as anyone tunes in, download the channel's next YouTube video (what's on
        next, and the next show after any ads) while this one plays, so it plays from this server's disk."""
        st = self.app.store.settings
        if youtube.download_mode(st) != "ahead":
            return
        H = self.app.builder().H
        cands = [(cur.upcoming or {}).get("i")]
        try:
            np = self.app.sched.next_program(self._channel(), cur.next_at)
            cands.append((np or {}).get("i"))
        except Exception:
            pass
        for it in cands:
            if it and youtube.is_youtube(it):
                youtube.want_download(it, H, self.app.ffmpeg_path(), it.get("duration"))

    def _skip_failed(self, entry, why):
        """A program that can't be played: tell the schedule to move on (what's next starts now). Returns the entry
        to play instead, or None when too many in a row have failed (then a "Please Stand By" card is shown)."""
        self.fail_streak = getattr(self, "fail_streak", 0) + 1
        if self.fail_streak > 5:
            self.logf(f"{self.fail_streak - 1} programs in a row couldn't be played; showing a standby card")
            return None
        title = (entry.get("i") or {}).get("title")
        self.logf(f"couldn't play {title} ({why}); moving on to what's next")
        at = max(time.time(), entry["s"])
        self.app.sched.skip_failed(self._channel(), at)
        # what's on just after `at`: the failed program now ends there (or is gone), what follows starts there
        return self._entry_after(self._channel(), at)

    def _start(self, entry, ts, offset=None, force_kind=None, burst=0.0):
        """Launch ffmpeg for a timeline entry (or a slate for its remainder)."""
        ch = self._channel()
        b = self.app.builder()
        now = time.time()
        if offset is None:
            late = now - entry["s"]
            offset = late if late > 2 else 0.0
        duration = entry["d"] - offset
        kind = force_kind or entry["k"]
        logo = self._logo(ch)
        # real TV drops the channel bug and clock during commercials and bumpers (configurable)
        hide = (kind == "commercial" and not (ch.get("breaks") or {}).get("show_graphics")) or \
               (kind == "bumper" and not (ch.get("bumpers") or {}).get("show_graphics"))
        if hide:
            ch = dict(ch, clock=dict(ch.get("clock") or {}, enabled=False))
            logo = None
        common = dict(duration=duration, ts_offset=ts, logo_path=logo)
        label = kind
        if kind == "bumper" and entry.get("b"):
            bumper = self.app.store.bumper(entry["b"])
            if bumper is None:   # deleted since it was scheduled: use any other one of the same kind
                pool = [x for x in self.app.store.bumpers() if x["kind"] in (entry.get("place"), "any")]
                bumper = random.choice(pool) if pool else None
            if bumper:
                bumper = self._weather_swap(bumper, entry, now)
            if bumper:
                st = self.app.store.settings
                wx = self.app.weather.bumper_info((ch.get("clock") or {}).get("format", "12h"))[0] \
                    if bumper_needs_weather(bumper) else None
                values = bumper_vars(entry.get("ctx"), ch, st.get("station_name"), now,
                                     (ch.get("clock") or {}).get("format", "12h"), wx)
                pl = render_bumper(self.app.fonts(), self.app.store.data_dir / "slates", b.W, b.H, bumper, values,
                                   total=duration)
                cmd = b.segment(ch, concat=str(pl), music=pick_music(bumper.get("music_path") or st.get("bumper_music_path")
                                                                 or ch.get("music_path")),
                                **common)
                self.logf(f"start bumper: {bumper['name']} dur={duration:.1f}s ts={ts:.1f}")
                return Play(Proc(cmd, self.logf, f"bumper: {bumper['name']}"), entry, offset, duration, ts, kind)
            kind = "slate"
        if kind in ("program", "filler", "commercial", "bumper"):
            item = entry["i"]
            info = self._item_info(item)
            try:
                try:
                    src, headers, audio_src, audio_headers = self._source(item, info)
                except (youtube.YouTubeError, subprocess.TimeoutExpired, OSError):
                    raise
                except Exception as e:      # anything unexpected while looking a YouTube video up: skip it, don't crash
                    if not youtube.is_youtube(item):
                        raise
                    log.exception("looking up YouTube video %s failed", item.get("id"))
                    raise youtube.YouTubeError(f"unexpected error ({e})")
            except (youtube.YouTubeError, subprocess.TimeoutExpired, OSError) as e:
                if kind == "program":
                    nxt = self._skip_failed(entry, f"YouTube: {e}")
                    if nxt is not None:
                        return self._start(nxt, ts, offset=0.0, burst=burst)
                else:
                    self.logf(f"YouTube: couldn't play {item.get('title')}: {e}")
                return self._start(entry, ts, offset=offset, force_kind="error")    # "Please Stand By" until next
            up = None
            un = ch.get("up_next") or {}
            if kind == "program" and un.get("enabled") and entry["d"] > 300 and entry.get("last", True):
                nxt = self.app.sched.next_program(ch, entry["s"] + entry["d"])
                if nxt:
                    t1 = entry["d"] - offset - float(un.get("seconds_before_end") or 90)
                    t0 = t1 - float(un.get("duration") or 12)
                    if t0 > 2:
                        title, _ = program_label(nxt["i"])
                        up = self.app.up_next_overlay(ch, t0, t1, title)
            # start a few seconds back and send those seconds at once, so players begin with a buffer
            burst = min(burst, offset) if burst else 0.0
            if burst:
                offset -= burst
                duration += burst
                common["duration"] = duration
                if up:
                    up = (up[0] + burst, up[1] + burst) + tuple(up[2:])
            sub, why = self.subtitle_choice(item, info, kind)
            if sub and kind == "program" and self.subtitle_delay(item):
                sub = dict(sub, delay=self.subtitle_delay(item))
                why += f" Moved {sub['delay']:+g} s on the TV."
            credits = self.music_overlay(ch, entry, item, info, offset + entry.get("o", 0.0), duration) if kind == "program" else None
            if credits and (credits.get("ticker", {}).get("next") or musicinfo.uses_corner(credits, "bottom-left")):
                up = None        # the ticker already says what's next / the credits sit where the banner would
            if credits and credits.get("ticker") and credits["ticker"].get("pos") != "top" and sub and sub.get("style"):
                sub = dict(sub, style=sub["style"].replace("MarginV=22", "MarginV=44"))   # lift subtitles above it
            if (self._channel().get("subtitles") or {}).get("mode", "off") != "off" and kind == "program":
                self.logf(f"subtitles for {item.get('title')}: {why}")
            cmd = b.segment(ch, source=src, headers=headers, audio_source=audio_src, audio_headers=audio_headers,
                            offset=offset + entry.get("o", 0.0),
                            audio_index=info["audio_index"], has_audio=info["has_audio"], hdr=info["hdr"],
                            up_next=up, initial_burst=burst, subtitle=sub, credits=credits,
                            hw_decode_ok=info.get("vcodec") in HWDEC_CODECS.get(hwdec_kind(b.st), ()) and
                            item["id"] not in self.no_hwdec, **common)
            label = f"{kind}: {item.get('title')}" + (f" [subtitles: {sub.get('title') or sub['kind']}]" if sub else "")
            self.now_playing = {"entry": entry, "started": now}
        else:
            if kind == "error":
                slate_kind = "error"
                nxt = None
            elif entry.get("msg") == "nocontent":
                slate_kind, nxt = "nocontent", None
            else:
                slate_kind = "upnext"
                nxt = self.app.sched.next_program(ch, entry["s"] + entry["d"] - 1)
            T = self.app.theme(ch)
            Ft, Fd = self.app.theme_fonts(T)
            img = render_slate(Ft, self.app.store.data_dir / "slates", b.W, b.H, slate_kind, ch, nxt, logo, T, Fd)
            cmd = b.segment(ch, image=str(img), music=pick_music(ch.get("music_path")), **common)
            label = f"slate:{slate_kind}"
            if self.now_playing is None or kind != "slate":
                self.now_playing = {"entry": entry, "started": now}
        self.logf(f"start {label} offset={offset:.1f}s dur={duration:.1f}s ts={ts:.1f}")
        play = Play(Proc(cmd, self.logf, label), entry, offset, duration, ts, kind)
        play.subs = bool(locals().get("sub"))
        play.hwdec = "-hwaccel" in cmd
        play.local = getattr(self, "_src_local", None) if kind in ("program", "filler", "commercial", "bumper") else None
        self._src_local = None
        return play

    def _entry_after(self, ch, t):
        _, e = self.app.sched.entry_at(ch, t + 0.5)
        return e or {"s": t, "d": 60, "k": "slate", "i": None}

    def _start_synced(self, e, ts):
        """Start entry e. When we're running behind the schedule: never start an ad, a bumper or a show's return
        from a break part-way in (that clips its opening); catch up by dropping whole commercials instead, and by
        trimming "up next" slates. Only a large lag (MAX_LAG) cuts into programs, to keep the guide honest."""
        ch = self._channel()
        for _ in range(200):
            drift = time.time() + self._lat(e) - e["s"]
            k = e["k"]
            if drift <= 4:
                return self._start(e, ts, offset=0.0)
            if k in ("commercial", "filler"):
                if drift > CATCH_UP and drift >= e["d"] - 1.0:        # we're a whole ad behind: skip that ad
                    self.logf(f"running {drift:.1f}s behind: skipping {k} '{(e.get('i') or {}).get('title')}' to catch up")
                    e = self._entry_after(ch, e["s"] + e["d"])
                    continue
                return self._start(e, ts, offset=0.0)
            if k == "bumper" or (k == "program" and e.get("p")):
                if drift <= MAX_LAG:
                    return self._start(e, ts, offset=0.0)
            elif k == "program" and drift <= MAX_LAG / 2:
                return self._start(e, ts, offset=0.0)
            # slates (and anything when far behind): skip into it, or past it if almost nothing is left
            if e["d"] - drift < 3:
                e = self._entry_after(ch, e["s"] + e["d"])
                continue
            return self._start(e, ts, offset=max(0.0, drift))
        return self._start(e, ts, offset=0.0)

    def _start_for_now(self, ts, burst=0.0):
        ch = self._channel()
        now = time.time()
        _, e = self.app.sched.entry_at(ch, now)
        if e is None:
            e = {"s": now, "d": 60, "k": "slate", "i": None}
        if e["s"] + e["d"] - now < 3:  # boundary is imminent: start the next entry instead
            e = self._entry_after(ch, e["s"] + e["d"])
        return self._start(e, ts, offset=max(0.0, now - e["s"]), burst=burst)

    def reload(self):
        self.reload_evt.set()

    # ------------------------------------------------------------------ main loop
    latency = 1.0   # running estimate of ffmpeg start-up time (launch -> first byte)

    @staticmethod
    def _lat_kind(entry, kind=None):
        """Start-up time differs a lot: a still image is instant, a file from its start is quick, and jumping into
        the middle of a file over the network (an ad inside a compilation, a show after a break) is the slowest."""
        kind = kind or (entry or {}).get("k")
        if kind in ("slate", "error") or (kind == "bumper" and (entry or {}).get("b")):
            return "local"
        if youtube.is_youtube((entry or {}).get("i") or {}):
            return "yt"
        return "seek" if (entry or {}).get("o") else "media"

    def _lat(self, entry, kind=None):
        lat = getattr(self, "lat", None)
        if lat is None:
            lat = self.lat = {"local": 0.6, "media": 1.0, "seek": 1.5, "yt": 2.5}
        return lat[self._lat_kind(entry, kind)]

    def _emitted(self, play):
        """Media seconds of `play` already sent: the stream clock when known, else wall time since first byte."""
        m = self.fixer.segment_media_seconds()
        return (m + 1.0 / 30) if m is not None else play.media_elapsed()

    def _learn(self, play):
        p = play.proc
        if p.first_byte:
            took = p.first_byte - p.started
            self.latency = max(0.2, min(4.0, 0.7 * self.latency + 0.3 * took))
            k = self._lat_kind(play.entry, play.kind)
            self._lat(play.entry, play.kind)
            # rise fast (a stall is what viewers notice), settle slowly
            self.lat[k] = max(0.2, min(6.0, took if took > self.lat[k] else 0.8 * self.lat[k] + 0.2 * took))

    STALL_SECONDS = 10        # nothing from ffmpeg for this long, mid-program: the source has stalled
    SLOW_WINDOWS = 2          # or this many 20 s windows in a row below SLOW_SPEED (a source that only trickles in)
    SLOW_SPEED = 0.8
    MAX_RECOVERIES = 4        # per RECOVERY_WINDOW; beyond that it's not a passing hiccup, so stop restarting
    RECOVERY_WINDOW = 1800

    def _stalled(self, cur, now):
        """Why the current program needs restarting, or None: its ffmpeg has sent nothing for a while (the source
        stopped answering), or a YouTube video only trickles in (a bad server; a fresh lookup usually lands on another).
        Slow playback from a media server is left alone: that's usually the encoder, which a restart doesn't help."""
        if not cur or cur.kind not in ("program", "filler") or not cur.proc.first_byte or cur.proc.killed:
            return None
        e = cur.entry or {}
        if not e.get("i"):
            return None
        if now - cur.proc.first_byte < 20:          # just started: give it time
            return None
        if self._emitted(cur) >= cur.duration - 5:       # about to end anyway
            return None
        if not self._may_recover(now):
            return None
        # ffmpeg has sent nothing for a while although we're ready for more (a full queue holds it back on purpose).
        # Caught here, before the ~minute of output buffered ahead runs out, viewers mostly don't notice.
        waiting = cur.proc.waiting_since
        if waiting and now - waiting > self.STALL_SECONDS and cur.proc.proc.poll() is None:
            return f"nothing came from the source for {int(now - waiting)} s"
        slow = getattr(self, "_slow_windows", 0)
        if slow >= self.SLOW_WINDOWS and youtube.is_youtube(e["i"]) and not cur.local and self._slow_retried != cur:
            # once per play: if it's just as slow after a fresh lookup, it's the encoder or the connection here
            self._slow_retried = None
            return f"the video only arrived at {self.speed:.2f}x real time for {slow * 20} s"
        return None

    def _may_recover(self, now):
        """Not too many restarts lately: past that it isn't a passing hiccup, and restarting only makes it worse."""
        recent = [t for t in self.recoveries if now - t < self.RECOVERY_WINDOW]
        if len(recent) >= self.MAX_RECOVERIES:
            if not getattr(self, "_recover_gave_up", False):
                self._recover_gave_up = True
                log.warning("ch %s keeps stalling (%d restarts in %d min); leaving it be for now", self.ch.get("number"),
                            len(recent), self.RECOVERY_WINDOW // 60)
                self.logf("keeps stalling; not restarting it again for a while")
            return False
        self._recover_gave_up = False
        return True

    def _recover(self, cur, why):
        now = time.time()
        self.recoveries = [t for t in self.recoveries if now - t < self.RECOVERY_WINDOW] + [now]
        self.last_recovery = {"at": now, "why": why, "title": (cur.entry or {}).get("i", {}).get("title")}
        self._slow_windows = 0
        self._speed_w = None
        item = (cur.entry or {}).get("i") or {}
        self._slow_retried = "slow" in why       # (set to the new play below, in run)
        if youtube.is_youtube(item):
            youtube.forget(item)                     # its links may have expired, or the server it was on gone bad
        log.warning("ch %s stalled (%s); starting %s again where the schedule is now", self.ch.get("number"), why,
                    item.get("title") or "the program")
        self.logf(f"stalled ({why}); restarting the program where the schedule is now")

    def run(self):
        cur = nxt = None
        last_check = time.time()
        try:
            cur = self._start_for_now(0.0, burst=8.0 if self.app.ffmpeg_supports("readrate_initial_burst") else 0.0)
            while not self.stop_evt.is_set():
                # showing "no programming"? check every few seconds whether real programming has arrived
                if cur.entry and cur.entry.get("msg") == "nocontent" and time.time() - last_check > 10:
                    last_check = time.time()
                    try:
                        _, e = self.app.sched.entry_at(self._channel(), time.time())
                        if e and e.get("msg") != "nocontent":
                            self.reload_evt.set()
                    except Exception:
                        pass
                if self.idle():
                    log.info("channel %s idle, stopping", self.ch["name"])
                    break
                now = time.time()
                if self.reload_evt.is_set():  # settings changed: restart the current entry in place
                    self.reload_evt.clear()
                    elapsed = self._emitted(cur)
                    for p in (cur, nxt):
                        if p:
                            p.proc.kill()
                    nxt = None
                    self.fixer.boundary()
                    cur = self._start_for_now(cur.ts + elapsed + 0.3)
                    continue
                # launch the next program just early enough to hide ffmpeg's start-up time
                # (generously early: the next ffmpeg's output just waits in its queue, while a late start stalls
                # the picture at the end of the current segment and pushes everything after it behind schedule)
                if nxt is None and cur.proc.first_byte:
                    if getattr(cur, "upcoming", None) is None:
                        self._learn(cur)
                        cur.upcoming = self._entry_after(self._channel(), cur.next_at)
                        if youtube.is_youtube((cur.upcoming or {}).get("i") or {}):     # look it up ahead of time
                            youtube.prefetch(cur.upcoming["i"], self.app.builder().H)
                        self._download_ahead(cur)
                    if cur.media_elapsed(now) >= cur.duration - self._lat(cur.upcoming) - 0.5:
                        nxt = self._start_synced(cur.upcoming, cur.ts + cur.duration + GUARD)
                if cur.proc.first_byte and nxt is None and self._yt_downloads(cur, now):
                    self.reload_evt.set()                # its download finished: carry on from the copy on disk
                    continue
                stalled = self._stalled(cur, now)
                if stalled:
                    # the source stopped sending (or crawls): start what's on again from where the schedule is now,
                    # with fresh addresses, instead of making everyone wait. Same as restarting the channel by hand.
                    self._recover(cur, stalled)
                    for p in (cur, nxt):
                        if p:
                            p.proc.kill()
                    nxt = None
                    self.fixer.boundary()
                    slow = self._slow_retried
                    cur = self._start_for_now(cur.ts + self._emitted(cur) + 0.3)
                    self._slow_retried = cur if slow is True else None
                    continue
                try:
                    chunk = cur.proc.q.get(timeout=0.25)
                except queue.Empty:
                    if cur.proc.first_byte is None and now - cur.proc.started > 30:
                        cur.proc.kill()  # stuck opening the source; EOF handling fills with a slate
                    continue
                if chunk is not None:
                    self.publish(chunk)
                    continue
                # ---- current segment finished
                elapsed = self._emitted(cur)
                self.fixer.boundary()
                short = cur.duration - elapsed
                if nxt is None and short > EARLY_END:
                    failed = cur.proc.first_byte is None or cur.proc.bytes < 50_000 or cur.proc.proc.poll() not in (0, None)
                    playable = ("program", "filler", "commercial", "bumper")
                    if failed and cur.kind in playable:
                        self.last_error = " | ".join(list(cur.proc.errors)[-3:]) or "ffmpeg exited"
                        log.warning("ch %s: segment failed: %s", self.ch["number"], self.last_error)
                    end = cur.next_at
                    if cur.kind in ("program", "filler") and (cur.entry or {}).get("i") and cur.proc.first_byte \
                            and cur.proc.bytes >= 50_000 and short > 30 and not cur.proc.killed \
                            and now - cur.proc.first_byte > 20 and self._may_recover(now):
                        # it played a good while, then the source went away (a dropped connection that didn't come
                        # back, or YouTube links that expired during a very long video): pick it up where the
                        # schedule is, with fresh links, rather than showing a standby card for the rest of it.
                        # (A file that's really shorter than its listed length fails straight away on the retry,
                        # under 50 kB, and is handled below as before.)
                        self._recover(cur, "the source stopped early")
                        cur = self._start_for_now(cur.ts + max(elapsed, 0.0) + 0.3)
                        continue
                    if failed and getattr(cur, "hwdec", False) and cur.entry and cur.entry.get("i"):
                        # the graphics card couldn't decode this one (a codec or profile it doesn't have): the processor can
                        self.no_hwdec.add(cur.entry["i"]["id"])
                        self.logf(f"the graphics card couldn't decode {cur.entry['i'].get('title')}; the processor decodes it")
                        cur = self._start(cur.entry, cur.ts + max(elapsed, 0.0) + GUARD, offset=cur.offset + max(elapsed, 0.0))
                        cur.next_at = end
                        continue
                    if failed and getattr(cur, "subs", False) and cur.entry and cur.entry.get("i"):
                        # the subtitles were the problem more often than not: carry on without them
                        self.no_subs.add(cur.entry["i"]["id"])
                        self.logf(f"subtitles failed for {cur.entry['i'].get('title')}; playing it without them")
                        cur = self._start(cur.entry, cur.ts + max(elapsed, 0.0) + GUARD, offset=cur.offset + max(elapsed, 0.0))
                        cur.next_at = end
                        continue
                    item = (cur.entry or {}).get("i") or {}
                    if failed and cur.local:
                        self.logf(f"YouTube: the downloaded copy of {item.get('title')} wouldn't play; streaming it instead")
                        youtube.discard(cur.local)
                    if failed and cur.kind == "program" and youtube.is_youtube(item):
                        why = self._yt_failure(cur)
                        tries = self._yt_tries.get(item["id"], 0)
                        if tries < self.YT_RETRIES:
                            # refused or cut off as it started: a fresh lookup (the second time from another of
                            # YouTube's players) nearly always plays, so try that before moving on
                            self._yt_tries[item["id"]] = tries + 1
                            youtube.forget(item)
                            self.logf(f"YouTube: {item.get('title')} didn't start ({why}); trying again with a fresh "
                                      f"lookup ({tries + 2} of {self.YT_RETRIES + 1})")
                            cur = self._start_for_now(cur.ts + max(elapsed, 0.0) + 0.3)
                            continue
                        self.logf(f"YouTube: {item.get('title')} still didn't play after {tries + 1} tries ({why})")
                    if failed and cur.kind == "program" and cur.entry and cur.entry.get("i"):
                        # don't sit on a standby card until the next show: move what's next up and play it now
                        why = (list(cur.proc.errors)[-1:] or ["it stopped early"])[0][:160]
                        e = self._skip_failed(cur.entry, why)
                        if e is not None:
                            cur = self._start_synced(e, cur.ts + max(elapsed, 0.0) + GUARD)
                            continue
                    slate = dict(cur.entry or {}, s=end - short, d=short)
                    cur = self._start(slate, cur.ts + max(elapsed, 0.0) + GUARD, offset=0.0,
                                      force_kind="error" if failed and cur.kind in playable else "slate")
                    cur.next_at = end
                    continue
                if cur.kind == "program":
                    self.fail_streak = 0                 # a program played through: reset the "failed in a row" count
                    self._yt_tries.pop(((cur.entry or {}).get("i") or {}).get("id"), None)
                if nxt is None:
                    e = self._entry_after(self._channel(), cur.next_at)
                    cur = self._start_synced(e, cur.ts + cur.duration + GUARD)
                else:
                    cur, nxt = nxt, None
        except Exception as e:
            log.exception("session crashed on channel %s", self.ch.get("name"))
            self.last_error = str(e)
        finally:
            for p in (cur, nxt):
                if p:
                    p.proc.kill()
            self.broadcast.close()
            self.app.sessions.discard(self)


class GuideSession(BaseSession):
    """Renders the guide channel in Python (1 fps) and lets ffmpeg scroll + encode it."""

    def __init__(self, app, ch):
        super().__init__(app, ch)
        self.logo_cache = {}

    def _logo_img(self, ch):
        p = self.app.store.data_dir / "logos" / f"{ch['id']}.png"
        key = (ch["id"], ch.get("number"), ch.get("name"), p.stat().st_mtime if p.exists() else 0)
        if key not in self.logo_cache:
            try:
                if (ch.get("logo") or {}).get("file") and p.exists():
                    img = Image.open(p).convert("RGBA")
                else:
                    img = Image.open(io.BytesIO(default_logo(self.app.fonts(), ch, 160))).convert("RGBA")
            except Exception:
                img = None
            self.logo_cache[key] = img
        return self.logo_cache[key]

    def _rows(self, now):
        # schedules only change slowly: rebuild the row data every 10 s, not every frame
        if getattr(self, "_rows_at", 0) > now - 10 and int(now // 60) == getattr(self, "_rows_min", -1):
            return self._rows_cache
        self._rows_at, self._rows_min = now, int(now // 60)
        self._rows_cache = self._build_rows(now)
        return self._rows_cache

    def _build_rows(self, now):
        rows, spots = [], []
        win0 = now - ((now + time.localtime(now).tm_gmtoff) % 1800)
        for ch in self.app.store.channels():
            if ch.get("type") == "guide" or not ch.get("enabled", True):
                continue
            try:
                entries = guide_entries(self.app, ch, win0 - 6 * 3600, win0 + GuideRenderer.WINDOW_MIN * 60)
            except Exception:
                entries = []
            if entries is None:              # hidden from the guide
                continue
            rows.append((ch, self._logo_img(ch), entries))
            cur = next((e for e in entries if e["s"] <= now < e["s"] + e["d"] and e["k"] == "program"), None)
            if cur:
                spots.append((ch, cur))
        return rows, spots

    def run(self):
        proc = None
        try:
            st = self.app.store.settings
            b = self.app.builder()
            gch = self.app.store.channel(self.cid) or self.ch
            images = ImageCache(self.app.store.data_dir / "images", self.app.fetch_image)
            def make_renderer(gch, st):
                T = self.app.theme(gch)
                Ft, Fd = self.app.theme_fonts(T, gch.get("guide_font"), gch.get("guide_display_font"))
                return GuideRenderer(Ft, images, b.W, b.H, branding.name(),
                                     (gch.get("clock") or {}).get("format", "12h"), T, Fd, self.app.header_logo(gch),
                                     gch.get("guide_header"))

            def look_key(gch, st):
                return (self.app.theme(gch).key, gch.get("guide_font"), gch.get("guide_display_font"),
                        (gch.get("clock") or {}).get("format"), branding.version(), self.app.header_logo(gch)["look"],
                        json.dumps(gch.get("guide_header") or {}, sort_keys=True))

            renderer = make_renderer(gch, st)
            look, look_at = look_key(gch, st), time.time()
            ts, layout_key, t_start = 0.0, None, time.time()
            k = 0
            while not self.stop_evt.is_set():
                if self.idle():
                    break
                now = time.time()
                if now - look_at > 3:       # theme / font changed in the admin page: restyle without a restart
                    look_at = now
                    gch2, st2 = self.app.store.channel(self.cid) or gch, self.app.store.settings
                    if look_key(gch2, st2) != look:
                        gch, st, look = gch2, st2, look_key(gch2, st2)
                        idx = renderer.spot_idx
                        renderer = make_renderer(gch, st)
                        renderer.spot_idx = idx
                rows, spots = self._rows(now)
                try:
                    frame, canvas_h, lay = renderer.frame(rows, now, None, spots)
                except Exception:
                    # a theme failed to draw something: keep the guide on the air in the classic look
                    log.exception("guide: theme %s failed to draw; falling back to the classic look", renderer.T.id)
                    self.last_error = f"theme {renderer.T.name} failed to draw; showing the classic look"
                    Ft, Fd = self.app.theme_fonts(themes.get(themes.DEFAULT_THEME))
                    idx = renderer.spot_idx
                    renderer = GuideRenderer(Ft, images, b.W, b.H, branding.name(),
                                             (gch.get("clock") or {}).get("format", "12h"),
                                             themes.get(themes.DEFAULT_THEME), Fd, None, gch.get("guide_header"))
                    renderer.spot_idx = idx
                    frame, canvas_h, lay = renderer.frame(rows, now, None, spots)
                key = (canvas_h, lay["scroll"], lay["rows_h"])
                if key != layout_key or proc is None or proc.proc.poll() is not None:
                    if proc:
                        proc.kill()
                        ts += (time.time() - t_start) + 0.2
                        self.fixer.boundary()
                    cmd = b.guide(gch, canvas_h, renderer.head_h, renderer.body_view, lay["rows_h"], lay["scroll"],
                                  float(gch.get("guide_scroll_speed") or 40), pick_music(gch.get("music_path")), ts)
                    proc = Proc(cmd, self.logf, "guide", stdin=True)
                    threading.Thread(target=self._pump, args=(proc,), daemon=True).start()
                    layout_key, t_start, k = key, time.time(), 0
                try:
                    proc.proc.stdin.write(frame)
                except (BrokenPipeError, OSError, ValueError):
                    self.last_error = " | ".join(list(proc.errors)[-3:])
                    proc.kill()
                    time.sleep(1)
                    continue
                k += 1
                delay = t_start + k - time.time()
                if delay > 0:
                    self.stop_evt.wait(delay)
        except Exception as e:
            log.exception("guide session crashed")
            self.last_error = str(e)
        finally:
            if proc:
                proc.kill()
            self.broadcast.close()
            self.app.sessions.discard(self)

    def _pump(self, proc):
        while True:
            chunk = proc.q.get()
            if chunk is None:
                return
            self.publish(chunk)


class WeatherSession(GuideSession):
    """The Weather channel: rotating screens rendered in Python (1 fps), a radar loop, and a crawl ffmpeg scrolls."""

    def _write_crawl(self, path, text):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        for _ in range(20):          # ffmpeg re-reads the file every second; on Windows it may be open right now
            try:
                os.replace(tmp, path)
                return
            except OSError:
                time.sleep(0.05)

    def run(self):
        from .weathergfx import WeatherRenderer, crawl_text
        from .weather import DEFAULT_SLIDES
        proc = None
        try:
            b = self.app.builder()
            st = self.app.store.settings
            ch = self.app.store.channel(self.cid) or self.ch
            crawl_path = self.app.store.data_dir / "cache" / "weather" / f"crawl-{self.cid}.txt"
            crawl_path.parent.mkdir(parents=True, exist_ok=True)

            def make(ch, st):
                T = self.app.theme(ch)
                Ft, Fd = self.app.theme_fonts(T, ch.get("guide_font"), ch.get("guide_display_font"))
                return WeatherRenderer(T, Ft, Fd, b.W, b.H, (ch.get("clock") or {}).get("format", "12h"),
                                       branding.name(), self.app.header_logo(ch)), Ft

            def look_key(ch, st):
                return (self.app.theme(ch).key, ch.get("guide_font"), ch.get("guide_display_font"),
                        (ch.get("clock") or {}).get("format"), json.dumps(ch.get("weather") or {}, sort_keys=True),
                        branding.version(), self.app.header_logo(ch)["look"])

            def proc_key(ch):     # things baked into the ffmpeg command: a change restarts the encoder
                w = ch.get("weather") or {}
                return (ch.get("music_path"), w.get("crawl", True), w.get("crawl_speed"), self.app.theme(ch).key,
                        ch.get("guide_font"))

            R, Ft = make(ch, st)
            look, pkey, look_at = look_key(ch, st), None, time.time()
            slide_i, slide_t0 = 0, time.time()
            crawl = None
            ts, t_start, k = 0.0, time.time(), 0
            while not self.stop_evt.is_set():
                if self.idle():
                    break
                now = time.time()
                if now - look_at > 3:
                    look_at = now
                    ch2, st2 = self.app.store.channel(self.cid) or ch, self.app.store.settings
                    if look_key(ch2, st2) != look:
                        ch, st = ch2, st2
                        look = look_key(ch, st)
                        R, Ft = make(ch, st)
                cfg = ch.get("weather") or {}
                snap = self.app.weather.snapshot(ch, R.map_size, R.T.light)
                slides = [x for x in (cfg.get("slides") or DEFAULT_SLIDES) if x in DEFAULT_SLIDES]
                if not snap.get("alerts"):
                    slides = [x for x in slides if x != "alerts"]
                fut = (snap.get("radar") or {}).get("future") or {}
                if fut.get("unsupported") or (fut.get("fetched") and not fut.get("frames")):
                    slides = [x for x in slides if x != "radar_future"]     # outside the US, or no forecast yet
                slides = slides or ["current"]
                slide = slides[slide_i % len(slides)]
                dur = max(5, int(cfg.get("slide_seconds") or 10))
                if slide.startswith("radar"):
                    n = len(((snap.get("radar") or {}).get(slide[6:]) or {}).get("frames") or [])
                    dur = max(dur, 2 * (n + 2))          # at least two trips round the loop
                if now - slide_t0 >= dur:
                    slide_i, slide_t0 = slide_i + 1, now
                    slide = slides[slide_i % len(slides)]
                sub = 0
                if slide.startswith("radar"):
                    n = len(((snap.get("radar") or {}).get(slide[6:]) or {}).get("frames") or [])
                    sub = min(int(now - slide_t0) % (n + 2), max(0, n - 1)) if n else 0   # play, then hold the newest
                try:
                    img = R.frame(snap, slide, sub, now, slides)
                except Exception:
                    log.exception("weather: drawing %s failed", slide)
                    self.last_error = f"couldn't draw the {slide} screen"
                    slide_i, slide_t0 = slide_i + 1, now
                    continue
                text = crawl_text(snap, (ch.get("clock") or {}).get("format", "12h")) if cfg.get("crawl", True) else ""
                if text != crawl:
                    crawl = text
                    self._write_crawl(crawl_path, text or " ")
                pk = proc_key(ch)
                if pk != pkey or proc is None or proc.proc.poll() is not None:
                    if proc:
                        proc.kill()
                        ts += (time.time() - t_start) + 0.2
                        self.fixer.boundary()
                    c, s = R.T.c, R.s
                    hexc = lambda rgb: "0x%02x%02x%02x" % tuple(rgb)
                    cmd = b.weather(ch, crawl_file=str(crawl_path) if cfg.get("crawl", True) else None,
                                    crawl_font=Ft.path_for(crawl or "", True), crawl_y=R.crawl_y,
                                    crawl_x0=int(200 * s), crawl_size=int(25 * s), crawl_color=hexc(c["timebar_text"]),
                                    crawl_speed=float(cfg.get("crawl_speed") or 110), label=R._case("Weather"),
                                    label_color=hexc(readable(c["chan"], c["accent"], c["chan_text"])),
                                    label_box=hexc(c["chan"]), band=R.crawl_band, band_color=hexc(c["timebar"]),
                                    music=pick_music(ch.get("music_path")), ts_offset=ts)
                    proc = Proc(cmd, self.logf, "weather", stdin=True)
                    threading.Thread(target=self._pump, args=(proc,), daemon=True).start()
                    pkey, t_start, k = pk, time.time(), 0
                try:
                    proc.proc.stdin.write(img.tobytes())
                except (BrokenPipeError, OSError, ValueError):
                    self.last_error = " | ".join(list(proc.errors)[-3:])
                    proc.kill()
                    time.sleep(1)
                    continue
                k += 1
                delay = t_start + k - time.time()
                if delay > 0:
                    self.stop_evt.wait(delay)
        except Exception as e:
            log.exception("weather session crashed")
            self.last_error = str(e)
        finally:
            if proc:
                proc.kill()
            self.broadcast.close()
            self.app.sessions.discard(self)


class Sessions:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.active = {}

    def get(self, ch):
        with self.lock:
            s = self.active.get(ch["id"])
            if s and s.is_alive() and not s.stop_evt.is_set():
                return s
            kind = {"guide": GuideSession, "weather": WeatherSession}.get(ch.get("type"), ChannelSession)
            s = kind(self.app, ch)
            self.active[ch["id"]] = s
            s.start()
            return s

    def discard(self, s):
        with self.lock:
            if self.active.get(s.cid) is s:
                del self.active[s.cid]

    def reload(self, cid):
        s = self.active.get(cid)
        if isinstance(s, ChannelSession):
            s.reload()
        elif s:
            s.stop()

    def stop(self, cid):
        s = self.active.get(cid)
        if s:
            s.stop()

    def stop_all(self):
        for s in list(self.active.values()):
            s.stop()

    def _watchers(self, cid, s):
        """Who's connected, with Chromecasts (which share one HLS feed) listed by name."""
        out = []
        for w in s.broadcast.viewers():
            w["seconds"] = int(time.time() - w["since"])
            w["idle"] = int(time.time() - w["last"])
            if w.get("kind") == "hls":
                names = [d["name"] for d in self._cast_devices() if d.get("channel") == cid]
                ips = [ip for ip, h in list(self.app.hls.hits.items()) if h.get("cid") == cid and time.time() - h["t"] < 60]
                w["label"] = "Chromecast" + (": " + ", ".join(names) if names else
                                             (" / HLS player at " + ", ".join(ips) if ips else " / HLS (winding down)"))
            out.append(w)
        return out

    def _cast_devices(self):
        cache = getattr(self, "_cd", None)
        if cache is None or time.time() - cache[0] > 10:
            try:
                devs = self.app.cast.devices()
            except Exception:
                devs = []
            cache = self._cd = (time.time(), devs)
        return cache[1]

    def status(self):
        out = {}
        for cid, s in list(self.active.items()):
            out[cid] = {"viewers": s.broadcast.count, "watchers": self._watchers(cid, s), "uptime": int(time.time() - s.started_at),
                        "bytes": s.broadcast.total, "error": s.last_error, "speed": getattr(s, "speed", None)}
            rec = getattr(s, "last_recovery", None)
            if rec and time.time() - rec["at"] < 3600:
                out[cid]["recovered"] = dict(rec, ago=int(time.time() - rec["at"]),
                                             count=len([t for t in s.recoveries if time.time() - t < 3600]))
        return out
