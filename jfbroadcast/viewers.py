"""Who's watching: a friendly description of each connection to a channel's stream."""
import re
import socket
import threading
import time
import urllib.parse

_names = {}          # ip -> (time looked up, host name or "")
_lock = threading.Lock()


def host_name(ip):
    """The device's network name (reverse DNS, looked up in the background and remembered for an hour)."""
    with _lock:
        hit = _names.get(ip)
        if hit and time.time() - hit[0] < 3600:
            return hit[1] or None
        _names[ip] = (time.time(), (hit or (0, ""))[1])       # mark as being looked up

    def look():
        name = ""
        try:
            name = socket.gethostbyaddr(ip)[0]
            if name == ip or name.endswith(".in-addr.arpa"):
                name = ""
        except Exception:
            pass
        with _lock:
            _names[ip] = (time.time(), name)
    threading.Thread(target=look, daemon=True, name="rdns").start()
    return (hit or (0, ""))[1] or None


def _android_model(ua):
    m = re.search(r"Android [\d.]+; ([^;)]+?)(?: Build|\))", ua)
    return m.group(1).strip() if m else None


def _browser(ua):
    b = "Edge" if "Edg/" in ua else "Firefox" if "Firefox/" in ua else "Chrome" if "Chrome/" in ua \
        else "Safari" if "Safari/" in ua else "a browser"
    os_ = "Windows" if "Windows" in ua else "an iPhone" if "iPhone" in ua else "an iPad" if "iPad" in ua \
        else "a Mac" if "Macintosh" in ua else "ChromeOS" if "CrOS" in ua else "Android" if "Android" in ua \
        else "Linux" if "Linux" in ua else None
    return f"{b} on {os_}" if os_ else b


def describe(ip, ua, qs=None, jellyfin_url="", cast_hosts=None):
    """{"label", "kind", "ip", "host", "ua"} for a stream connection."""
    ua = ua or ""
    qs = qs or {}
    via = qs.get("via")
    jf_host = urllib.parse.urlparse(jellyfin_url or "").hostname or ""
    cast_name = (cast_hosts or {}).get(ip)
    if via == "app":
        model = _android_model(ua)
        label, kind = "TV app" + (f" ({model})" if model else ""), "app"
    elif via == "tv":
        label, kind = "TV page in " + _browser(ua), "browser"
    elif "jellyfin" in ua.lower() or (jf_host and ip in (jf_host, socket_ip(jf_host))):
        label, kind = "Jellyfin (someone is watching in a Jellyfin app)", "jellyfin"
    elif "plex" in ua.lower():
        label, kind = "Plex", "plex"
    elif "channels" in ua.lower():
        label, kind = "Channels DVR", "channels"
    elif "emby" in ua.lower():
        label, kind = "Emby", "emby"
    elif "vlc" in ua.lower():
        label, kind = "VLC", "player"
    elif "kodi" in ua.lower():
        label, kind = "Kodi", "player"
    elif "tivimate" in ua.lower():
        label, kind = "TiviMate", "player"
    elif ua.startswith("Lavf/"):
        label, kind = "An ffmpeg-based player (Jellyfin, Plex, Emby or similar)", "player"
    elif "Mozilla/" in ua:
        label, kind = _browser(ua) + " (stream address opened directly)", "browser"
    else:
        label, kind = (ua.split("/")[0] or "Unknown player")[:40], "player"
    if cast_name and kind in ("app", "player", "browser"):
        label += f" on {cast_name}"
    return {"label": label, "kind": kind, "ip": ip, "host": host_name(ip), "ua": ua[:200]}


_ip_cache = {}


def socket_ip(host):
    """The IP of a host name (cached), so the Jellyfin server is recognised by its address too."""
    if not host:
        return ""
    hit = _ip_cache.get(host)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        ip = socket.gethostbyname(host)
    except Exception:
        ip = ""
    _ip_cache[host] = (time.time(), ip)
    return ip
