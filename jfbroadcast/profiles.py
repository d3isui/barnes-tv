"""Viewer profiles: the "Who's watching?" screen on the TV page and the TV app.

Each profile has a name, a picture and an optional PIN or password, and can hide channels it doesn't want to see.
A Kids profile only ever sees channels marked as Kids channels; its code (if it has one) is asked when someone wants
to *leave* it, so a child can't wander off into the grown-up channels. The Guest profile needs no code, and the admin
chooses which channels it can see.

The server enforces what a profile may watch: the TV page sends its profile sign-in with the channel list, the stream
and casting requests. Jellyfin, Plex and IPTV apps don't use profiles (Jellyfin has its own users).
"""
import hashlib
import hmac
import io
import json
import logging
import math
import re
import secrets
import threading
import time
from pathlib import Path

log = logging.getLogger("profiles")

KINDS = ("regular", "kids", "guest")
LOCKS = ("none", "pin", "password")
GUEST_ID = "guest"
DEFAULT_SETTINGS = {
    "enabled": False,          # show "Who's watching?" on the TV page / TV app
    "ask_each_time": True,     # ask every time the TV turns on (otherwise each device remembers its profile)
    "allow_create": True,      # people can add their own profiles from the TV
}
MAX_PROFILES = 24
MAX_FAILS, FAIL_WINDOW, COOLDOWN = 5, 300, 60
PICTURE_RE = re.compile(r"[a-f0-9]{12}")


def _hash(code, salt):
    return hashlib.pbkdf2_hmac("sha256", code.encode(), bytes.fromhex(salt), 120_000).hex()


