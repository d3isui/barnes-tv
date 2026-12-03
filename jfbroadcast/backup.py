"""Backing up and restoring a server.

A backup is a zip of what can't be rebuilt: settings, channels, bumpers and themes (config.json), profiles and their
pictures, channel logos, branding artwork, uploaded fonts, the YouTube sign-in, the results of splitting commercial
compilations, and each channel's current schedule. Caches (library lists, images, slates), logs and machine-specific
files are left out; they come back by themselves.

Restoring never overwrites files the running server is using: the backup is checked, a safety backup of the current
state is saved, and the files are swapped in while the server restarts (apply_pending runs before anything loads).
"""
import io
import json
import logging
import os
import re
import shutil
import socket
import threading
import time
import zipfile
from pathlib import Path

log = logging.getLogger("backup")

MANIFEST = "bumperline-backup.json"
# backups made before the project was renamed (still restorable): their description file, app id and name prefix
OLD_MANIFEST, APP_IDS, PREFIXES = "barnes-backup.json", ("bumperline", "barnes-tv"), ("bumperline", "barnes-tv")


def _manifest_name(z):
    names = z.namelist()
    return MANIFEST if MANIFEST in names else OLD_MANIFEST if OLD_MANIFEST in names else None
FILES = ["config.json", "profiles.json"]
DIRS = ["avatars", "brand", "logos", "fonts", "youtube", "cache/adsplit", "state"]
SKIP = {"state/restart.json", "state/ffmpeg-path.txt"}         # this machine only
SECRET_SETTINGS = ("jellyfin_api_key", "emby_api_key", "plex_token", "admin_password", "map_api_key")
SECRET_FILES = ("youtube/cookies.txt",)
PENDING = "restore-pending.json"
NAME_RE = re.compile(r"[A-Za-z0-9._-]+\.zip")
MAX_UPLOAD = 1024 * 1024 * 1024


class BackupError(Exception):
    pass


def backups_dir(data_dir):
    return Path(data_dir) / "backups"


def _members(data_dir, secrets=True):
    """(path on disk, name in the zip) for everything that goes into a backup."""
    root = Path(data_dir)
    for f in FILES:
        p = root / f
        if p.is_file():
            yield p, f
    for d in DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(root).as_posix()
            if not p.is_file() or rel in SKIP or p.suffix == ".tmp" or (not secrets and rel in SECRET_FILES):
                continue
            yield p, rel


def create(data_dir, version, secrets=True, kind="manual", note=""):
    """Build a backup; returns (zip bytes, manifest)."""
    root = Path(data_dir)
    buf = io.BytesIO()
    counts = {}
    try:
        cfg = json.loads((root / "config.json").read_text("utf-8"))
        counts = {"channels": len(cfg.get("channels") or []), "bumpers": len(cfg.get("bumpers") or []),
                  "themes": len(cfg.get("themes") or [])}
    except Exception:
        cfg = None
    try:
        counts["profiles"] = len(json.loads((root / "profiles.json").read_text("utf-8")).get("profiles") or [])
    except Exception:
        pass
    manifest = {"app": "bumperline", "version": version, "created": time.time(), "host": socket.gethostname(),
                "secrets": bool(secrets), "kind": kind, "note": note, "counts": counts,
                "station": ((cfg or {}).get("settings") or {}).get("station_name") or ""}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=1))
        for p, rel in _members(root, secrets):
            if rel == "config.json" and cfg is not None and not secrets:
                c = json.loads(json.dumps(cfg))
                for k in SECRET_SETTINGS:
                    (c.get("settings") or {}).pop(k, None)
                z.writestr(rel, json.dumps(c, indent=1))
                continue
            try:
                z.write(p, rel)
            except OSError as e:             # a file in use or vanished: carry on without it
                log.warning("backup: skipped %s (%s)", rel, e)
    return buf.getvalue(), manifest


def file_name(manifest, kind=None):
    stamp = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(manifest["created"]))
    return f"bumperline-{kind or manifest.get('kind') or 'manual'}-{stamp}.zip"


