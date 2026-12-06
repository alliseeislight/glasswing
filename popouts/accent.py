import colorsys
import hashlib
import json
import os
import re
import socket
import subprocess

KITTY = os.path.expanduser("~/.config/kitty/colors.conf")
DEFAULT = (168, 184, 230)  # neutral blue fallback

WALL_STATE = os.path.expanduser("~/.cache/current_wall_state")
WAYPAPER = os.path.expanduser("~/.config/waypaper/config.ini")
MPV_SOCKET = "/tmp/mpv-socket-All"
VIDEO_EXT = (".mp4", ".webm", ".mkv", ".gif")
FALLBACK = "#4263a8"

CACHE_DIR = os.path.expanduser("~/.cache/glass")
ACCENT_CACHE = os.path.join(CACHE_DIR, "accent-cache.json")
LAST_GOOD = os.path.join(CACHE_DIR, "accent-last.json")
ACCENT_LOG = os.path.join(CACHE_DIR, "accent.log")

# Reading lightness for one accent across the three shell modes.
# Light panels get a deeper tone; Glass/Dark get a lighter one.
MODES = {
    "light": (0.44, 0.40, 0.70),
    "glass": (0.68, 0.35, 0.65),
    "dark": (0.70, 0.35, 0.65),
}

_CACHED = {}
_LAST = None
_MANUAL = False


def _log(msg):
    line = "[accent] " + msg
    print(line, flush=True)
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(ACCENT_LOG, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


def _parse(path):
    cols = {}
    try:
        with open(path) as f:
            for line in f:
                m = re.match(r"^\s*(color\d+)\s+#([0-9a-fA-F]{6})", line)
                if m:
                    cols[m.group(1)] = m.group(2)
    except OSError:
        pass
    return cols


def _manual():
    try:
        with open(os.path.expanduser("~/.config/glass/settings.json")) as f:
            st = json.load(f)
        if st.get("accent_mode") == "manual":
            h = str(st.get("accent", "")).lstrip("#")
            if re.fullmatch(r"[0-9a-fA-F]{6}", h):
                return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        pass
    return None


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def _valid_rgb(value):
    return (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(v, int) and 0 <= v <= 255 for v in value))


def _last_good():
    global _LAST
    if _LAST is None:
        data = _read_json(LAST_GOOD)
        _LAST = tuple(data) if _valid_rgb(data) else DEFAULT
    return _LAST


def _save_last(rgb):
    global _LAST
    _LAST = tuple(rgb)
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(LAST_GOOD, "w") as f:
            json.dump(_LAST, f)
    except OSError:
        pass


def _usable(rgb):
    """Reject only pure black/white and gray; dark-but-colored sources are toned later."""
    h, light, sat = colorsys.rgb_to_hls(*(v / 255 for v in rgb))
    return 0.01 <= light <= 0.99 and sat >= 0.12


def _tone(rgb, lightness, sat_min, sat_max):
    """Keep the hue, clamp chroma, and put the colour at a readable tone."""
    hue, _light, sat = colorsys.rgb_to_hls(*(v / 255 for v in rgb))
    if sat < 0.12:
        hue, _light, sat = colorsys.rgb_to_hls(*(v / 255 for v in DEFAULT))
    sat = max(sat_min, min(sat, sat_max))
    return tuple(round(v * 255) for v in colorsys.hls_to_rgb(hue, lightness, sat))


def _mpv_sockets():
    found = []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        pids = []
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw = f.read()
        except OSError:
            continue
        if b"mpvpaper" not in raw:
            continue
        for arg in raw.split(b"\0"):
            m = re.search(rb"input-ipc-server=([^\s\0]+)", arg)
            if m:
                sock = m.group(1).decode(errors="ignore")
                if sock and sock not in found:
                    found.append(sock)
    return found or [MPV_SOCKET]


def _mpv_path(sock):
    """Ask mpvpaper which file it is displaying right now (IPC, not cmdline)."""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.3)
        s.connect(sock)
        s.sendall(b'{"command":["get_property","path"]}\n')
        buf = b""
        while b"\n" not in buf and len(buf) < 8192:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        s.close()
        data = json.loads(buf.decode(errors="ignore").splitlines()[0])
        if data.get("error") == "success":
            return data.get("data")
    except Exception:
        pass
    return None


def current_wallpaper():
    """Return (path, source) for the image actually on screen."""
    for sock in _mpv_sockets():
        path = _mpv_path(sock)
        if path and os.path.isfile(path):
            return path, "mpv:" + sock
    try:
        with open(WALL_STATE) as f:
            path = os.path.expanduser(f.read().strip())
        if path and os.path.isfile(path):
            return path, "state"
    except OSError:
        pass
    try:
        with open(WAYPAPER) as f:
            text = f.read()
        m = re.search(r"^\s*wallpaper\s*=\s*(.+?)\s*$", text, re.M)
        if m:
            path = os.path.expanduser(m.group(1))
            if os.path.isfile(path):
                return path, "waypaper"
    except OSError:
        pass
    return None, None


