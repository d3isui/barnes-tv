"""Graphics-card video encoders: which ones exist here, and whether they actually start.

On Linux, AMD (and Intel) graphics encode through VAAPI, the Mesa driver's video interface; each graphics device is a
"render node" (/dev/dri/renderD128, renderD129...). A machine with both a processor's built-in graphics and a
graphics card has two, so the device is picked automatically (AMD first) unless one is set in Settings.
"""
import glob
import os
import subprocess
import sys

from .config import NO_WINDOW

DRIVERS = {"amdgpu": "AMD", "radeon": "AMD", "i915": "Intel", "xe": "Intel", "nouveau": "NVIDIA", "nvidia": "NVIDIA",
           "virtio_gpu": "Virtual"}
VENDORS = {"0x1002": "AMD", "0x8086": "Intel", "0x10de": "NVIDIA"}
LABELS = {"libx264": "CPU (libx264)", "h264_nvenc": "NVIDIA (NVENC)", "h264_qsv": "Intel Quick Sync (QSV)",
          "h264_amf": "AMD (AMF)", "h264_vaapi": "VAAPI", "h264_videotoolbox": "Apple VideoToolbox"}


def render_nodes():
    """Linux graphics devices: [{"path", "vendor", "driver", "label"}], AMD first, then Intel, then the rest."""
    out = []
    for path in sorted(glob.glob("/dev/dri/renderD*")):
        name = os.path.basename(path)
        base = f"/sys/class/drm/{name}/device"
        driver = vendor = ""
        try:
            driver = os.path.basename(os.path.realpath(base + "/driver"))
        except OSError:
            pass
        try:
            with open(base + "/vendor") as f:
                vendor = VENDORS.get(f.read().strip().lower(), "")
        except OSError:
            pass
        vendor = vendor or DRIVERS.get(driver, "")
        out.append({"path": path, "vendor": vendor, "driver": driver,
                    "label": f"{vendor or 'Graphics'} ({driver or name}, {path})"})
    order = {"AMD": 0, "Intel": 1}
    out.sort(key=lambda n: (order.get(n["vendor"], 2), n["path"]))
    return out


def vaapi_device(setting):
    """The render node to use: the one set in Settings if it exists, else the best one found (AMD, then Intel)."""
    s = (setting or "").strip()
    if s and s.lower() != "auto" and os.path.exists(s):
        return s
    nodes = [n for n in render_nodes() if n["vendor"] != "NVIDIA"]     # NVIDIA has no VAAPI encoder
    return nodes[0]["path"] if nodes else (s if s and s.lower() != "auto" else "/dev/dri/renderD128")


def test(ffmpeg, st):
    """Encode a few frames with the encoder in settings `st`. Returns (works, short reason when it doesn't)."""
    from .ffmpeg import encoder_args, parse_res
    pre, tail, args = encoder_args(st)
    W, H = parse_res(st.get("resolution"))
    cmd = ([ffmpeg, "-hide_banner", "-nostdin", "-v", "error"] + pre +
           ["-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r=30:d=1", "-vf", "format=yuv420p" + tail,
            "-frames:v", "10"] + args + ["-f", "null", "-"])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=45, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return None, "the test took too long"
    except OSError as e:
        return None, str(e)
    if r.returncode == 0:
        return True, ""
    lines = [l.strip() for l in (r.stderr or "").splitlines() if l.strip()]
    why = next((l for l in lines if any(w in l.lower() for w in
                ("cannot load", "no capable", "not found", "no device", "failed", "unsupported", "driver",
                 "permission", "cannot open", "unknown encoder", "no va display"))), lines[0] if lines else "it didn't start")
    return False, why[-240:]


def candidates():
    """(encoder, device or None) worth trying on this kind of computer."""
    if sys.platform == "darwin":
        return [("h264_videotoolbox", None), ("libx264", None)]
    if os.name == "nt":
        return [("h264_nvenc", None), ("h264_amf", None), ("h264_qsv", None), ("libx264", None)]
    out = [("h264_vaapi", n["path"]) for n in render_nodes() if n["vendor"] != "NVIDIA"]
    return out + [("h264_nvenc", None), ("h264_qsv", None), ("libx264", None)]


def find_working(ffmpeg, st):
    """Try every candidate encoder: [{"encoder", "device", "label", "ok", "problem"}]."""
    nodes = {n["path"]: n for n in render_nodes()}
    out = []
    for enc, dev in candidates():
        trial = dict(st, video_encoder=enc)
        if dev:
            trial["vaapi_device"] = dev
        ok, why = test(ffmpeg, trial) if enc != "libx264" else (True, "")
        label = LABELS.get(enc, enc)
        if enc == "h264_vaapi":
            n = nodes.get(dev) or {}
            label = f"{n.get('vendor') or 'Graphics'} graphics (VAAPI, {dev})"
        out.append({"encoder": enc, "device": dev, "label": label, "ok": bool(ok), "problem": why})
    return out


def test_decode(ffmpeg, cache_dir, args=("-hwaccel", "cuda")):
    """Can ffmpeg decode on the graphics card with these input options (ffmpeg.hwdec_args)? (works, short reason)"""
    from pathlib import Path
    clip = Path(cache_dir) / "hwdec-test.mp4"
    try:
        if not clip.is_file():
            subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc2=s=640x360:r=30:d=1", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                            str(clip)], capture_output=True, timeout=60, creationflags=NO_WINDOW)
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-v", "error", *args, "-i", str(clip),
                            "-f", "null", "-"], capture_output=True, text=True, timeout=45, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if r.returncode == 0:
        return True, ""
    lines = [l.strip() for l in (r.stderr or "").splitlines() if l.strip()]
    return False, (next((l for l in lines if "device" in l.lower() or "hwaccel" in l.lower()), lines[0] if lines else
                        "it didn't start"))[-240:]