def _tok_key(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


class ProfileError(Exception):
    """A user-facing message (wrong code, bad name, ...)."""
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


class Profiles:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "profiles.json"
        self.pics = Path(data_dir) / "avatars"
        self.mutex = threading.RLock()
        self.fails, self.lockout = {}, {}
        self._load()

    # ------------------------------------------------------------------ storage
    def _load(self):
        try:
            d = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            d = {}
        except Exception as e:
            log.warning("couldn't read %s (%s); starting with no profiles", self.path, e)
            d = {}
        self.settings = {**DEFAULT_SETTINGS, **{k: v for k, v in (d.get("settings") or {}).items() if k in DEFAULT_SETTINGS}}
        self.profiles = [p for p in d.get("profiles") or [] if isinstance(p, dict) and p.get("id")]
        self.gallery = [g for g in d.get("gallery") or [] if isinstance(g, str) and PICTURE_RE.fullmatch(g)]
        self.sessions = {k: v for k, v in (d.get("sessions") or {}).items() if isinstance(v, dict)}
        if not self.get(GUEST_ID):
            self.profiles.append({"id": GUEST_ID, "name": "Guest", "kind": "guest", "avatar": "a:0", "lock": "none",
                                  "hidden": [], "by": "admin", "enabled": True, "created": time.time()})

    def _save(self):
        with self.mutex:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"settings": self.settings, "profiles": self.profiles, "gallery": self.gallery,
                                       "sessions": self.sessions}, indent=1), "utf-8")
            tmp.replace(self.path)

    # ------------------------------------------------------------------ lookups
    @property
    def enabled(self):
        return bool(self.settings.get("enabled"))

    def get(self, pid):
        return next((p for p in self.profiles if p.get("id") == pid), None)

    def offered(self):
        """Profiles shown on the "Who's watching?" screen, Guest last."""
        out = [p for p in self.profiles if p["kind"] != "guest"]
        g = self.get(GUEST_ID)
        if g and g.get("enabled", True):
            out.append(g)
        return out

    @staticmethod
    def avatar_url(ref):
        ref = str(ref or "a:0")
        if ref.startswith("u:") and PICTURE_RE.fullmatch(ref[2:]):
            return f"/avatars/u/{ref[2:]}.png"
        n = int(ref[2:]) if ref.startswith("a:") and ref[2:].isdigit() else 0
        return f"/avatars/a{n % AVATAR_COUNT}.svg"

    def public(self, p):
        """What any TV may know about a profile (never the code)."""
        return {"id": p["id"], "name": p["name"], "kind": p["kind"], "lock": p.get("lock", "none"),
                "avatar": p.get("avatar") or "a:0", "avatar_url": self.avatar_url(p.get("avatar")),
                "by": p.get("by", "admin")}

    def mine(self, p):
        """What the signed-in profile (or the admin) sees about it."""
        return dict(self.public(p), hidden=list(p.get("hidden") or []), enabled=p.get("enabled", True),
                    has_code=bool(p.get("hash")))

    def gallery_list(self):
        return ([{"ref": f"a:{i}", "url": f"/avatars/a{i}.svg"} for i in range(1, AVATAR_COUNT)] +
                [{"ref": f"u:{g}", "url": f"/avatars/u/{g}.png", "uploaded": True} for g in self.gallery])

    def tv_info(self):
        return dict(self.settings, profiles=[self.public(p) for p in self.offered()], gallery=self.gallery_list())

    def admin_info(self):
        return dict(settings=dict(self.settings), profiles=[self.mine(p) for p in self.profiles],
                    gallery=self.gallery_list(), avatar_count=AVATAR_COUNT)

    # ------------------------------------------------------------------ what a profile can watch
    @staticmethod
    def can_watch(p, ch):
        if not p or not ch:
            return bool(ch)
        if ch.get("id") in (p.get("hidden") or []):
            return False
        if p.get("kind") == "kids" and not ch.get("kids"):
            return False
        return True

    # ------------------------------------------------------------------ codes
    @staticmethod
    def _check_new_code(lock, code):
        code = str(code or "")
        if lock == "pin" and not (code.isdigit() and 4 <= len(code) <= 8):
            raise ProfileError("A PIN is 4 to 8 digits")
        if lock == "password" and not (4 <= len(code) <= 64):
            raise ProfileError("A password needs at least 4 characters")
        return code

    def _verify(self, p, code, ip):
        if not p.get("hash") or p.get("lock", "none") == "none":
            return True
        now, key = time.time(), (ip, p["id"])
        with self.mutex:
            if self.lockout.get(key, 0) > now:
                raise ProfileError(f"Too many wrong tries. Wait {int(self.lockout[key] - now) + 1} seconds.", 429)
            if isinstance(code, str) and code and hmac.compare_digest(_hash(code, p.get("salt") or "00"), p["hash"]):
                self.fails.pop(key, None)
                return True
            fails = [t for t in self.fails.get(key, []) if now - t < FAIL_WINDOW] + [now]
            self.fails[key] = fails
            if len(fails) >= MAX_FAILS:
                self.lockout[key], self.fails[key] = now + COOLDOWN, []
                log.warning("profile %s: too many wrong codes from %s", p["name"], ip)
                raise ProfileError(f"Too many wrong tries. Wait {COOLDOWN} seconds.", 429)
        raise ProfileError("Wrong PIN" if p.get("lock") == "pin" else "Wrong password", 403)

    @staticmethod
    def exit_locked(p):
        """A Kids profile with a code: leaving it needs the code."""
        return bool(p and p.get("kind") == "kids" and p.get("lock", "none") != "none" and p.get("hash"))

    # ------------------------------------------------------------------ sign-in (one token per device)
    def login(self, pid, code, ip):
        p = self.get(pid)
        if not p or (p["kind"] == "guest" and not p.get("enabled", True)):
            raise ProfileError("That profile is gone", 404)
        if p["kind"] != "kids":           # a Kids profile's code guards the way out, not the way in
            self._verify(p, code, ip)
        token = secrets.token_urlsafe(24)
        with self.mutex:
            self.sessions[_tok_key(token)] = {"id": p["id"], "at": time.time()}
            # forget sign-ins nobody has used for 180 days
            old = time.time() - 180 * 86400
            for k in [k for k, v in self.sessions.items() if v.get("seen", v.get("at", 0)) < old]:
                del self.sessions[k]
            self._save()
        log.info("profile %s signed in from %s", p["name"], ip)
        return token, p

    def resolve(self, token):
        """The profile a sign-in belongs to, or None."""
        if not token:
            return None
        s = self.sessions.get(_tok_key(token))
        p = s and self.get(s.get("id"))
        if not p or (p["kind"] == "guest" and not p.get("enabled", True)):
            return None
        if time.time() - s.get("seen", 0) > 3600:
            s["seen"] = time.time()          # saved with the next change; only used to forget old sign-ins
        return p

    def logout(self, token, code, ip):
        p = self.resolve(token)
        if p and self.exit_locked(p):
            self._verify(p, code, ip)
        with self.mutex:
            if self.sessions.pop(_tok_key(token or ""), None) is not None:
                self._save()
        return True

    def _drop_sessions(self, pid, keep=None):
        keep = _tok_key(keep) if keep else None
        for k in [k for k, v in self.sessions.items() if v.get("id") == pid and k != keep]:
            del self.sessions[k]

    # ------------------------------------------------------------------ changes
    def _apply(self, p, data, admin, current=None, ip="", token=None):
        if "name" in data:
            name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()[:24]
            if not name:
                raise ProfileError("Give the profile a name")
            if any(o["id"] != p["id"] and o["name"].lower() == name.lower() for o in self.profiles):
                raise ProfileError(f"There's already a profile called {name}")
            p["name"] = name
        if "avatar" in data:
            ref = str(data.get("avatar") or "a:0")
            if ref.startswith("u:") and not (self.pics / f"{ref[2:]}.png").is_file():
                raise ProfileError("That picture is gone")
            p["avatar"] = ref if (ref.startswith("u:") or re.fullmatch(r"a:\d+", ref)) else "a:0"
        if "hidden" in data:
            p["hidden"] = [str(c) for c in (data.get("hidden") or []) if c][:500]
        if admin and "kind" in data and p["kind"] != "guest":
            if data["kind"] not in ("regular", "kids"):
                raise ProfileError("Unknown profile type")
            p["kind"] = data["kind"]
        if admin and "enabled" in data and p["kind"] == "guest":
            p["enabled"] = bool(data["enabled"])
        if "lock" in data and p["kind"] != "guest":
            lock = data.get("lock") or "none"
            if lock not in LOCKS:
                raise ProfileError("Unknown lock type")
            new_code = data.get("code")
            changing = lock != p.get("lock", "none") or bool(new_code)
            if changing and not admin and p.get("hash"):
                self._verify(p, current, ip)           # changing or removing a code needs the old one
            if lock == "none":
                p.update(lock="none", hash="", salt="")
            elif new_code:
                code = self._check_new_code(lock, new_code)
                salt = secrets.token_hex(16)
                p.update(lock=lock, hash=_hash(code, salt), salt=salt)
            elif lock != p.get("lock") or not p.get("hash"):
                raise ProfileError("Choose the PIN" if lock == "pin" else "Choose the password")
            if changing and p["kind"] != "kids":
                self._drop_sessions(p["id"], keep=token)   # sign out the other devices (Kids devices stay put)

    def create(self, data, admin, ip=""):
        with self.mutex:
            if len(self.profiles) >= MAX_PROFILES:
                raise ProfileError("That's the most profiles there can be")
            if not admin and not self.settings.get("allow_create", True):
                raise ProfileError("Adding profiles from the TV is turned off", 403)
            p = {"id": "p" + secrets.token_hex(5), "name": "", "kind": "regular", "avatar": "a:1", "lock": "none",
                 "hidden": [], "by": "admin" if admin else "tv", "created": time.time()}
            kind = data.get("kind") or "regular"
            if kind not in ("regular", "kids"):
                raise ProfileError("Unknown profile type")
            p["kind"] = kind
            self._apply(p, dict({"name": "", "lock": "none"}, **data), admin=True, ip=ip)
            self.profiles.append(p)
            self._save()
            log.info("profile %s added (%s, from %s)", p["name"], p["kind"], "admin" if admin else ip)
            return p

    def update(self, pid, data, admin, current=None, ip="", token=None):
        with self.mutex:
            p = self.get(pid)
            if not p:
                raise ProfileError("That profile is gone", 404)
            if not admin and p["kind"] == "guest":
                raise ProfileError("The Guest profile is set up in the admin page", 403)
            trial = json.loads(json.dumps(p))
            self._apply(trial, data, admin, current, ip, token)
            old_pic = p.get("avatar")
            p.clear()
            p.update(trial)
            if old_pic != p.get("avatar"):
                self._forget_picture(old_pic)       # their own uploaded picture, once nothing uses it
            self._save()
            return p

    def delete(self, pid, admin, current=None, ip=""):
        with self.mutex:
            p = self.get(pid)
            if not p:
                return
            if p["kind"] == "guest":
                raise ProfileError("The Guest profile can be turned off, not deleted")
            if not admin:
                if p.get("by") == "admin":
                    raise ProfileError("This profile was set up in the admin page, so it can only be removed there", 403)
                self._verify(p, current, ip)
            self.profiles.remove(p)
            self._drop_sessions(pid)
            self._forget_picture(p.get("avatar"))
            self._save()
            log.info("profile %s removed", p["name"])

    def sign_out_everywhere(self, pid):
        with self.mutex:
            self._drop_sessions(pid)
            self._save()

    def update_settings(self, patch):
        with self.mutex:
            for k in DEFAULT_SETTINGS:
                if k in patch:
                    self.settings[k] = bool(patch[k])
            self._save()
            return dict(self.settings)

    def channel_removed(self, cid):
        with self.mutex:
            for p in self.profiles:
                if cid in (p.get("hidden") or []):
                    p["hidden"].remove(cid)
            self._save()

    # ------------------------------------------------------------------ pictures
    def save_picture(self, data, gallery=False):
        """Store an uploaded picture as a 256 px square; returns its avatar reference."""
        from PIL import Image, ImageOps
        if not data or len(data) > 15 * 1024 * 1024:
            raise ProfileError("Pick a picture smaller than 15 MB")
        try:
            im = Image.open(io.BytesIO(data))
            im = ImageOps.exif_transpose(im).convert("RGBA")
        except Exception:
            raise ProfileError("That doesn't look like a picture")
        im = ImageOps.fit(im, (256, 256), Image.LANCZOS)
        name = secrets.token_hex(6)
        self.pics.mkdir(parents=True, exist_ok=True)
        im.save(self.pics / f"{name}.png", optimize=True)
        if gallery:
            with self.mutex:
                self.gallery.append(name)
                self._save()
        return "u:" + name

    def _forget_picture(self, ref):
        """Delete a profile's own uploaded picture once nothing uses it."""
        if not (isinstance(ref, str) and ref.startswith("u:")):
            return
        name = ref[2:]
        if name in self.gallery or any(p.get("avatar") == ref for p in self.profiles):
            return
        try:
            (self.pics / f"{name}.png").unlink()
        except OSError:
            pass

    def remove_from_gallery(self, name):
        with self.mutex:
            if name in self.gallery:
                self.gallery.remove(name)
                self._save()
            self._forget_picture("u:" + name)

    def picture(self, name):
        p = self.pics / f"{name}.png"
        return p.read_bytes() if PICTURE_RE.fullmatch(name) and p.is_file() else None


