"""The Skip button on the TV page / TV app: how many skips viewers get.

Settings (Settings → TV remote): skip_mode "off" | "unlimited" | "limited"; with "limited", skip_limit skips per
skip_hours hours, as a rolling window (a skip frees up again skip_hours after it was used). With profiles on, each
profile can have its own allowance (skip_per_profile). Skipping from the admin page never counts.
"""
import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("tvremote")


class SkipRefused(Exception):
    def __init__(self, msg, status):
        super().__init__(msg)
        self.status = status


class SkipAllowance:
    def __init__(self, store):
        self.store = store
        self.path = Path(store.data_dir) / "state" / "tv_skips.json"
        self.mutex = threading.RLock()
        try:
            self.used = {k: [float(t) for t in v] for k, v in json.loads(self.path.read_text("utf-8")).items()}
        except Exception:
            self.used = {}

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.used), "utf-8")
            tmp.replace(self.path)
        except OSError as e:
            log.warning("couldn't save the skip counts: %s", e)

    def rules(self):
        st = self.store.settings
        mode = st.get("skip_mode") or "unlimited"
        if mode not in ("off", "unlimited", "limited"):
            mode = "unlimited"
        try:
            limit = max(1, int(st.get("skip_limit") or 3))
        except (TypeError, ValueError):
            limit = 3
        try:
            hours = min(168.0, max(0.25, float(st.get("skip_hours") or 1)))
        except (TypeError, ValueError):
            hours = 1.0
        return mode, limit, hours, bool(st.get("skip_per_profile", True))

    def _bucket(self, profile, per_profile):
        return profile["id"] if (profile and per_profile) else "*"

    def status(self, profile=None, now=None):
        now = now or time.time()
        mode, limit, hours, per_profile = self.rules()
        out = {"mode": mode, "limit": limit, "hours": hours, "per_profile": per_profile and bool(profile),
               "left": None, "next_at": None}
        if mode != "limited":
            return out
        with self.mutex:
            key = self._bucket(profile, per_profile)
            recent = sorted(t for t in self.used.get(key, []) if now - t < hours * 3600)
            self.used[key] = recent
        out["left"] = max(0, limit - len(recent))
        if recent and out["left"] < limit:
            # when the oldest skip in the window frees up (and with it, one more skip)
            out["next_at"] = recent[-limit if len(recent) >= limit else 0] + hours * 3600
        return out

    def use(self, profile, do_skip):
        """Check the allowance, skip (do_skip() returns what was skipped, or None if nothing), and count it."""
        with self.mutex:
            st = self.status(profile)
            if st["mode"] == "off":
                raise SkipRefused("The Skip button is turned off.", 403)
            if st["mode"] == "limited" and st["left"] <= 0:
                at = time.strftime("%I:%M %p", time.localtime(st["next_at"])).lstrip("0") if st["next_at"] else "later"
                hrs = f"{st['hours']:g} hour{'s' if st['hours'] != 1 else ''}"
                raise SkipRefused(f"No skips left: {st['limit']} every {hrs}. The next one frees up at {at}.", 429)
            skipped = do_skip()
            if skipped is None:
                raise SkipRefused("There's nothing to skip right now.", 400)
            if st["mode"] == "limited":
                _, _, _, per_profile = self.rules()
                self.used.setdefault(self._bucket(profile, per_profile), []).append(time.time())
                self._save()
            return skipped, self.status(profile)
