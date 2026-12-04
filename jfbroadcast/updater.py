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
  * the server reads the version of web/app/Bumperline.apk and of the app's source (android-tv/build.gradle);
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
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

log = logging.getLogger("update")

ROOT = Path(__file__).resolve().parent.parent          # the install folder (broadcast.py lives here)
DEFAULT_REPO = "d3isui/bumperline"
OLD_REPO = "d3isui/barnes-tv"      # the project's name before the rename: used only while the new name isn't found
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
    req = urllib.request.Request(url, headers={"User-Agent": f"Bumperline/{__version__}", "Accept": accept})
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


def _jdk_bins():
    """Folders that may hold a JDK's javac, best first. The server's own PATH comes first, but it's the PATH from when
    the server started (installing a JDK later doesn't change it until the server is started fresh), so on Windows the
    current PATH and JAVA_HOME are also read from the registry, and the usual install folders are searched."""
    seen, out = set(), []

    def add(d):
        if d:
            d = str(d).strip().strip('"')
            k = os.path.normcase(os.path.abspath(d)) if d else ""
            if k and k not in seen:
                seen.add(k)
                out.append(Path(d))

    exe = "javac.exe" if os.name == "nt" else "javac"
    w = shutil.which("javac")
    if w:
        add(Path(w).resolve().parent)
    if os.environ.get("JAVA_HOME"):
        add(Path(os.environ["JAVA_HOME"]) / "bin")
    if os.name == "nt":
        try:
            import winreg
            for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                              (winreg.HKEY_CURRENT_USER, "Environment")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for name in ("JAVA_HOME", "Path"):
                            try:
                                val = os.path.expandvars(winreg.QueryValueEx(k, name)[0])
                            except OSError:
                                continue
                            if name == "JAVA_HOME":
                                add(Path(val) / "bin")
                            else:
                                for part in val.split(";"):
                                    if part and (Path(part) / exe).is_file():
                                        add(part)
                except OSError:
                    pass
            for base in (r"SOFTWARE\JavaSoft\JDK", r"SOFTWARE\Eclipse Adoptium\JDK", r"SOFTWARE\Microsoft\JDK"):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
                        for i in range(winreg.QueryInfoKey(k)[0]):
                            sub = winreg.EnumKey(k, i)
                            for leaf in (sub, sub + r"\hotspot\MSI"):
                                try:
                                    with winreg.OpenKey(k, leaf) as kk:
                                        for name in ("JavaHome", "Path"):
                                            try:
                                                add(Path(winreg.QueryValueEx(kk, name)[0]) / "bin")
                                            except OSError:
                                                pass
                                except OSError:
                                    pass
                except OSError:
                    pass
        except ImportError:
            pass
        roots = [os.environ.get(v) for v in ("ProgramFiles", "ProgramW6432", "LOCALAPPDATA")] + [r"C:\Program Files"]
        pats = ["Java/jdk*", "Eclipse Adoptium/jdk*", "Microsoft/jdk*", "Zulu/zulu*", "Amazon Corretto/jdk*", "BellSoft/LibericaJDK*",
                "Programs/Eclipse Adoptium/jdk*", "Programs/Java/jdk*"]
        cands = [d for r in roots if r for pat in pats for d in Path(r).glob(pat)]
    elif sys.platform == "darwin":
        cands = list(Path("/Library/Java/JavaVirtualMachines").glob("*/Contents/Home"))
    else:
        cands = list(Path("/usr/lib/jvm").glob("*"))
    for d in sorted(cands, key=lambda d: vtuple(d.name), reverse=True):        # newest first
        add(d / "bin")
    return [d for d in out if (d / exe).is_file()]


def find_jdk():
    """The bin folder of a JDK (javac and java), or None."""
    exe = ".exe" if os.name == "nt" else ""
    for d in _jdk_bins():
        if (d / ("java" + exe)).is_file():
            return d
    return None


def tools_dir():
    env = os.environ.get("BUMPERLINE_TOOLS") or os.environ.get("BTV_TOOLS")
    if env:
        return Path(env)
    new, old = Path.home() / ".cache" / "bumperline-tools", Path.home() / ".cache" / "barnes-tv-tools"
    if old.is_dir() and not new.exists():      # downloaded before the rename: move them rather than download again
        try:
            old.rename(new)
        except OSError:
            return old
    return new


def keys_dir(root=ROOT):
    """Where the TV app's signing key lives: android-tv/, or BUMPERLINE_KEYS (Docker keeps it in the data volume)."""
    return Path(os.environ.get("BUMPERLINE_KEYS") or root / "android-tv")


def signing_key_here(root=ROOT):
    a = keys_dir(root)
    return (a / "keystore.properties").is_file() or (a / "barnes-tv.keystore").is_file()   # (the pre-1.14 key file)