def save(data_dir, version, kind="manual", secrets=True, note=""):
    """Make a backup and keep it on this server (data/backups). Returns its file name."""
    data, man = create(data_dir, version, secrets, kind, note)
    folder = backups_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = file_name(man, kind)
    tmp = folder / (name + ".part")
    tmp.write_bytes(data)
    tmp.replace(folder / name)
    log.info("saved backup %s (%d KB)", name, len(data) // 1024)
    return name


def inspect(data):
    """Check an uploaded backup and describe it. Raises BackupError for anything that isn't one of ours."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BackupError("That isn't a backup file (not a zip).")
    with z:
        mn = _manifest_name(z)
        if not mn:
            raise BackupError("That zip isn't a backup from this app (no bumperline-backup.json inside).")
        try:
            man = json.loads(z.read(mn))
        except ValueError:
            raise BackupError("The backup's description is damaged.")
        if man.get("app") not in APP_IDS or "config.json" not in z.namelist():
            raise BackupError("That zip isn't a backup from this app.")
        try:
            json.loads(z.read("config.json"))
        except ValueError:
            raise BackupError("The settings in that backup are damaged.")
        bad = [n for n in z.namelist() if not _safe(n)]
        if bad:
            raise BackupError(f"The backup has unexpected files in it ({bad[0]}).")
        man["files"] = len(z.namelist()) - 1
        man["size"] = sum(i.file_size for i in z.infolist())
    return man


def _safe(name):
    """Only the files and folders a backup is made of, and no way out of the data folder."""
    if name in (MANIFEST, OLD_MANIFEST):
        return True
    if name.startswith("/") or "\\" in name or ".." in name.split("/") or ":" in name:
        return False
    if name.endswith("/"):
        return any(name.rstrip("/") == d or name.startswith(d + "/") for d in DIRS)
    return name in FILES or any(name.startswith(d + "/") for d in DIRS)


def list_saved(data_dir):
    out = []
    folder = backups_dir(data_dir)
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        item = {"name": p.name, "size": p.stat().st_size, "created": p.stat().st_mtime}
        try:
            with zipfile.ZipFile(p) as z:
                man = json.loads(z.read(_manifest_name(z) or MANIFEST))
            item.update({k: man.get(k) for k in ("version", "created", "kind", "secrets", "counts", "host", "station", "note")})
            m = re.match(r"(?:bumperline|barnes-tv)-(auto|manual|uploaded|before-restore)-", p.name)
            if m:
                item["kind"] = m.group(1)        # how it got here (an uploaded file keeps its own kind inside)
        except Exception:
            item["damaged"] = True
        out.append(item)
    return out


def saved_path(data_dir, name):
    if not NAME_RE.fullmatch(name or ""):
        raise BackupError("No such backup.")
    p = backups_dir(data_dir) / name
    if not p.is_file():
        raise BackupError("No such backup.")
    return p


def prune(data_dir, keep, kind="auto"):
    """Keep the newest `keep` automatic backups."""
    olds = [p for pre in PREFIXES for p in backups_dir(data_dir).glob(f"{pre}-{kind}-*.zip")]
    olds.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for p in olds[max(1, keep):]:
        try:
            p.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- restoring
def schedule_restore(data_dir, name, version):
    """Get a restore ready: check it, save the current state first, and leave a note for the next start."""
    p = saved_path(data_dir, name)
    man = inspect(p.read_bytes())
    safety = save(data_dir, version, kind="before-restore", note=f"before restoring {name}")
    (Path(data_dir) / PENDING).write_text(json.dumps({"file": name, "safety": safety, "at": time.time()}), "utf-8")
    log.info("restore of %s scheduled for the restart (current state saved as %s)", name, safety)
    return man, safety


def apply_pending(data_dir):
    """Run at start-up, before anything reads the data folder: swap in a restore that's waiting."""
    root = Path(data_dir)
    note = root / PENDING
    if not note.is_file():
        return None
    try:
        job = json.loads(note.read_text("utf-8"))
        src = saved_path(root, job.get("file", ""))
        data = src.read_bytes()
        man = inspect(data)
    except Exception as e:
        logging.getLogger("backup").error("couldn't restore: %s", e)
        note.unlink(missing_ok=True)
        return None
    keep, keep_cookies = {}, None
    local = {rel: (root / rel).read_bytes() for rel in SKIP if (root / rel).is_file()}     # this machine's own
    if not man.get("secrets"):        # the backup left the passwords and keys out: keep this server's own
        try:
            keep = {k: v for k, v in (json.loads((root / "config.json").read_text("utf-8")).get("settings") or {}).items()
                    if k in SECRET_SETTINGS and v}
        except Exception:
            keep = {}
        cookies = root / SECRET_FILES[0]
        keep_cookies = cookies.read_bytes() if cookies.is_file() else None
    # out with the old ...
    for f in FILES:
        (root / f).unlink(missing_ok=True)
    for d in DIRS:
        shutil.rmtree(root / d, ignore_errors=True)
    # ... in with the backup
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if info.filename in (MANIFEST, OLD_MANIFEST) or info.is_dir() or not _safe(info.filename):
                continue
            dest = root / info.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as r, open(dest, "wb") as w:
                shutil.copyfileobj(r, w)
    if keep:
        cfg_path = root / "config.json"
        cfg = json.loads(cfg_path.read_text("utf-8"))
        cfg.setdefault("settings", {}).update(keep)
        cfg_path.write_text(json.dumps(cfg, indent=1), "utf-8")
    if not man.get("secrets") and keep_cookies is not None and not (root / SECRET_FILES[0]).exists():
        (root / SECRET_FILES[0]).parent.mkdir(parents=True, exist_ok=True)
        (root / SECRET_FILES[0]).write_bytes(keep_cookies)
    for rel, content in local.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(content)
    # caches that belong to the old setup: library lists, rendered cards and posters are made again
    stale = list((root / "cache").glob("pool-*.json")) + list((root / "slates").glob("*")) + list((root / "images").glob("*"))
    for p in stale:
        if p.is_file():
            p.unlink(missing_ok=True)
    note.unlink(missing_ok=True)
    logging.getLogger("backup").info("restored %s (made %s with version %s)", job["file"],
                                     time.strftime("%Y-%m-%d %H:%M", time.localtime(man.get("created", 0))),
                                     man.get("version"))
    return man


# ---------------------------------------------------------------- automatic backups
class AutoBackup:
    """Settings: backup_auto off | daily | weekly, backup_keep (how many), backup_folder (also copy them there)."""

    def __init__(self, app, version):
        self.app, self.version = app, version
        self.last_error = ""
        self.lock = threading.Lock()

    def due(self, now=None):
        st = self.app.store.settings
        every = {"daily": 86400, "weekly": 7 * 86400}.get(st.get("backup_auto") or "off")
        if not every:
            return False
        last = max([b["created"] for b in list_saved(self.app.store.data_dir) if b.get("kind") == "auto"] or [0])
        return (now or time.time()) - last >= every - 600

    def run(self, force=False):
        with self.lock:
            if not force and not self.due():
                return None
            st = self.app.store.settings
            try:
                name = save(self.app.store.data_dir, self.version, kind="auto")
                prune(self.app.store.data_dir, int(st.get("backup_keep") or 7))
                extra = (st.get("backup_folder") or "").strip()
                if extra:
                    dest = Path(os.path.expandvars(os.path.expanduser(extra)))
                    dest.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(saved_path(self.app.store.data_dir, name), dest / name)
                    olds = sorted((p for pre in PREFIXES for p in dest.glob(f"{pre}-auto-*.zip")), key=lambda p: p.stat().st_mtime, reverse=True)
                    for p in olds[max(1, int(st.get("backup_keep") or 7)):]:
                        p.unlink(missing_ok=True)
                self.last_error = ""
                return name
            except Exception as e:
                self.last_error = str(e)
                log.warning("automatic backup failed: %s", e)
                return None