def wall_key(path):
    """Cache key: wallpaper path + modification time + size."""
    if not path:
        return None
    try:
        st = os.stat(path)
        return (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _frame(path):
    """Fresh still frame for a video wallpaper, cached by path + mtime."""
    try:
        st = os.stat(path)
        key = hashlib.md5(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:12]
        frame = os.path.join(CACHE_DIR, f"accent-frame-{key}.png")
        if not os.path.isfile(frame):
            os.makedirs(CACHE_DIR, exist_ok=True)
            subprocess.run(
                ["ffmpeg", "-y", "-ss", "1", "-i", path, "-frames:v", "1", frame],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
            )
        return frame if os.path.isfile(frame) else None
    except Exception:
        return None


def _source(path):
    if path.lower().endswith(VIDEO_EXT):
        frame = _frame(path)
        return frame, "video frame" if frame else "unavailable frame"
    return path, "image"


def _matugen(source):
    """Material You source colour via the already-installed matugen CLI."""
    cmd = [
        "matugen", "image", source,
        "--dry-run", "--json", "hex",
        "--source-color-index", "0",
        "--mode", "dark",
        "--type", "scheme-tonal-spot",
        "--fallback-color", FALLBACK,
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            return None
        data = json.loads(p.stdout)
        value = data["colors"]["source_color"]["default"]["color"]
        if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    except Exception:
        pass
    return None


def compute(path=KITTY):
    """Extract the dominant Material You colour of the current wallpaper."""
    global _MANUAL
    manual = _manual()
    if manual:
        _MANUAL = True
        _log("manual accent " + _hex(manual))
        return manual
    _MANUAL = False

    wall, source = current_wallpaper()
    if not wall:
        _log("no current wallpaper found; using last good accent " + _hex(_last_good()))
        return _last_good()

    key = wall_key(wall)
    if key and key in _CACHED:
        rgb = _CACHED[key]
        _log(f"wallpaper={wall} source={source} cached accent={_hex(rgb)}")
        return rgb

    image, kind = _source(wall)
    raw = _matugen(image) if image else None
    if raw and _usable(raw):
        rgb = _tone(raw, 0.58, 0.35, 0.65)
        _save_last(rgb)
        detail = _hex(raw)
    else:
        rgb = _last_good()
        detail = "unusable" if raw else "extraction failed"
        _log(f"wallpaper={wall} source={source} {kind} {detail}; using last good accent {_hex(rgb)}")

    if key:
        _CACHED.clear()
        _CACHED[key] = rgb
    _log(f"wallpaper={wall} source={source} {kind} extracted={detail} accent={_hex(rgb)}")
    return rgb


def defines(rgb):
    r, g, b = rgb
    return (
        f"@define-color glass_accent rgb({r},{g},{b});\n"
        f"@define-color glass_accent_soft rgba({r},{g},{b},0.28);\n"
        f"@define-color glass_accent_mid rgba({r},{g},{b},0.55);\n"
    )


def mode_defines(rgb, mode=None):
    """Per-mode override so one hue stays readable on Light, Glass and Dark."""
    if _MANUAL:
        return ""
    lightness, sat_min, sat_max = MODES.get(mode, MODES["glass"])
    return defines(_tone(rgb, lightness, sat_min, sat_max))


def rasi(rgb):
    r, g, b = rgb
    hx = f"{r:02x}{g:02x}{b:02x}"
    return f"* {{\n    accent: #{hx};\n    accent-soft: #{hx}47;\n    accent-mid: #{hx}8c;\n}}\n"


def hypr_vars(rgb):
    r, g, b = rgb
    return f"$accent = rgb({r},{g},{b})\n$accent_soft = rgba({r},{g},{b},0.45)\n"


def write(rgb):
    home = os.path.expanduser("~/.config")
    os.makedirs(os.path.join(home, "glass"), exist_ok=True)
    jobs = [
        (os.path.join(home, "waybar", "accent.css"), defines(rgb)),
        (os.path.join(home, "swaync", "accent.css"), defines(rgb)),
        (os.path.join(home, "wlogout", "accent.css"), defines(rgb)),
        (os.path.join(home, "rofi", "accent.rasi"), rasi(rgb)),
        (os.path.join(home, "glass", "accent.conf"), hypr_vars(rgb)),
    ]
    for path, text in jobs:
        try:
            if os.path.isdir(os.path.dirname(path)):
                with open(path, "w") as f:
                    f.write(text)
        except OSError:
            pass