def build_tools(root=ROOT):
    """What a TV app build needs on this computer: (env, missing[], jdk folder, tools missing?)."""
    missing = []
    jdk = find_jdk()
    if not jdk:
        missing.append("a Java JDK (javac): install one, e.g. from adoptium.net")
    if not signing_key_here(root):
        missing.append(f"the app's signing key: copy keystore.properties and its .keystore file into {keys_dir(root)} from the "
                       "computer where you built the app (a new key can't update the app already on your TVs), or, if no TV "
                       "has this app yet, create a new key")
    t = tools_dir()
    jar = Path(os.environ.get("ANDROID_JAR") or t / "ap" / "android-28" / "android.jar")
    dx = next(t.glob("d2j/*/lib/dx-*.jar"), None)
    tools_missing = not all(p and Path(p).is_file() for p in (jar, t / "apktool.jar", t / "signer.jar", dx))
    if tools_missing:
        missing.append(f"the build tools (Download the build tools fetches them into {t})")
    env = dict(os.environ, BUMPERLINE_TOOLS=str(t), ANDROID_JAR=str(jar))
    if jdk:
        env["PATH"] = str(jdk) + os.pathsep + env.get("PATH", "")
        env["JAVA_HOME"] = str(jdk.parent)
    return env, missing, jdk, tools_missing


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


def _reflow(lines):
    """Commit messages are wrapped at ~80 columns: join each paragraph / bullet back into one line."""
    out = []
    for line in lines:
        t = line.strip()
        if not t:
            if out and out[-1] != "":
                out.append("")
        elif re.match(r"^([-*•]|\d+\.)\s", t) or not out or out[-1] == "":
            out.append(t)
        else:
            out[-1] += " " + t
    return "\n".join(out).strip()


