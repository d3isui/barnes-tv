"""Updates: the server keeps itself up to date from the project's GitHub releases, and keeps the TV app's APK in step.

Server
  * checks https://api.github.com/repos/<update_repo>/releases/latest every few hours (and on demand);
  * "notify" (default) shows the update in the admin page with its release notes and an Install button;
    "auto" installs it by itself at the chosen hour, once nobody is watching; "off" never checks;
  * installing: download the release's source zip -> check it (right version, Python files compile) -> make a backup of
    the settings -> keep the files it replaces (for "Roll back") -> write the new files over the old ones -> install
    new Python packages if requirements.txt changed -> restart. Your data folder, the Python environment, the TV app
    you built and its signing key are never touched;
  * a git checkout is updated with "git pull --ff-only" instead.

TV app
  * the server reads the version of web/app/BarnesTV.apk and of the app's source (android-tv/build.gradle);
  * after an update brings newer app source, it rebuilds the APK by itself when this computer can (Java, the build
    tools from android-tv/get-tools-and-build.sh and your signing key are here), keeping your branding;
  * the TV app asks /api/tvapp/latest and offers to install the newer APK (Android always asks you to confirm).
"""
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

log = logging.getLogger("update")

ROOT = Path(__file__).resolve().parent.parent          # the install folder (broadcast.py lives here)
DEFAULT_REPO = "d3isui/barnes-tv"
CHECK_EVERY = 6 * 3600
MAX_DOWNLOAD = 200 * 1024 * 1024
# never written, replaced or deleted by an update (besides anything outside the release's own file list)
PROTECTED = re.compile(r"^(data/|\.venv/|venv/|\.git/|web/app/[^/]+\.apk$|android-tv/(build/|branding|keystore\.properties$)|.*\.(keystore|jks)$)")


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4]) or (0,)


def newer(a, b):
    """True when version a is newer than version b."""
    return vtuple(a) > vtuple(b)


def _get(url, timeout=30, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"User-Agent": f"BarnesTV/{__version__}", "Accept": accept})
    return urllib.request.urlopen(req, timeout=timeout)


# ------------------------------------------------------------------------------------------------ APK versions
def apk_version(path):
    """(versionCode, versionName) of an APK, read from its binary AndroidManifest.xml; None if it can't be read."""
    try:
        with zipfile.ZipFile(path) as z:
            data = z.read("AndroidManifest.xml")
    except Exception:
        return None
    try:
        return _axml_versions(data)
    except Exception:
        return None


