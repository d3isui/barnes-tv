"""Settings → Video → "Tune for this computer": what hardware is here, how fast each encoder really runs, and the
best-looking settings that still keep up with the number of channels you expect to have on at once.

Each test runs the channel's own ffmpeg command (scaling, logo, clock, sound, MPEG-TS out) on a generated 1080p clip
as fast as it can go, so "3.2x" means one channel's work takes under a third of the time it plays for. The best
candidate is then run as many times at once as channels were asked for, to check it really keeps up.
"""
import copy
import ctypes
import json
import logging
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time

from .config import NO_WINDOW

log = logging.getLogger("tuner")

CLIP_SECONDS = 20
RUN_SECONDS = 12           # media seconds encoded per test
RUN_LIMIT = 18             # wall-clock cap per test (slow settings are stopped early; their speed is still measured)
HEADROOM = 1.3             # every channel has to run at least this much faster than real time (heavier sources, Jellyfin)
NVENC_SESSIONS = 8         # GeForce cards: encode sessions for the whole computer (Jellyfin's transcodes count too)

PRESET_RANK = {"ultrafast": 0, "superfast": 1, "veryfast": 2, "faster": 3, "fast": 4, "medium": 5, "": 3}
RES_RANK = {"854x480": 0, "1280x720": 1, "1920x1080": 2}
PRESETS = {"libx264": ["superfast", "veryfast", "faster"], "h264_nvenc": ["fast", "medium"],
           "h264_qsv": ["veryfast", "medium"]}

_job = {"running": False}
_jlock = threading.Lock()


# ---------------------------------------------------------------------------------------------- hardware
def _run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def cpu_name():
    try:
        if os.name == "nt":
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        if sys.platform == "darwin":
            return _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip() or platform.processor()
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.lower().startswith(("model name", "hardware", "processor\t: arm")):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine()


def physical_cores():
    try:
        if sys.platform.startswith("linux"):
            seen = set()
            phys = core = None
            with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("physical id"):
                        phys = line.split(":")[1].strip()
                    elif line.startswith("core id"):
                        core = line.split(":")[1].strip()
                        seen.add((phys, core))
            if seen:
                return len(seen)
        if os.name == "nt":
            out = _run(["powershell", "-NoProfile", "-Command",
                        "(Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfCores -Sum).Sum"])
            if out.strip().isdigit():
                return int(out.strip())
        if sys.platform == "darwin":
            out = _run(["sysctl", "-n", "hw.physicalcpu"]).strip()
            if out.isdigit():
                return int(out)
    except Exception:
        pass
    return None


def ram_gb():
    try:
        if os.name == "nt":
            class MS(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MS()
            m.len = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.total / 2 ** 30, 1)
        if sys.platform == "darwin":
            return round(int(_run(["sysctl", "-n", "hw.memsize"]).strip() or 0) / 2 ** 30, 1) or None
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    return round(int(line.split()[1]) / 2 ** 20, 1)
    except Exception:
        pass
    return None