# ------------------------------------------------------------------------------------------------ the updater
class Updater:
    def __init__(self, app):
        self.app = app
        self.dir = Path(app.store.data_dir) / "updates"
        self.lock = threading.Lock()
        self.busy = ""              # "checking" | "installing" | "rolling back" | ""
        self.progress = ""
        self.building = False
        self.getting_tools = False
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
        default = OLD_REPO if self._old else DEFAULT_REPO
        r = (self.settings.get("update_repo") or default).strip().strip("/")
        r = re.sub(r"^https?://github\.com/", "", r)
        return r if re.fullmatch(r"[\w.-]+/[\w.-]+", r) else default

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
            try:
                self._fetch_latest()
            except Exception as e:
                if getattr(e, "code", None) != 404 or self._old or (self.settings.get("update_repo") or "").strip():
                    raise
                self._old = True               # the official project not found under its new name yet: try the old one
                self._fetch_latest()
            ver = self.state["latest"]["version"]
            self.state["error"] = ""
            if newer(ver, __version__) and not quiet:
                log.info("version %s is available (this is %s)", ver, __version__)
        except Exception as e:
            msg = getattr(e, "reason", None) or str(e)
            if getattr(e, "code", None) == 404:
                msg = (f"no releases found at github.com/{self.repo()}" if self.source() == "releases"
                       else f"github.com/{self.repo()} has no branch called {self.branch()}")
            elif getattr(e, "code", None) == 403:
                msg = "GitHub is limiting how often this address can ask; try again in an hour"
            self.state["error"] = f"Couldn't check for updates: {msg}"
            log.warning("%s", self.state["error"])
        finally:
            self.state["checked"] = time.time()
            self.busy = ""
            self._save()
        return self.status()

    _old = False

    def _fetch_latest(self):
        if self.source() == "releases":
            self.state["latest"] = self._latest_release()
        else:
            self.state["latest"] = self._latest_on_branch()

    def source(self):
        """Where versions come from: "branch" (every version pushed to the branch, the default) or "releases"."""
        return "releases" if self.settings.get("update_source") == "releases" else "branch"

    def branch(self):
        b = (self.settings.get("update_branch") or "main").strip()
        return b if re.fullmatch(r"[\w./-]+", b) else "main"

    def _latest_release(self):
        with _get(f"{self.api_base()}/repos/{self.repo()}/releases/latest", timeout=20) as r:
            rel = json.loads(r.read().decode("utf-8"))
        ver = (rel.get("tag_name") or rel.get("name") or "").lstrip("vV")
        if not re.match(r"^\d+\.\d+", ver):
            raise ValueError(f"the latest release has no version number ({rel.get('tag_name')!r})")
        return {"version": ver, "tag": rel.get("tag_name"), "name": rel.get("name") or ver,
                "notes": (rel.get("body") or "")[:20000], "published": rel.get("published_at"),
                "zip": rel.get("zipball_url"), "page": rel.get("html_url")}

    def _latest_on_branch(self):
        """The version at the newest commit of the branch: its jfbroadcast/__init__.py, pinned to that commit (the
        download is that exact commit), with notes from the commit messages of every version since this one."""
        api, repo, br = self.api_base(), self.repo(), self.branch()
        with _get(f"{api}/repos/{repo}/commits?sha={urllib.parse.quote(br)}&per_page=40", timeout=20) as r:
            commits = json.loads(r.read().decode("utf-8"))
        if not commits:
            raise ValueError(f"no commits on {br}")
        head = commits[0]
        sha = head["sha"]
        with _get(f"{api}/repos/{repo}/contents/jfbroadcast/__init__.py?ref={sha}", timeout=20,
                  accept="application/vnd.github.raw") as r:
            m = re.search(r'__version__\s*=\s*"([^"]+)"', r.read().decode("utf-8", "replace"))
        if not m:
            raise ValueError("couldn't read the version on " + br)
        ver = m.group(1)
        notes = []
        for c in commits:
            msg = ((c.get("commit") or {}).get("message") or "").strip()
            first, _, rest = msg.partition("\n")
            mv = re.match(r"^v?(\d+\.\d+(?:\.\d+)?)\s*[:\-–]\s*(.*)$", first)
            if not mv or not newer(mv.group(1), __version__) or newer(mv.group(1), ver):
                continue
            body = _reflow([line for line in rest.strip().splitlines()
                            if not re.match(r"^(Co-Authored-By|Claude-Session|Signed-off-by):", line, re.I)])
            notes.append(f"### {mv.group(1)}: {mv.group(2)}" + (f"\n{body}" if body else ""))
        when = ((head.get("commit") or {}).get("committer") or {}).get("date")
        return {"version": ver, "sha": sha, "name": ver, "notes": "\n\n".join(notes)[:20000], "published": when,
                "zip": f"{api}/repos/{repo}/zipball/{sha}", "page": f"https://github.com/{repo}/commits/{br}"}

    def available(self):
        lt = self.state.get("latest") or {}
        return lt if lt.get("version") and newer(lt["version"], __version__) else None

    def status(self):
        lt = self.state.get("latest") or {}
        rb = self.rollback_info()
        apk = WEB_APK.is_file() and apk_version(WEB_APK)
        src = source_app_version()
        env, missing, jdk, tools_missing = build_tools()
        return {
            "version": __version__, "latest": lt or None, "available": bool(self.available()),
            "checked": self.state.get("checked"), "error": self.state.get("error") or "",
            "mode": self.settings.get("update_mode") or "notify", "hour": int(self.settings.get("update_hour", 4)),
            "repo": self.repo(), "source": self.source(), "branch": self.branch(), "busy": self.busy, "progress": self.progress,
            "last_install": self.state.get("last_install"), "rollback": None if IN_DOCKER else rb, "git": self.git_checkout(),
            "docker": IN_DOCKER, "docker_hint": DOCKER_UPDATE if IN_DOCKER else "",
            "tvapp": {"apk": {"code": apk[0], "name": apk[1]} if apk else None,
                      "source": {"code": src[0], "name": src[1]} if src else None,
                      "can_build": not missing, "missing": missing, "building": self.building,
                      "jdk": str(jdk) if jdk else None, "tools_missing": tools_missing, "getting_tools": self.getting_tools,
                      "build_error": self.build_error, "keys": str(keys_dir()),
                      "can_make_key": not signing_key_here() and bool(jdk) and not (apk and apk[0]),
                      "no_key": not signing_key_here(), "outdated": bool(apk and src and src[0] > apk[0]),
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
        if mode == "auto" and self.available() and not self.busy and not IN_DOCKER:
            hour = int(self.settings.get("update_hour", 4))
            if time.localtime().tm_hour == hour % 24 and not self._anyone_watching():
                log.info("installing the update to %s automatically", self.available()["version"])
                self.install()
                return                        # the TV app is built after the restart, by the new version
        self.maybe_rebuild_tvapp()

    def _anyone_watching(self):
        try:
            return any(s.get("viewers") for s in self.app.sessions.status().values())
        except Exception:
            return False

    # ---- installing
    def install(self, background=False):
        if IN_DOCKER:
            return {"ok": False, "error": DOCKER_UPDATE}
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
        if IN_DOCKER:
            return {"ok": False, "error": "In Docker, go back to an earlier version by running that version's image."}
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

    def _restart_pending(self):
        """True when the files on disk are a newer version than the code running now (an update waiting to restart)."""
        try:
            m = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "jfbroadcast" / "__init__.py").read_text(encoding="utf-8"))
            return bool(m) and m.group(1) != __version__
        except OSError:
            return False

    def _restart_soon(self):
        def go():
            time.sleep(1.5)
            self.app.restart()
        threading.Thread(target=go, daemon=True, name="update-restart").start()

    # ---- the TV app
    def maybe_rebuild_tvapp(self, force=False):
        """Rebuild web/app/Bumperline.apk when the app's source is newer than the built APK (or when asked)."""
        if self.building:
            return {"ok": False, "error": "Already building."}
        if self._restart_pending():
            # an update's files are in but this process is still the old version: the build would get the old
            # version's branding (its artwork and caches), so leave it to the new version after the restart
            return {"ok": False, "error": "Restarting with the update first; the TV app is built after that."}
        src = source_app_version()
        apk = WEB_APK.is_file() and apk_version(WEB_APK)
        if not force:
            if self.settings.get("tvapp_rebuild", True) is False or not (src and apk and src[0] > apk[0]):
                return {"ok": False}
            if self.state.get("build_failed_for") == src[0]:       # don't retry a failing build every ten minutes
                return {"ok": False}
        env, missing, _jdk, _t = build_tools()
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
            (WEB_APK.parent / "BarnesTV.apk").unlink(missing_ok=True)     # the app's file name before the rename
        except Exception as e:
            self.build_error = f"The TV app build failed: {e} (details in {logf})"
            self.state["build_failed_for"] = src[0] if src else None
            log.warning("%s", self.build_error)
        finally:
            self.building = False
            self._save()

    def make_key(self):
        """Create a new signing key for the TV app (only when there's none: a new key can't update an app that TVs
        already have, so on a server whose TVs have the app, copy the old key over instead)."""
        if signing_key_here():
            return {"ok": False, "error": "There's already a signing key."}
        if not find_jdk():
            return {"ok": False, "error": "Creating a key needs a Java JDK (keytool)."}
        env = dict(os.environ)
        env["PATH"] = str(find_jdk()) + os.pathsep + env.get("PATH", "")
        r = subprocess.run([sys.executable, str(ROOT / "android-tv" / "build.py"), "--keystore-only"], cwd=ROOT / "android-tv",
                           env=env, capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not signing_key_here():
            return {"ok": False, "error": ((r.stderr or r.stdout).strip().splitlines() or ["couldn't create the key"])[-1]}
        log.info("created a new signing key for the TV app in %s", keys_dir())
        self.state.pop("build_failed_for", None)
        self._save()
        self.maybe_rebuild_tvapp(force=True)
        return {"ok": True, "keys": str(keys_dir())}

    def get_tools(self):
        """Download the TV app's build tools (android-tv/build.py --get-tools), checked against known checksums."""
        if self.getting_tools:
            return {"ok": False, "error": "Already downloading."}
        self.getting_tools = True
        self.build_error = ""

        def go():
            try:
                env = dict(os.environ, BUMPERLINE_TOOLS=str(tools_dir()))
                r = subprocess.run([sys.executable, str(ROOT / "android-tv" / "build.py"), "--get-tools"], cwd=ROOT / "android-tv",
                                   env=env, capture_output=True, text=True, timeout=1800)
                if r.returncode != 0:
                    raise RuntimeError(((r.stderr or r.stdout).strip().splitlines() or ["failed"])[-1])
                log.info("downloaded the TV app build tools into %s", tools_dir())
                self.state.pop("build_failed_for", None)
                self._save()
                self.maybe_rebuild_tvapp()          # if an update is already waiting, build it now
            except Exception as e:
                self.build_error = f"Couldn't download the build tools: {e}"
                log.warning("%s", self.build_error)
            finally:
                self.getting_tools = False
        threading.Thread(target=go, daemon=True, name="tvapp-tools").start()
        return {"ok": True, "started": True}

    def tvapp_latest(self):
        if not WEB_APK.is_file():
            return {"available": False}
        v = apk_version(WEB_APK)
        st = WEB_APK.stat()
        key = (st.st_size, st.st_mtime)
        if getattr(self, "_sha", (None, None))[0] != key:
            self._sha = (key, hashlib.sha256(WEB_APK.read_bytes()).hexdigest())
        return {"available": bool(v), "versionCode": v[0] if v else None, "versionName": v[1] if v else None,
                "url": "/app/Bumperline.apk", "size": st.st_size, "sha256": self._sha[1],
                "prompt": self.settings.get("tvapp_prompt", True) is not False}


WEB_APK = ROOT / "web" / "app" / "Bumperline.apk"
# the Docker image sets this: there, updates come as a new image (files changed inside a container are lost when
# it's replaced), so the updater only tells you about new versions
IN_DOCKER = bool(os.environ.get("BUMPERLINE_DOCKER"))
DOCKER_UPDATE = ("This server runs in Docker: update it by pulling the new image, e.g. "
                 "docker compose pull && docker compose up -d (or, if you build the image yourself: "
                 "git pull && docker compose up -d --build).")