def _axml_versions(b):
    import struct
    u16 = lambda o: struct.unpack_from("<H", b, o)[0]     # noqa: E731
    u32 = lambda o: struct.unpack_from("<I", b, o)[0]     # noqa: E731
    strings, resids = [], []
    off = u16(2)                                          # past the file header
    code = name = None
    while off + 8 <= len(b):
        ctype, hsize, csize = u16(off), u16(off + 2), u32(off + 4)
        if csize < 8:
            break
        if ctype == 0x0001:                               # string pool
            count, flags, start = u32(off + 8), u32(off + 16), u32(off + 20)
            utf8 = bool(flags & 0x100)
            for i in range(count):
                p = off + start + u32(off + hsize + 4 * i)
                if utf8:
                    n = b[p]; p += 2 if n & 0x80 else 1    # noqa: E702  (characters, then bytes)
                    n = b[p]
                    if n & 0x80:
                        n = ((n & 0x7F) << 8) | b[p + 1]; p += 2   # noqa: E702
                    else:
                        p += 1
                    strings.append(b[p:p + n].decode("utf-8", "replace"))
                else:
                    n = u16(p); p += 2                    # noqa: E702
                    if n & 0x8000:
                        n = ((n & 0x7FFF) << 16) | u16(p); p += 2   # noqa: E702
                    strings.append(b[p:p + 2 * n].decode("utf-16-le", "replace"))
        elif ctype == 0x0180:                             # resource ids of the attribute names
            resids = [u32(off + 8 + 4 * i) for i in range((csize - 8) // 4)]
        elif ctype == 0x0102:                             # start tag: the first one is <manifest>
            attr_start, attr_size, attr_count = u16(off + 24), u16(off + 26), u16(off + 28)
            for i in range(attr_count):
                a = off + 16 + attr_start + i * attr_size
                nm, raw, dtype, val = u32(a + 4), u32(a + 8), b[a + 15], u32(a + 16)
                rid = resids[nm] if nm < len(resids) else 0
                aname = strings[nm] if nm < len(strings) else ""
                if rid == 0x0101021B or aname == "versionCode":
                    code = val if dtype == 0x10 else int(strings[raw]) if raw != 0xFFFFFFFF else None
                elif rid == 0x0101021C or aname == "versionName":
                    idx = raw if raw != 0xFFFFFFFF else (val if dtype == 0x03 else None)
                    name = strings[idx] if idx is not None and idx < len(strings) else None
            break
        off += csize
    return (code, name) if code is not None else None


def source_app_version(root=ROOT):
    """(versionCode, versionName) of the TV app's source in android-tv/build.gradle."""
    try:
        g = (root / "android-tv" / "build.gradle").read_text(encoding="utf-8")
        return int(re.search(r"versionCode\s+(\d+)", g).group(1)), re.search(r'versionName\s+"([^"]+)"', g).group(1)
    except Exception:
        return None


def build_tools(root=ROOT):
    """What a TV app build needs on this computer: (env, missing[]). Same tools as android-tv/get-tools-and-build.sh."""
    missing = []
    for tool in ("javac", "java"):
        if not shutil.which(tool):
            missing.append(f"Java JDK ({tool})")
    if not (root / "android-tv" / "keystore.properties").is_file():
        missing.append("your signing key (android-tv/keystore.properties, made by your first build)")
    t = Path(os.environ.get("BTV_TOOLS") or Path.home() / ".cache" / "barnes-tv-tools")
    jar = Path(os.environ.get("ANDROID_JAR") or t / "ap" / "android-28" / "android.jar")
    dx = next(t.glob("d2j/*/lib/dx-*.jar"), None)
    for label, p in (("android.jar", jar), ("apktool.jar", t / "apktool.jar"), ("signer.jar", t / "signer.jar"), ("dx.jar", dx)):
        if not p or not Path(p).is_file():
            missing.append(f"the build tools ({label} in {t})")
            break
    env = dict(os.environ, BTV_TOOLS=str(t), ANDROID_JAR=str(jar))
    return env, missing


def _put(dest, data, pending):
    """Write one file in place. Windows won't replace a file another program has open (a font, say): then the new
    copy waits beside it as <name>.update-part and apply_pending() swaps it in when the server restarts."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".update-part")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, dest)
    except PermissionError:
        pending.append(str(dest))


def _save_pending(data_dir, pending):
    if pending:
        f = Path(data_dir) / "updates" / "pending.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(pending), encoding="utf-8")
        log.info("%d file(s) were in use; they're replaced when the server restarts", len(pending))


def apply_pending(data_dir):
    """At start-up (broadcast.py), before anything opens the files: finish replacing files that were in use."""
    f = Path(data_dir) / "updates" / "pending.json"
    if not f.is_file():
        return
    try:
        for name in json.loads(f.read_text(encoding="utf-8")):
            dest = Path(name)
            tmp = dest.with_name(dest.name + ".update-part")
            if tmp.is_file():
                try:
                    os.replace(tmp, dest)
                except OSError as e:
                    log.warning("couldn't replace %s: %s", dest, e)
    finally:
        f.unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------ the updater
class Updater:
    def __init__(self, app):
        self.app = app
        self.dir = Path(app.store.data_dir) / "updates"
        self.lock = threading.Lock()
        self.busy = ""              # "checking" | "installing" | "rolling back" | ""
        self.progress = ""
        self.building = False
        self.build_error = ""
        self.state = self._load()
        self._announce_install()

    # ---- state
    def _load(self):
        try:
            return json.loads((self.dir / "state.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "state.json.part"
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        tmp.replace(self.dir / "state.json")

    def _announce_install(self):
        li = self.state.get("last_install") or {}
        if li.get("to") and not li.get("announced"):
            if li["to"] == __version__:
                log.info("%s from %s to %s", "rolled back" if li.get("rollback") else "updated", li.get("from"), __version__)
            else:
                log.warning("version %s was installed, but %s is running", li["to"], __version__)
            li["announced"] = True
            self._save()

    @property
    def settings(self):
        return self.app.store.settings

    def repo(self):
        r = (self.settings.get("update_repo") or DEFAULT_REPO).strip().strip("/")
        r = re.sub(r"^https?://github\.com/", "", r)
        return r if re.fullmatch(r"[\w.-]+/[\w.-]+", r) else DEFAULT_REPO

    def api_base(self):
        return (os.environ.get("BTV_UPDATE_API") or "https://api.github.com").rstrip("/")

    def git_checkout(self):
        return (ROOT / ".git").exists()

    # ---- checking
    def check(self, quiet=False):
        if self.busy:
            return self.status()
        self.busy = "checking"
        try:
            with _get(f"{self.api_base()}/repos/{self.repo()}/releases/latest", timeout=20) as r:
                rel = json.loads(r.read().decode("utf-8"))
            ver = (rel.get("tag_name") or rel.get("name") or "").lstrip("vV")
            if not re.match(r"^\d+\.\d+", ver):
                raise ValueError(f"the latest release has no version number ({rel.get('tag_name')!r})")
            self.state["latest"] = {"version": ver, "tag": rel.get("tag_name"), "name": rel.get("name") or ver,
                                    "notes": (rel.get("body") or "")[:20000], "published": rel.get("published_at"),
                                    "zip": rel.get("zipball_url"), "page": rel.get("html_url")}
            self.state["error"] = ""
            if newer(ver, __version__) and not quiet:
                log.info("version %s is available (this is %s)", ver, __version__)
        except Exception as e:
            msg = getattr(e, "reason", None) or str(e)
            if getattr(e, "code", None) == 404:
                msg = f"no releases found at github.com/{self.repo()}"
            self.state["error"] = f"Couldn't check for updates: {msg}"
            log.warning("%s", self.state["error"])
        finally:
            self.state["checked"] = time.time()
            self.busy = ""
            self._save()
        return self.status()

    def available(self):
        lt = self.state.get("latest") or {}
        return lt if lt.get("version") and newer(lt["version"], __version__) else None

    def status(self):
        lt = self.state.get("latest") or {}
        rb = self.rollback_info()
        apk = WEB_APK.is_file() and apk_version(WEB_APK)
        src = source_app_version()
        env, missing = build_tools()
        return {
            "version": __version__, "latest": lt or None, "available": bool(self.available()),
            "checked": self.state.get("checked"), "error": self.state.get("error") or "",
            "mode": self.settings.get("update_mode") or "notify", "hour": int(self.settings.get("update_hour", 4)),
            "repo": self.repo(), "busy": self.busy, "progress": self.progress,
            "last_install": self.state.get("last_install"), "rollback": rb, "git": self.git_checkout(),
            "tvapp": {"apk": {"code": apk[0], "name": apk[1]} if apk else None,
                      "source": {"code": src[0], "name": src[1]} if src else None,
                      "can_build": not missing, "missing": missing, "building": self.building,
                      "build_error": self.build_error, "outdated": bool(apk and src and src[0] > apk[0]),
                      "rebuild": self.settings.get("tvapp_rebuild", True) is not False,
                      "prompt": self.settings.get("tvapp_prompt", True) is not False},
        }

    # ---- the background loop (called from App._maintain every ten minutes)
    def tick(self):
        mode = self.settings.get("update_mode") or "notify"
        if mode == "off":
            return
        if time.time() - (self.state.get("checked") or 0) >= CHECK_EVERY:
            self.check(quiet=True)
        if mode == "auto" and self.available() and not self.busy:
            hour = int(self.settings.get("update_hour", 4))
            if time.localtime().tm_hour == hour % 24 and not self._anyone_watching():
                log.info("installing the update to %s automatically", self.available()["version"])
                self.install()
        self.maybe_rebuild_tvapp()

    def _anyone_watching(self):
        try:
            return any(s.get("viewers") for s in self.app.sessions.status().values())
        except Exception:
            return False

    # ---- installing
    def install(self, background=False):
        if background:
            threading.Thread(target=self.install, daemon=True, name="update-install").start()
            return {"ok": True, "started": True}
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "error": "An update is already being installed."}
        self.busy = "installing"
        try:
            if self.git_checkout():
                return self._install_git()
            lt = self.available()
            if not lt:
                self.busy = ""
                self.check(quiet=True)
                lt = self.available()
                self.busy = "installing"
            if not lt:
                return {"ok": False, "error": "This is already the newest version."}
            return self._install_zip(lt)
        except Exception as e:
            if isinstance(e, (ValueError, OSError, zipfile.BadZipFile)):
                log.warning("update failed: %s", e)
            else:
                log.exception("update failed")
            self.state["error"] = f"The update didn't install: {e}. Nothing was changed."
            self._save()
            return {"ok": False, "error": self.state["error"]}
        finally:
            self.busy = ""
            self.progress = ""
            self.lock.release()

    def _step(self, text):
        self.progress = text
        log.info("%s", text)

    def _install_zip(self, lt):
        ver = lt["version"]
        self._step(f"Downloading version {ver}…")
        url = lt.get("zip") or f"{self.api_base()}/repos/{self.repo()}/zipball/{lt.get('tag') or 'v' + ver}"
        buf = io.BytesIO()
        with _get(url, timeout=60, accept="*/*") as r:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                buf.write(chunk)
                if buf.tell() > MAX_DOWNLOAD:
                    raise ValueError("the download is far bigger than expected")
        self._step("Checking the download…")
        files = self._read_release(zipfile.ZipFile(buf), ver)
        old_req = (ROOT / "requirements.txt").read_bytes() if (ROOT / "requirements.txt").is_file() else b""

        self._step("Backing up your settings…")
        try:
            from . import backup
            backup.save(self.app.store.data_dir, __version__, kind="update", note=f"before updating to {ver}")
        except Exception as e:
            log.warning("backup before the update failed (carrying on): %s", e)

        self._step("Saving the current files (for Roll back)…")
        prev_list = set(self._installed_list())
        removed = sorted(p for p in prev_list - set(files) if not PROTECTED.match(p) and (ROOT / p).is_file())
        self._snapshot(sorted(set(files) | set(removed)), set(files) - {p for p in files if (ROOT / p).exists()})

        self._step(f"Installing version {ver}…")
        pending = []
        for rel, data in files.items():
            dest = ROOT / rel
            if dest.is_file() and dest.read_bytes() == data:
                continue
            _put(dest, data, pending)
        _save_pending(self.app.store.data_dir, pending)
        for rel in removed:
            try:
                (ROOT / rel).unlink()
            except OSError:
                pass
        self._write_list(sorted(files))
        if files.get("requirements.txt", old_req) != old_req:
            self._pip()
        self.state["last_install"] = {"from": __version__, "to": ver, "at": time.time()}
        self.state["error"] = ""
        self._save()
        self._step(f"Restarting with version {ver}…")
        self._restart_soon()
        return {"ok": True, "version": ver}

    def _read_release(self, z, ver):
        """{relative path: bytes} of a release zip (GitHub puts everything in one top folder), after checking it."""
        names = [n for n in z.namelist() if not n.endswith("/")]
        if not names:
            raise ValueError("the download is empty")
        top = names[0].split("/")[0] + "/"
        if not all(n.startswith(top) for n in names):
            top = ""
        files = {}
        for n in names:
            rel = n[len(top):]
            if not rel or rel.startswith(("/", "\\")) or ".." in rel.split("/") or ":" in rel:
                raise ValueError(f"unsafe file name in the download: {n}")
            if PROTECTED.match(rel):
                continue
            files[rel] = z.read(n)
        if "broadcast.py" not in files or "jfbroadcast/__init__.py" not in files:
            raise ValueError("the download isn't this app (no broadcast.py)")
        got = re.search(rb'__version__\s*=\s*"([^"]+)"', files["jfbroadcast/__init__.py"])
        if not got or got.group(1).decode() != ver:
            raise ValueError(f"the download says it's version {got.group(1).decode() if got else '?'}, not {ver}")
        for rel, data in files.items():
            if rel.endswith(".py"):
                try:
                    compile(data, rel, "exec")
                except SyntaxError as e:
                    raise ValueError(f"{rel} doesn't run on this Python ({sys.version.split()[0]}): {e}") from e
        return files

    def _installed_list(self):
        try:
            return json.loads((self.dir / "files.json").read_text(encoding="utf-8"))
        except Exception:
            return []

    def _write_list(self, names):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "files.json").write_text(json.dumps(names), encoding="utf-8")

    def _snapshot(self, paths, added):
        """Keep the files an update replaces or deletes, so Roll back can put them back (only the latest is kept)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        for old in self.dir.glob("rollback-*.zip"):
            old.unlink()
        dest = self.dir / f"rollback-{__version__}.zip"
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in paths:
                p = ROOT / rel
                if p.is_file():
                    z.write(p, "files/" + rel)
            z.writestr("rollback.json", json.dumps({"version": __version__, "added": sorted(added),
                                                    "files": self._installed_list(), "created": time.time()}))

    def rollback_info(self):
        z = next(iter(sorted(self.dir.glob("rollback-*.zip"))), None) if self.dir.is_dir() else None
        if not z:
            return None
        try:
            with zipfile.ZipFile(z) as f:
                info = json.loads(f.read("rollback.json"))
            return {"version": info.get("version"), "created": info.get("created"), "file": z.name}
        except Exception:
            return None

    def rollback(self):
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "error": "An update is being installed."}
        self.busy = "rolling back"
        try:
            rb = self.rollback_info()
            if not rb:
                return {"ok": False, "error": "There's no earlier version to go back to."}
            pending = []
            with zipfile.ZipFile(self.dir / rb["file"]) as z:
                info = json.loads(z.read("rollback.json"))
                for n in z.namelist():
                    if n.startswith("files/") and not n.endswith("/"):
                        rel = n[6:]
                        if ".." in rel.split("/") or PROTECTED.match(rel):
                            continue
                        _put(ROOT / rel, z.read(n), pending)
            for rel in info.get("added") or []:
                if not PROTECTED.match(rel):
                    try:
                        (ROOT / rel).unlink()
                    except OSError:
                        pass
            _save_pending(self.app.store.data_dir, pending)
            self._write_list(info.get("files") or [])
            (self.dir / rb["file"]).unlink()
            self.state["last_install"] = {"from": __version__, "to": rb["version"], "at": time.time(), "rollback": True}
            self.state["error"] = ""
            self._save()
            log.info("rolled back from %s to %s", __version__, rb["version"])
            self._restart_soon()
            return {"ok": True, "version": rb["version"]}
        except Exception as e:
            log.exception("roll back failed")
            return {"ok": False, "error": f"Couldn't roll back: {e}"}
        finally:
            self.busy = ""
            self.lock.release()

    def _install_git(self):
        if not shutil.which("git"):
            return {"ok": False, "error": "This copy is a git checkout, but git isn't installed. Update it with git pull."}
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True)
        if dirty.stdout.strip():
            return {"ok": False, "error": "This copy is a git checkout with changes of your own; update it with git pull yourself."}
        old_req = (ROOT / "requirements.txt").read_bytes() if (ROOT / "requirements.txt").is_file() else b""
        self._step("Running git pull…")
        r = subprocess.run(["git", "pull", "--ff-only"], cwd=ROOT, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return {"ok": False, "error": "git pull failed: " + (r.stderr or r.stdout).strip()[-400:]}
        if "Already up to date" in r.stdout:
            return {"ok": False, "error": "This checkout is already up to date."}
        if (ROOT / "requirements.txt").read_bytes() != old_req:
            self._pip()
        new = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "jfbroadcast" / "__init__.py").read_text())
        self.state["last_install"] = {"from": __version__, "to": new.group(1) if new else "?", "at": time.time(), "git": True}
        self._save()
        self._restart_soon()
        return {"ok": True, "version": new.group(1) if new else ""}

    def _pip(self):
        self._step("Installing new Python packages…")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r",
                            str(ROOT / "requirements.txt")], capture_output=True, text=True, timeout=900)
        if r.returncode == 0:
            venv = Path(sys.prefix)
            if (venv / "pyvenv.cfg").is_file():
                shutil.copy(ROOT / "requirements.txt", venv / "requirements.installed")
        else:
            log.warning("pip install after the update failed: %s", (r.stderr or r.stdout)[-800:])

    def _restart_soon(self):
        def go():
            time.sleep(1.5)
            self.app.restart()
        threading.Thread(target=go, daemon=True, name="update-restart").start()

    # ---- the TV app
    def maybe_rebuild_tvapp(self, force=False):
        """Rebuild web/app/BarnesTV.apk when the app's source is newer than the built APK (or when asked)."""
        if self.building:
            return {"ok": False, "error": "Already building."}
        src = source_app_version()
        apk = WEB_APK.is_file() and apk_version(WEB_APK)
        if not force:
            if self.settings.get("tvapp_rebuild", True) is False or not (src and apk and src[0] > apk[0]):
                return {"ok": False}
            if self.state.get("build_failed_for") == src[0]:       # don't retry a failing build every ten minutes
                return {"ok": False}
        env, missing = build_tools()
        if missing:
            return {"ok": False, "error": "This computer can't build the TV app: it needs " + "; ".join(missing) + "."}
        self.building = True
        self.build_error = ""
        threading.Thread(target=self._build, args=(env, src), daemon=True, name="tvapp-build").start()
        return {"ok": True, "started": True}

    def _build(self, env, src):
        logf = self.dir / "tvapp-build.log"
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            base = f"http://127.0.0.1:{self.app.port}"
            log.info("building the TV app %s", src[1] if src else "")
            r = subprocess.run([sys.executable, str(ROOT / "android-tv" / "build.py"), "--brand", base], cwd=ROOT / "android-tv",
                               env=env, capture_output=True, text=True, timeout=1200)
            logf.write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "build failed")
            got = apk_version(WEB_APK)
            if src and (not got or got[0] < src[0]):
                raise RuntimeError(f"the build finished but {WEB_APK.name} is still version {got[1] if got else '?'}")
            self.state.pop("build_failed_for", None)
            log.info("built the TV app %s (build %s)", got[1], got[0])
        except Exception as e:
            self.build_error = f"The TV app build failed: {e} (details in {logf})"
            self.state["build_failed_for"] = src[0] if src else None
            log.warning("%s", self.build_error)
        finally:
            self.building = False
            self._save()

    def tvapp_latest(self):
        if not WEB_APK.is_file():
            return {"available": False}
        v = apk_version(WEB_APK)
        st = WEB_APK.stat()
        key = (st.st_size, st.st_mtime)
        if getattr(self, "_sha", (None, None))[0] != key:
            self._sha = (key, hashlib.sha256(WEB_APK.read_bytes()).hexdigest())
        return {"available": bool(v), "versionCode": v[0] if v else None, "versionName": v[1] if v else None,
                "url": "/app/BarnesTV.apk", "size": st.st_size, "sha256": self._sha[1],
                "prompt": self.settings.get("tvapp_prompt", True) is not False}


WEB_APK = ROOT / "web" / "app" / "BarnesTV.apk"