def gpus():
    """[{"name", "vendor", "driver", "memory_gb"}] of the graphics hardware this program can see."""
    out = []
    smi = shutil.which("nvidia-smi") or (r"C:\Windows\System32\nvidia-smi.exe" if os.name == "nt" else None)
    if smi:
        for line in _run([smi, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader,nounits"]).splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) >= 3 and p[0]:
                out.append({"name": p[0], "vendor": "NVIDIA", "driver": p[1],
                            "memory_gb": round(float(p[2]) / 1024, 1) if re.match(r"^[\d.]+$", p[2]) else None})
    if os.name == "nt":
        names = _run(["powershell", "-NoProfile", "-Command",
                      "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }"]).splitlines()
        for n in (x.strip() for x in names):
            if n and not any(n == g["name"] for g in out) and "basic display" not in n.lower():
                v = "NVIDIA" if "nvidia" in n.lower() else "AMD" if re.search(r"amd|radeon", n, re.I) else \
                    "Intel" if "intel" in n.lower() else ""
                if not (v == "NVIDIA" and any(g["vendor"] == "NVIDIA" for g in out)):
                    out.append({"name": n, "vendor": v, "driver": "", "memory_gb": None})
    elif sys.platform.startswith("linux"):
        from . import hwenc
        for node in hwenc.render_nodes():
            if node["vendor"] == "NVIDIA" and any(g["vendor"] == "NVIDIA" for g in out):
                continue
            out.append({"name": node["label"], "vendor": node["vendor"], "driver": node["driver"], "memory_gb": None})
    elif sys.platform == "darwin":
        out.append({"name": "Apple graphics", "vendor": "Apple", "driver": "", "memory_gb": None})
    return out


def hardware():
    return {"cpu": cpu_name(), "threads": os.cpu_count(), "cores": physical_cores(), "ram_gb": ram_gb(),
            "gpus": gpus(), "os": f"{platform.system()} {platform.release()}",
            "docker": bool(os.environ.get("BUMPERLINE_DOCKER"))}


# ---------------------------------------------------------------------------------------------- bitrate
def good_bitrate(res, fps, encoder):
    """A video bitrate (kbps) that looks clean for TV-style content at this size and frame rate without being heavy
    on Wi-Fi. Graphics-card encoders get a little more: they need it for the same picture as the CPU's x264."""
    base = {"854x480": 1800, "1280x720": 3500, "1920x1080": 6500}.get(res, 3500)
    if int(fps or 30) >= 50:
        base = base * 1.5
    if encoder != "libx264":
        base *= 1.15
    return int(round(base / 250) * 250)


# ---------------------------------------------------------------------------------------------- the test run
def _clip(app, ffmpeg):
    """A 1080p clip that's realistic work: moving picture with film-like grain, AAC sound (made once, cached)."""
    d = app.store.data_dir / "cache"
    p = d / "tune-1080p.mp4"
    if p.is_file() and p.stat().st_size > 1_000_000:
        return p
    tmp = d / "tune-1080p.tmp.mp4"
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc2=s=1920x1080:r=30:d={CLIP_SECONDS},noise=alls=14:allf=t+u",
           "-f", "lavfi", "-i", f"sine=f=440:d={CLIP_SECONDS}:sample_rate=48000",
           "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "8M", "-maxrate", "10M", "-bufsize", "16M",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", str(tmp)]
    subprocess.run(cmd, capture_output=True, timeout=300, creationflags=NO_WINDOW)
    if not tmp.is_file():
        raise RuntimeError("couldn't make the test clip with ffmpeg")
    os.replace(tmp, p)
    return p


def _logo(app):
    p = app.store.data_dir / "cache" / "tune-logo.png"
    if not p.is_file():
        from PIL import Image, ImageDraw
        im = Image.new("RGBA", (240, 90), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle((4, 4, 236, 86), 18, fill=(255, 255, 255, 200))
        im.save(p)
    return str(p)


def _command(app, ffmpeg, cfg, clip, logo):
    from .config import CHANNEL_DEFAULT
    from .ffmpeg import Builder
    st = dict(app.store.settings, video_encoder=cfg["encoder"], resolution=cfg["res"], framerate=cfg["fps"],
              video_bitrate_kbps=good_bitrate(cfg["res"], cfg["fps"], cfg["encoder"]))
    if cfg.get("preset"):
        st["encoder_preset"] = cfg["preset"]
    if cfg.get("device"):
        st["vaapi_device"] = cfg["device"]
    b = Builder(st, ffmpeg, app.fonts())
    b.clock_font = app.clock_font
    b.input_queue = app.ffmpeg_input_queue()
    ch = copy.deepcopy(CHANNEL_DEFAULT)
    ch.update(name="Tune", number=1)
    ch["clock"] = dict(ch.get("clock") or {}, enabled=True)
    cmd = b.segment(ch, source=str(clip), duration=RUN_SECONDS, logo_path=logo)
    cmd = [c for c in cmd if c != "-re"]                  # as fast as it goes, not in real time
    i = cmd.index("-loglevel")
    cmd[i + 1] = "error"
    cmd[1:1] = ["-progress", "pipe:2", "-nostats"]
    return cmd


def _measure(cmds):
    """Run these ffmpeg commands at once; [speed of each] (media seconds per wall second), None for a failure."""
    procs, t0 = [], time.time()
    for c in cmds:
        procs.append({"p": subprocess.Popen(c, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                            creationflags=NO_WINDOW), "out": 0.0, "err": [], "end": None})

    def reader(x):
        for raw in iter(x["p"].stderr.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("out_time_us=") and line[12:].lstrip("-").isdigit():
                x["out"] = max(x["out"], int(line[12:]) / 1e6)
            elif line.startswith("progress=end"):
                x["end"] = time.time()
            elif line and "=" not in line:
                x["err"].append(line)
    threads = [threading.Thread(target=reader, args=(x,), daemon=True) for x in procs]
    for t in threads:
        t.start()
    while time.time() - t0 < RUN_LIMIT and any(x["p"].poll() is None for x in procs):
        time.sleep(0.1)
    for x in procs:
        if x["p"].poll() is None:
            x["p"].kill()
    for t in threads:
        t.join(2)
    out = []
    for x in procs:
        took = (x["end"] or time.time()) - t0
        out.append(round(x["out"] / took, 2) if x["out"] > 1 and took > 0 else None)
        x["error"] = (x["err"] or [""])[-1][:200]
    return out, [x["error"] for x in procs]


def _label(enc):
    from .hwenc import LABELS
    return LABELS.get(enc, enc)


def _estimate(speed, enc):
    """About how many channels at once, from one channel's speed. A CPU encoder shares the cores, so running several
    at once doesn't scale perfectly; a graphics encoder leaves the CPU the reading and drawing work."""
    if not speed:
        return 0
    n = int(math.floor(speed * (0.75 if enc == "libx264" else 0.8) / HEADROOM))
    if n == 0 and speed >= HEADROOM:      # one channel on its own doesn't share the processor with another
        n = 1
    if enc == "h264_nvenc":
        n = min(n, NVENC_SESSIONS)
    return max(0, n)


def _set(**kw):
    with _jlock:
        _job.update(kw)


def status():
    with _jlock:
        return json.loads(json.dumps(_job))


def start(app, channels=2, fps=None):
    with _jlock:
        if _job.get("running"):
            return False
        _job.clear()
        _job.update(running=True, started=time.time(), step="Looking at this computer…", done=0, total=1, results=[],
                    channels=channels)
    threading.Thread(target=_work, args=(app, int(channels), fps), daemon=True, name="tune").start()
    return True


def _work(app, channels, fps):
    try:
        _tune(app, max(1, min(12, channels)), fps)
    except Exception as e:
        log.exception("tuning failed")
        _set(error=str(e))
    finally:
        _set(running=False, finished=time.time())


def _tune(app, channels, fps):
    from . import hwenc
    ffmpeg = app.ffmpeg_path()
    st = app.store.settings
    fps = int(fps or st.get("framerate") or 30)
    hw = hardware()
    busy = len(app.sessions.active)
    _set(hardware=hw, watching=busy, step="Finding the encoders that work here…")
    encs = [r for r in hwenc.find_working(ffmpeg, st) if r["ok"]]
    _set(encoders=[{"encoder": r["encoder"], "label": r["label"], "device": r.get("device")} for r in encs])
    _set(step="Making a test clip…")
    clip, logo = _clip(app, ffmpeg), _logo(app)
    cfgs = []
    for r in encs:
        for res in ("1280x720", "1920x1080"):
            for pre in PRESETS.get(r["encoder"], [""]):
                cfgs.append({"encoder": r["encoder"], "device": r.get("device"), "label": r["label"], "res": res,
                             "fps": fps, "preset": pre})
    _set(total=len(cfgs) + 1)
    results, too_slow = [], set()
    for n, cfg in enumerate(cfgs):
        if (cfg["encoder"], cfg["res"]) in too_slow:       # a faster preset already couldn't keep up: skip the slower
            results.append(dict(cfg, speed=None, channels=0, skipped=True, problem="skipped: a faster setting was "
                                "already too slow", bitrate=good_bitrate(cfg["res"], fps, cfg["encoder"])))
            continue
        _set(step=f"Testing {cfg['label']} at {cfg['res'].split('x')[1]}p" + (f", {cfg['preset']}" if cfg["preset"] else "")
             + "…", done=n)
        try:
            (speed,), (err,) = _measure([_command(app, ffmpeg, cfg, clip, logo)])
        except Exception as e:
            speed, err = None, str(e)
        res = dict(cfg, speed=speed, channels=_estimate(speed, cfg["encoder"]), problem=err if not speed else "",
                   bitrate=good_bitrate(cfg["res"], fps, cfg["encoder"]))
        results.append(res)
        _set(results=results)
        if (speed or 0) < 1.0 and cfg["preset"]:
            too_slow.add((cfg["encoder"], cfg["res"]))
    # the best that's expected to manage the channels asked for: sharpest picture first, then a graphics encoder
    # (it leaves the processor free), then the better-looking preset
    def key(r):
        return (RES_RANK.get(r["res"], 0), r["encoder"] != "libx264", PRESET_RANK.get(r["preset"], 3), r["speed"] or 0)
    ok = sorted([r for r in results if r["channels"] >= channels], key=key, reverse=True)
    pick, checked = None, None
    for cand in ok[:3]:
        _set(step=f"Checking {cand['label']} at {cand['res'].split('x')[1]}p with {channels} channel"
                  f"{'s' if channels > 1 else ''} at once…", done=len(cfgs))
        if channels == 1:
            pick, checked = cand, cand["speed"]
            break
        speeds, errs = _measure([_command(app, ffmpeg, cand, clip, logo) for _ in range(channels)])
        worst = min((s or 0) for s in speeds)
        cand["together"] = worst
        if worst >= HEADROOM * 0.9:
            pick, checked = cand, worst
            break
        cand["channels"] = min(cand["channels"], channels - 1)
        cand["problem"] = (f"with {channels} at once, the slowest ran at {worst:.2f}x" +
                           (f" ({next(e for e in errs if e)})" if any(errs) else ""))
    if not pick:     # nothing manages that many: the one that manages the most, at its best
        best = max([r for r in results if r["speed"]], key=lambda r: (r["channels"], -RES_RANK.get(r["res"], 0), r["speed"]),
                   default=None)          # the safer, smaller picture first
        pick = best
    rec = None
    if pick:
        rec = {"encoder": pick["encoder"], "device": pick.get("device"), "label": pick["label"], "resolution": pick["res"],
               "preset_tested": pick["preset"],
               "framerate": fps, "preset": pick["preset"] or st.get("encoder_preset") or "veryfast",
               "bitrate": good_bitrate(pick["res"], fps, pick["encoder"]), "speed": pick["speed"],
               "channels": pick["channels"], "checked": checked, "enough": pick["channels"] >= channels}
    _set(results=results, recommended=rec, done=len(cfgs) + 1, step="Done")
    log.info("tuned for %d channel(s): %s", channels, rec)