# ---------------------------------------------------------------------- generated avatars
INK = "#1f2937"


def _eyes(y=52, dx=11, r=3.6, c=INK):
    return f'<circle cx="{50 - dx}" cy="{y}" r="{r}" fill="{c}"/><circle cx="{50 + dx}" cy="{y}" r="{r}" fill="{c}"/>'


def _cheeks(y=62, dx=19, c="#f472b6"):
    return f'<circle cx="{50 - dx}" cy="{y}" r="4.5" fill="{c}" opacity=".45"/><circle cx="{50 + dx}" cy="{y}" r="4.5" fill="{c}" opacity=".45"/>'


def _stroke(d, w=3, c=INK):
    return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>'


AVATARS = [
    # 0: a plain person (the Guest picture)
    ("#64748b", '<circle cx="50" cy="40" r="17" fill="#e2e8f0"/><path d="M17 96a33 31 0 0 1 66 0z" fill="#e2e8f0"/>'),
    # 1: cat
    ("#14b8a6", '<polygon points="24,44 28,12 50,30" fill="#fb923c"/><polygon points="76,44 72,12 50,30" fill="#fb923c"/>'
                '<polygon points="29,36 31,20 42,30" fill="#fed7aa"/><polygon points="71,36 69,20 58,30" fill="#fed7aa"/>'
                '<circle cx="50" cy="57" r="29" fill="#fb923c"/>'
                '<ellipse cx="39" cy="53" rx="3.5" ry="5" fill="#1f2937"/><ellipse cx="61" cy="53" rx="3.5" ry="5" fill="#1f2937"/>'
                '<polygon points="46.5,62 53.5,62 50,66" fill="#f472b6"/>' + _stroke("M50 66q-4 5-8 1M50 66q4 5 8 1", 2.2)
                + _stroke("M30 63h-12M30 67l-11 3M70 63h12M70 67l11 3", 1.6, "#7c2d12")),
    # 2: bear
    ("#facc15", '<circle cx="27" cy="32" r="12" fill="#92400e"/><circle cx="73" cy="32" r="12" fill="#92400e"/>'
                '<circle cx="27" cy="32" r="6" fill="#d97706"/><circle cx="73" cy="32" r="6" fill="#d97706"/>'
                '<circle cx="50" cy="57" r="30" fill="#b45309"/><ellipse cx="50" cy="68" rx="14" ry="11" fill="#fde68a"/>'
                + _eyes(51) + '<ellipse cx="50" cy="63" rx="5.5" ry="4" fill="#1f2937"/>' + _stroke("M50 66v4M44 71q6 5 12 0", 2.4)),
    # 3: bunny
    ("#a78bfa", '<ellipse cx="38" cy="24" rx="8.5" ry="21" fill="#f8fafc"/><ellipse cx="62" cy="24" rx="8.5" ry="21" fill="#f8fafc"/>'
                '<ellipse cx="38" cy="25" rx="4" ry="15" fill="#f9a8d4"/><ellipse cx="62" cy="25" rx="4" ry="15" fill="#f9a8d4"/>'
                '<circle cx="50" cy="61" r="27" fill="#f8fafc"/>' + _eyes(57, 10) + '<ellipse cx="50" cy="65" rx="3.6" ry="2.6" fill="#f472b6"/>'
                + _stroke("M50 67q-3 4-6 2M50 67q3 4 6 2", 2) + _cheeks(68, 17)),
    # 4: robot
    ("#3b82f6", '<path d="M50 28V17" stroke="#cbd5e1" stroke-width="3"/><circle cx="50" cy="14" r="4.5" fill="#f87171"/>'
                '<rect x="15" y="45" width="8" height="16" rx="3" fill="#94a3b8"/><rect x="77" y="45" width="8" height="16" rx="3" fill="#94a3b8"/>'
                '<rect x="22" y="28" width="56" height="50" rx="11" fill="#cbd5e1"/>'
                '<circle cx="38" cy="49" r="8" fill="#1e293b"/><circle cx="62" cy="49" r="8" fill="#1e293b"/>'
                '<circle cx="38" cy="49" r="3.5" fill="#38bdf8"/><circle cx="62" cy="49" r="3.5" fill="#38bdf8"/>'
                '<rect x="35" y="63" width="30" height="8" rx="3" fill="#1e293b"/>'
                '<path d="M42.5 63v8M50 63v8M57.5 63v8" stroke="#cbd5e1" stroke-width="1.6"/>'),
    # 5: one-eyed monster
    ("#f472b6", '<polygon points="28,36 22,12 40,30" fill="#fef08a"/><polygon points="72,36 78,12 60,30" fill="#fef08a"/>'
                '<circle cx="50" cy="57" r="31" fill="#4ade80"/><circle cx="50" cy="49" r="13" fill="#fff"/>'
                '<circle cx="51" cy="50" r="6" fill="#1f2937"/><circle cx="53.5" cy="47.5" r="2" fill="#fff"/>'
                '<path d="M35 67q15 14 30 0z" fill="#1f2937"/><path d="M41 67.6h5v4.5h-5zM54 67.6h5v4.5h-5z" fill="#fff"/>'),
    # 6: smiley
    ("#ef4444", '<circle cx="50" cy="52" r="31" fill="#fde047"/>' + _stroke("M35 47q5-7 10 0M55 47q5-7 10 0", 3.2)
                + _stroke("M35 60q15 15 30 0", 3.4) + _cheeks(58, 23)),
    # 7: fox
    ("#22c55e", '<polygon points="22,46 24,12 46,32" fill="#f97316"/><polygon points="78,46 76,12 54,32" fill="#f97316"/>'
                '<polygon points="27,38 28,21 40,32" fill="#7c2d12"/><polygon points="73,38 72,21 60,32" fill="#7c2d12"/>'
                '<path d="M17 44Q50 26 83 44Q78 72 50 86Q22 72 17 44Z" fill="#f97316"/>'
                '<path d="M30 62Q50 54 70 62Q62 78 50 86Q38 78 30 62Z" fill="#fff7ed"/>'
                + _eyes(53, 12, 3.5) + '<circle cx="50" cy="80" r="4" fill="#1f2937"/>'),
    # 8: panda
    ("#34d399", '<circle cx="27" cy="32" r="12" fill="#1f2937"/><circle cx="73" cy="32" r="12" fill="#1f2937"/>'
                '<circle cx="50" cy="57" r="30" fill="#f8fafc"/>'
                '<ellipse cx="38" cy="54" rx="7.5" ry="10" fill="#1f2937" transform="rotate(28 38 54)"/>'
                '<ellipse cx="62" cy="54" rx="7.5" ry="10" fill="#1f2937" transform="rotate(-28 62 54)"/>'
                '<circle cx="39" cy="53" r="2.6" fill="#fff"/><circle cx="61" cy="53" r="2.6" fill="#fff"/>'
                '<ellipse cx="50" cy="66" rx="4.5" ry="3.2" fill="#1f2937"/>' + _stroke("M45 71q5 4 10 0", 2.2)),
    # 9: frog
    ("#1e3a8a", '<circle cx="33" cy="36" r="13" fill="#4ade80"/><circle cx="67" cy="36" r="13" fill="#4ade80"/>'
                '<ellipse cx="50" cy="60" rx="35" ry="26" fill="#4ade80"/>'
                '<circle cx="33" cy="35" r="8" fill="#fff"/><circle cx="67" cy="35" r="8" fill="#fff"/>'
                '<circle cx="34" cy="36" r="4" fill="#1f2937"/><circle cx="66" cy="36" r="4" fill="#1f2937"/>'
                + _stroke("M28 63q22 17 44 0", 3.2) + _cheeks(62, 25)),
    # 10: alien
    ("#312e81", _stroke("M40 32L31 13M60 32L69 13", 3, "#a3e635")
                + '<circle cx="31" cy="12" r="4.5" fill="#f472b6"/><circle cx="69" cy="12" r="4.5" fill="#f472b6"/>'
                '<ellipse cx="50" cy="56" rx="27" ry="31" fill="#a3e635"/>'
                '<ellipse cx="39" cy="54" rx="8" ry="11.5" fill="#1f2937" transform="rotate(-22 39 54)"/>'
                '<ellipse cx="61" cy="54" rx="8" ry="11.5" fill="#1f2937" transform="rotate(22 61 54)"/>'
                '<circle cx="37" cy="50" r="2.2" fill="#fff"/><circle cx="59" cy="50" r="2.2" fill="#fff"/>'
                + _stroke("M44 74q6 4 12 0", 2.4)),
    # 11: owl
    ("#fb923c", '<polygon points="22,36 26,14 40,30" fill="#78350f"/><polygon points="78,36 74,14 60,30" fill="#78350f"/>'
                '<ellipse cx="50" cy="59" rx="31" ry="32" fill="#78350f"/>'
                '<circle cx="37" cy="51" r="12.5" fill="#fef3c7"/><circle cx="63" cy="51" r="12.5" fill="#fef3c7"/>'
                '<circle cx="37" cy="51" r="5.5" fill="#1f2937"/><circle cx="63" cy="51" r="5.5" fill="#1f2937"/>'
                '<polygon points="45,62 55,62 50,71" fill="#f59e0b"/>'
                + _stroke("M38 80q4 3 8 0M54 80q4 3 8 0", 2, "#d6a46b")),
    # 12: penguin
    ("#7dd3fc", '<ellipse cx="50" cy="56" rx="31" ry="33" fill="#1f2937"/>'
                '<circle cx="41" cy="58" r="15" fill="#f8fafc"/><circle cx="59" cy="58" r="15" fill="#f8fafc"/>'
                + _eyes(54, 8, 3.2) + '<ellipse cx="50" cy="63" rx="6.5" ry="3.8" fill="#f59e0b"/>' + _cheeks(64, 16)),
    # 13: ghost
    ("#7c3aed", '<path d="M23 86V48a27 27 0 0 1 54 0v38l-9-7-9 7-9-7-9 7-9-7z" fill="#f8fafc"/>'
                '<ellipse cx="41" cy="50" rx="4.2" ry="6.2" fill="#1f2937"/><ellipse cx="59" cy="50" rx="4.2" ry="6.2" fill="#1f2937"/>'
                '<ellipse cx="50" cy="65" rx="4.5" ry="5.5" fill="#1f2937"/>' + _cheeks(59, 17)),
    # 14: dino
    ("#fde68a", '<polygon points="34,30 40,14 46,28" fill="#f97316"/><polygon points="45,27 51,10 57,27" fill="#f97316"/>'
                '<polygon points="55,28 61,14 67,31" fill="#f97316"/>'
                '<circle cx="50" cy="58" r="30" fill="#10b981"/>' + _eyes(51, 12, 4)
                + '<circle cx="45" cy="64" r="1.6" fill="#065f46"/><circle cx="55" cy="64" r="1.6" fill="#065f46"/>'
                + _stroke("M37 70q13 10 26 0", 3) + '<circle cx="32" cy="45" r="3" fill="#34d399"/><circle cx="70" cy="66" r="3.5" fill="#34d399"/>'),
    # 15: sun with sunglasses
    ("#0ea5e9", "".join(f'<path d="M50 50L{50 + 44 * math.cos(a * math.pi / 6):.1f} '
                            f'{50 + 44 * math.sin(a * math.pi / 6):.1f}" stroke="#fde047" stroke-width="6" stroke-linecap="round"/>'
                            for a in range(12))
                + '<circle cx="50" cy="50" r="27" fill="#fde047"/>'
                '<rect x="29" y="40" width="18" height="11" rx="4" fill="#1f2937"/><rect x="53" y="40" width="18" height="11" rx="4" fill="#1f2937"/>'
                '<path d="M47 44h6" stroke="#1f2937" stroke-width="2.5"/>' + _stroke("M38 60q12 10 24 0", 3.2)),
]
AVATAR_COUNT = len(AVATARS)


def avatar_svg(n):
    bg, art = AVATARS[n % AVATAR_COUNT]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="256" height="256">'
            f'<rect width="100" height="100" fill="{bg}"/>{art}</svg>')
