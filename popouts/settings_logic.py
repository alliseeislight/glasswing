"""Pure-Python helpers for the glass settings app (no GTK here, so it can be tested alone)."""
import configparser
import glob
import html
import json
import os
import re
import shutil
import subprocess
import time

HOME = os.path.expanduser("~")
CFG_DIR = os.path.expanduser("~/.config/glass")
SETTINGS = os.path.join(CFG_DIR, "settings.json")
LOCK_SETTINGS = os.path.join(CFG_DIR, "lock.json")
HIDDEN_APPS = os.path.join(CFG_DIR, "hidden_apps.json")
HIDDEN_APP_BACKUPS = os.path.join(CFG_DIR, "hidden-app-backups")
USER_APPLICATIONS = os.path.join(HOME, ".local", "share", "applications")
USER_LUA = os.path.join(CFG_DIR, "hypr-user.lua")
HYPR = os.path.expanduser("~/.config/hypr")
LOCK_CONF = os.path.join(HYPR, "hyprlock.conf")
SDDM_CONF = "/etc/sddm.conf"
SDDM_CONF_DIR = "/etc/sddm.conf.d"
SDDM_THEMES = "/usr/share/sddm/themes"
SDDM_THEMES_LOCAL = "/usr/local/share/sddm/themes"
WALLS = os.path.expanduser("~/Pictures/wallpapers")
WAYPAPER_INI = os.path.expanduser("~/.config/waypaper/config.ini")
WALLUST_TOML = os.path.expanduser("~/.config/wallust/wallust.toml")
IMG = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
VID = (".mp4", ".webm", ".mkv", ".mov")
LOCK_IMG = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
PALETTES = ["dark16", "darkcomp16", "harddark16", "softdark16"]
SWATCHES = ["#a8b8e6", "#9fd8c0", "#e8aebf", "#efbf9a", "#c3aee8", "#9fcfe8", "#d9cc9a", "#aeb8c4"]

LOCK_DEFAULTS = {
    "wallpaper": "screenshot",
    "blur_size": 8,
    "blur_passes": 4,
    "brightness": 0.72,
    "vibrancy": 0.25,
    "noise": 0.012,
    "card_width": 440,
    "card_height": 380,
    "card_opacity": 0.40,
    "card_rounding": 36,
    "card_border": 1,
    "clock_24h": True,
    "clock_seconds": False,
    "clock_size": 88,
    "show_date": True,
    "date_format": "%A, %d %B",
    "date_size": 18,
    "show_user": True,
    "input_width": 320,
    "input_height": 52,
    "input_rounding": 26,
    "placeholder": "Enter password",
}

_STAMP = str(int(time.time()))


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def backup_once(path):
    """One backup per session of any file we are about to rewrite."""
    bak = f"{path}.pre-settings-{_STAMP}"
    if os.path.exists(path) and not os.path.exists(bak):
        try:
            shutil.copy(path, bak)
        except OSError:
            pass


# ---------------- settings.json ----------------
def load_settings():
    try:
        d = json.loads(read(SETTINGS, "{}"))
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def save_settings(d):
    write_atomic(SETTINGS, json.dumps(d, indent=2) + "\n")


# ---------------- mac settings (persisted) ----------------
MAC_SETTINGS = os.path.join(CFG_DIR, "mac-settings.json")
MAC_SETTINGS_DEFAULTS = {
    "sound": {"output": "", "input": "", "mute": False, "mic_mute": False},
    "display": {"night_light": False, "night_temp": 4500},
    "power": {"profile": ""},
    "appearance": {"dark_mode": None, "accent": "", "transparency": 1.0, "blur": 1.0},
    "dock": {"icon_size": 48, "autohide_delay": 5},
    "bar_modules": {},
    "animations": {"enabled": True, "blur": True, "performance": False},
    "notifications": {"dnd": False, "position": "right"},
    "recording": {"quality": "Good", "fps": "30", "output_dir": "~/Videos/Recordings"},
    "defaults": {"browser": "", "terminal": "", "file_manager": "", "editor": ""},
    "startup_disabled": [],
}


def load_mac_settings():
    base = json.loads(json.dumps(MAC_SETTINGS_DEFAULTS))
    try:
        d = json.loads(read(MAC_SETTINGS, "{}"))
        if isinstance(d, dict):
            for k, v in d.items():
                if isinstance(v, dict) and isinstance(base.get(k), dict):
                    base[k].update(v)
                else:
                    base[k] = v
    except Exception:
        pass
    return base


def save_mac_settings(d):
    write_atomic(MAC_SETTINGS, json.dumps(d, indent=2) + "\n")
    return d


# ---------------- Hyprland overrides (Lua) ----------------
def lua_tree(overrides):
    tree = {}
    for key, val in overrides.items():
        parts = key.split(":")
        cur = tree
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = val
    return tree


def _lua_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    return '"' + str(v).replace('"', '\\"') + '"'


def lua_dump(tree, ind=2):
    pad = "\t" * ind
    lines = []
    for k, v in tree.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{k} = {{")
            lines.append(lua_dump(v, ind + 1))
            lines.append(f"{pad}}},")
        else:
            lines.append(f"{pad}{k} = {_lua_val(v)},")
    return "\n".join(lines)


def lua_text(overrides):
    if not overrides:
        return "-- generated by glass settings (no overrides)\n"
    tree = lua_tree(overrides)
    top = []
    for k, v in tree.items():
        top.append(f"\t{k} = {{")
        top.append(lua_dump(v, 2))
        top.append("\t},")
    return "-- generated by glass settings; change these in the Settings app\nhl.config({\n" + "\n".join(top) + "\n})\n"


# ---------------- wallpapers & palette ----------------
def wallpapers():
    out = []
    for p in sorted(glob.glob(os.path.join(WALLS, "*"))):
        low = p.lower()
        if low.endswith(IMG):
            out.append((p, False))
        elif low.endswith(VID):
            out.append((p, True))
    return out


def current_wallpaper():
    m = re.search(r"^\s*wallpaper\s*=\s*(.+?)\s*$", read(WAYPAPER_INI), re.M)
    return os.path.expanduser(m.group(1)) if m else ""


def palette_get():
    m = re.search(r'^\s*palette\s*=\s*"([^"]+)"', read(WALLUST_TOML), re.M)
    return m.group(1) if m else ""


def palette_set(name):
    text = read(WALLUST_TOML)
    if not re.search(r'^\s*palette\s*=', text, re.M):
        return False
    backup_once(WALLUST_TOML)
    write_atomic(WALLUST_TOML, re.sub(r'^(\s*palette\s*=\s*)"[^"]*"', rf'\1"{name}"', text, count=1, flags=re.M))
    return True


# ---------------- Lua scanning (binds / autostart) ----------------
def call_end(text, start):
    i = text.index("(", start)
    depth, n = 0, len(text)
    while i < n:
        if text.startswith("--", i):
            j = text.find("\n", i)
            if j < 0:
                return -1
            i = j
            continue
        c = text[i]
        if c in "\"'":
            q = c
            i += 1
            while i < n and text[i] != q:
                if text[i] == "\\":
                    i += 1
                i += 1
        elif text.startswith("[[", i):
            j = text.find("]]", i)
            if j < 0:
                return -1
            i = j + 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def split_args(inner):
    args, cur, depth, i, n = [], [], 0, 0, len(inner)
    while i < n:
        c = inner[i]
        if c in "\"'":
            q = c
            cur.append(c)
            i += 1
            while i < n and inner[i] != q:
                if inner[i] == "\\":
                    cur.append(inner[i])
                    i += 1
                cur.append(inner[i])
                i += 1
            cur.append(q)
        elif inner.startswith("[[", i):
            j = inner.find("]]", i)
            j = n - 2 if j < 0 else j
            cur.append(inner[i:j + 2])
            i = j + 1
        elif c in "([{":
            depth += 1
            cur.append(c)
        elif c in ")]}":
            depth -= 1
            cur.append(c)
        elif c == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        args.append(tail)
    return args


def pretty_keys(expr):
    out = []
    for p in (x.strip() for x in expr.split("..")):
        if p == "M":
            out.append("SUPER")
        elif p[:1] in "\"'" and len(p) >= 2:
            out.append(p[1:-1])
        elif p:
            out.append("<" + p + ">")
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _tidy(s):
    s = " ".join(s.split())
    s = s.replace('os.getenv("HOME") .. "', '"~').replace("hl.dsp.", "")
    return s


def pretty_action(arg):
    a = _tidy(arg)
    if a.startswith("exec_cmd(") and a.endswith(")"):
        inner = a[len("exec_cmd("):-1].strip()
        if inner.startswith("[["):
            inner = inner[2:]
            inner = inner[:-2] if inner.endswith("]]") else inner
        elif inner.startswith('"') and inner.endswith('"') and len(inner) >= 2:
            inner = inner[1:-1]
        a = "run: " + inner.strip()
        pm = re.search(r"popup\.sh (\w+)", a)
        if pm:
            a = "open the " + pm.group(1) + " popup" if pm.group(1) != "daemon" else "start the popup daemon"
    elif a.startswith("function"):
        a = "script: " + a.removeprefix("function()").removesuffix("end").strip()
    return a if len(a) <= 84 else a[:83] + "…"


def parse_binds(text):
    res = []
    for m in re.finditer(r"hl\.bind\(", text):
        ls = text.rfind("\n", 0, m.start()) + 1
        if text[ls:m.start()].lstrip().startswith("--"):
            continue
        e = call_end(text, m.start())
        if e < 0:
            continue
        args = split_args(text[m.end():e - 1])
        if len(args) >= 2:
            res.append((pretty_keys(args[0]), pretty_action(args[1])))
    return res


_AUTO = re.compile(r"^(\s*)(--\s*)?(hl\.exec_cmd\((.*)\))\s*$")


def parse_autostart(text):
    res = []
    for idx, line in enumerate(text.split("\n")):
        m = _AUTO.match(line)
        if not m:
            continue
        inner = m.group(4).strip()
        pretty = _tidy(inner).strip('"').strip()
        protected = "popup.sh daemon" in inner or "glassd" in inner
        res.append({"idx": idx, "enabled": m.group(2) is None, "text": pretty, "protected": protected})
    return res


def set_autostart(text, idx, enabled):
    lines = text.split("\n")
    m = _AUTO.match(lines[idx])
    if not m:
        return text
    lines[idx] = m.group(1) + ("" if enabled else "-- ") + m.group(3)
    return "\n".join(lines)


# ---------------- lock screen ----------------
_LOCK_BLOCK = re.compile(r"(?ms)^([ \t]*)([A-Za-z][\w-]*)\s*\{\s*\n(.*?)^\1\}")


def _lock_blocks(text, header):
    return [m for m in _LOCK_BLOCK.finditer(text) if m.group(2) == header]


def _lock_fields(text, header, index=0):
    blocks = _lock_blocks(text, header)
    if index >= len(blocks):
        return {}
    fields = {}
    for line in blocks[index].group(3).splitlines():
        m = re.match(r"^\s*([A-Za-z][\w-]*)\s*=\s*(.*?)\s*$", line)
        if m:
            fields[m.group(1)] = m.group(2)
    return fields


def _lock_patch(text, header, index, values):
    """Change fields in one existing Hyprlock widget without rewriting the file."""
    blocks = _lock_blocks(text, header)
    if index >= len(blocks):
        return text
    block = blocks[index]
    lines = block.group(3).rstrip("\n").splitlines()
    for key, value in values.items():
        pat = re.compile(r"^(\s*)" + re.escape(key) + r"\s*=")
        for i, line in enumerate(lines):
            m = pat.match(line)
            if m:
                lines[i] = f"{m.group(1)}{key} = {value}"
                break
        else:
            lines.append(f"    {key} = {value}")
    inner = "\n".join(lines) + "\n"
    return text[:block.start(3)] + inner + text[block.end(3):]


def sh_quote(s):
    return "'" + str(s).replace("'", "'\"'\"'") + "'"


def _lock_int(value, default):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _lock_float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _lock_size(value, default):
    m = re.match(r"\s*(\d+)\s*,\s*(\d+)", value or "")
    return (int(m.group(1)), int(m.group(2))) if m else default


def _lock_opacity(value, default):
    m = re.search(r"rgba\(\s*[^,]+,\s*[^,]+,\s*[^,]+,\s*([0-9.]+)\s*\)", value or "")
    return float(m.group(1)) if m else default


def read_lock_config():
    """Seed the settings page from the current (possibly hand-edited) config."""
    text = read(LOCK_CONF)
    st = dict(LOCK_DEFAULTS)
    bg = _lock_fields(text, "background")
    shape = _lock_fields(text, "shape")
    inp = _lock_fields(text, "input-field")

    path = os.path.expanduser(bg.get("path", "screenshot").strip())
    st["wallpaper"] = path or "screenshot"
    st["blur_size"] = _lock_int(bg.get("blur_size"), st["blur_size"])
    st["blur_passes"] = _lock_int(bg.get("blur_passes"), st["blur_passes"])
    st["brightness"] = _lock_float(bg.get("brightness"), st["brightness"])
    st["vibrancy"] = _lock_float(bg.get("vibrancy"), st["vibrancy"])
    st["noise"] = _lock_float(bg.get("noise"), st["noise"])

    w, h = _lock_size(shape.get("size"), (st["card_width"], st["card_height"]))
    st["card_width"], st["card_height"] = w, h
    st["card_opacity"] = _lock_opacity(shape.get("color"), st["card_opacity"])
    st["card_rounding"] = _lock_int(shape.get("rounding"), st["card_rounding"])
    st["card_border"] = _lock_int(shape.get("border_size"), st["card_border"])

    labels = [_lock_fields(text, "label", i) for i in range(3)]
    clock = labels[0].get("text", "$TIME")
    st["clock_24h"] = "%I" not in clock and "%-I" not in clock
    st["clock_seconds"] = "%S" in clock
    st["clock_size"] = _lock_int(labels[0].get("font_size"), st["clock_size"])
    date = labels[1].get("text", "")
    st["show_date"] = bool(date.strip())
    m = re.search(r'date\s+\+"([^"]*)"', date)
    if m:
        st["date_format"] = m.group(1)
    st["date_size"] = _lock_int(labels[1].get("font_size"), st["date_size"])
    st["show_user"] = bool(labels[2].get("text", "").strip())

    iw, ih = _lock_size(inp.get("size"), (st["input_width"], st["input_height"]))
    st["input_width"], st["input_height"] = iw, ih
    st["input_rounding"] = _lock_int(inp.get("rounding"), st["input_rounding"])
    ph = re.sub(r"<[^>]+>", "", inp.get("placeholder_text", "")).strip()
    if ph:
        st["placeholder"] = html.unescape(ph)
    return st


def load_lock_settings():
    if not os.path.isfile(LOCK_SETTINGS):
        st = read_lock_config()
        save_lock_settings(st)
        return st
    try:
        data = json.loads(read(LOCK_SETTINGS, "{}"))
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    st = dict(LOCK_DEFAULTS)
    for key, default in LOCK_DEFAULTS.items():
        if key not in data:
            continue
        value = data[key]
        if isinstance(default, bool):
            st[key] = value if isinstance(value, bool) else default
        elif isinstance(default, int):
            st[key] = _lock_int(value, default)
        elif isinstance(default, float):
            st[key] = _lock_float(value, default)
        elif isinstance(value, str):
            st[key] = value
    return st


def save_lock_settings(st):
    out = dict(LOCK_DEFAULTS)
    for key in LOCK_DEFAULTS:
        if key in st:
            out[key] = st[key]
    write_atomic(LOCK_SETTINGS, json.dumps(out, indent=2) + "\n")
    return out


def _lock_clock_text(st):
    fmt = "%H:%M" if st["clock_24h"] else "%-I:%M"
    if st["clock_seconds"]:
        fmt += ":%S"
    if not st["clock_24h"]:
        fmt += " %p"
    return f'cmd[update:1000] date +"{fmt}"'


def _lock_date_text(st):
    if not st["show_date"]:
        return " "
    return f'cmd[update:60000] date +"{st["date_format"]}"'


def _lock_placeholder(st):
    text = html.escape(str(st.get("placeholder", "")), quote=False)
    return f'<span foreground="##ffffff99">{text}</span>' if text else '<span foreground="##ffffff99"></span>'


def apply_lock_settings(st=None):
    """Write the managed values into ~/.config/hypr/hyprlock.conf."""
    st = save_lock_settings(st or load_lock_settings())
    text = read(LOCK_CONF)
    if not text:
        raise ValueError("hyprlock.conf was not found")
    if "macos-lock lookalike" in text:
        raise ValueError(
            "hyprlock.conf is the macos-lock lookalike. Edit it via the macos-lock theme/scripts or open the file directly; "
            "the legacy Hyprlock card editor is disabled to avoid overwriting the lookalike layout."
        )

    wallpaper = os.path.expanduser(str(st["wallpaper"]))
    if wallpaper != "screenshot" and not os.path.isfile(wallpaper):
        raise ValueError("The selected lock screen wallpaper no longer exists")

    text = _lock_patch(text, "background", 0, {
        "path": wallpaper,
        "blur_size": int(st["blur_size"]),
        "blur_passes": int(st["blur_passes"]),
        "brightness": f'{float(st["brightness"]):.2f}',
        "vibrancy": f'{float(st["vibrancy"]):.2f}',
        "noise": f'{float(st["noise"]):.3f}',
    })
    text = _lock_patch(text, "shape", 0, {
        "size": f'{int(st["card_width"])}, {int(st["card_height"])}',
        "color": f'rgba(20, 22, 32, {float(st["card_opacity"]):.2f})',
        "rounding": int(st["card_rounding"]),
        "border_size": int(st["card_border"]),
    })
    text = _lock_patch(text, "label", 0, {
        "text": _lock_clock_text(st),
        "font_size": int(st["clock_size"]),
    })
    text = _lock_patch(text, "label", 1, {
        "text": _lock_date_text(st),
        "font_size": int(st["date_size"]),
    })
    text = _lock_patch(text, "label", 2, {
        "text": "$USER" if st["show_user"] else " ",
    })
    text = _lock_patch(text, "input-field", 0, {
        "size": f'{int(st["input_width"])}, {int(st["input_height"])}',
        "rounding": int(st["input_rounding"]),
        "placeholder_text": _lock_placeholder(st),
    })

    backup_once(LOCK_CONF)
    write_atomic(LOCK_CONF, text)
    return True


# ---------------- macOS lock theme (shared by SDDM + hyprlock scripts) ----------------
MACOS_LOCK_DIR = os.path.expanduser("~/macos-lock")
MACOS_LOCK_CONF = os.path.join(MACOS_LOCK_DIR, "theme.conf")
MACOS_LOCK_CACHE = "/var/cache/macos-lock/login-background"
MACOS_LOCK_CACHE_KIND = MACOS_LOCK_CACHE + ".kind"
MACOS_LOCK_CACHE_STAMP = MACOS_LOCK_CACHE + ".stamp"
QS_LOCK_DIR = os.path.expanduser("~/.config/quickshell/lockscreen")
QS_LOCK_BIN = os.path.expanduser("~/.local/bin/glass-lock-qs")
HYPRIDLE_CONF = os.path.join(HYPR, "hypridle.conf")
BINDS_LUA = os.path.join(HYPR, "components", "binds.lua")
MACOS_LOCK_SCRIPTS = os.path.join(HYPR, "scripts", "macos-lock")


def macos_lock_conf_path():
    installed = "/usr/share/sddm/themes/macos-lock/theme.conf"
    if os.path.isfile(MACOS_LOCK_CONF):
        return MACOS_LOCK_CONF
    if os.path.isfile(installed):
        return installed
    return MACOS_LOCK_CONF


def read_kv_conf(path):
    out = {}
    try:
        with open(path) as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or line.startswith("[") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def patch_kv_conf(path, updates):
    text = read(path)
    if not text:
        # create minimal file
        text = "[General]\n"
    for key, value in updates.items():
        value = str(value).replace("\n", " ").replace("\r", " ")
        pat = re.compile(r"(?m)^([ \t]*)" + re.escape(key) + r"\s*=.*$")
        m = pat.search(text)
        if m:
            text = text[:m.start()] + f"{m.group(1)}{key}={value}" + text[m.end():]
        else:
            if not text.endswith("\n"):
                text += "\n"
            text += f"{key}={value}\n"
    backup_once(path)
    write_atomic(path, text)
    return True


def read_macos_lock_settings():
    path = macos_lock_conf_path()
    kv = read_kv_conf(path)
    def b(k, d=False):
        v = kv.get(k)
        if v is None: return d
        return str(v).strip().lower() in ("1", "true", "yes", "on")
    def i(k, d=0):
        try: return int(float(kv.get(k, d)))
        except Exception: return d
    def f(k, d=0.0):
        try: return float(kv.get(k, d))
        except Exception: return d
    def s(k, d=""):
        v = kv.get(k)
        return d if v is None else str(v)
    cache_kind = read(MACOS_LOCK_CACHE_KIND, "").strip().lower()
    cache_exists = os.path.isfile(MACOS_LOCK_CACHE)
    return {
        "path": path,
        "cache": MACOS_LOCK_CACHE,
        "cache_kind": cache_kind if cache_kind in ("image", "video") else ("image" if cache_exists else ""),
        "cache_exists": cache_exists,
        "clockFont": s("clockFont", "Nunito"),
        "clockWeight": i("clockWeight", 700),
        "clockSize": i("clockSize", 280),
        "clockStretch": f("clockStretch", 1.0),
        "clockFormat": s("clockFormat", "h:mm"),
        "dateFormat": s("dateFormat", "ddd d MMM"),
        "backgroundBlur": i("backgroundBlur", 24),
        "backgroundDim": f("backgroundDim", 0.12),
        "widgetScale": f("widgetScale", 1.35),
        "widgetsEnabled": b("widgetsEnabled", True),
        "calendarEnabled": b("calendarEnabled", True),
        "ringsEnabled": b("ringsEnabled", True),
        "weatherEnabled": b("weatherEnabled", True),
        "weatherCity": s("weatherCity", "Karuri"),
        "weatherLat": s("weatherLat", "-1.11"),
        "weatherLon": s("weatherLon", "36.84"),
        "liveWallpaperPollMs": i("liveWallpaperPollMs", 2000),
        "videoEnabled": b("videoEnabled", True),
    }


def save_macos_lock_settings(updates):
    path = macos_lock_conf_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return patch_kv_conf(path, updates)


def macos_lock_theme_status():
    home_conf = MACOS_LOCK_CONF
    installed_conf = "/usr/share/sddm/themes/macos-lock/theme.conf"
    return {
        "home_exists": os.path.isfile(home_conf),
        "installed_exists": os.path.isfile(installed_conf),
        "cache_exists": os.path.isfile(MACOS_LOCK_CACHE),
        "cache_kind": read(MACOS_LOCK_CACHE_KIND, "").strip().lower(),
        "qs_lock_exists": os.path.isfile(os.path.join(QS_LOCK_DIR, "shell.qml")),
        "qs_lock_bin": os.path.isfile(QS_LOCK_BIN),
        "scripts_dir": os.path.isdir(MACOS_LOCK_SCRIPTS),
    }


def macos_lock_install_cmd():
    src = MACOS_LOCK_DIR.rstrip("/") + "/"
    dst = "/usr/share/sddm/themes/macos-lock/"
    return (
        f"sudo rsync -a --delete {sh_quote(src)} {sh_quote(dst)} && "
        f"sudo chown -R root:root {sh_quote(dst.rstrip('/'))} && "
        f"sudo chmod -R a+rX {sh_quote(dst.rstrip('/'))}"
    )


def sync_macos_lock_wallpaper(src, video_enabled=True):
    src = os.path.expanduser(str(src or ""))
    if not src or not os.path.isfile(src):
        raise ValueError("Wallpaper file not found")
    kind = "video" if src.lower().endswith(VID) else "image"
    if kind == "video" and not video_enabled:
        # Keep cache as image fallback by extracting frame
        out = os.path.join(HOME, ".cache", "macos-lock", "login-wallpaper-frame.png")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        rc = subprocess.run(["ffmpeg", "-y", "-ss", "1", "-i", src, "-frames:v", "1", out],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        if rc != 0 or not os.path.isfile(out):
            raise ValueError("Could not extract a frame from that video")
        src = out
        kind = "image"
    os.makedirs(os.path.dirname(MACOS_LOCK_CACHE), exist_ok=True)
    # Try direct copy first; if permission denied, return command for user
    try:
        shutil.copyfile(src, MACOS_LOCK_CACHE)
        with open(MACOS_LOCK_CACHE_KIND, "w") as f:
            f.write(kind + "\n")
        with open(MACOS_LOCK_CACHE_STAMP, "w") as f:
            f.write(str(time.time()) + "\n")
        for p in (MACOS_LOCK_CACHE, MACOS_LOCK_CACHE_KIND, MACOS_LOCK_CACHE_STAMP):
            try:
                os.chmod(p, 0o644)
            except OSError:
                pass
        return {"ok": True, "kind": kind, "path": MACOS_LOCK_CACHE}
    except PermissionError:
        cmd = (
            f"sudo mkdir -p {sh_quote(os.path.dirname(MACOS_LOCK_CACHE))} && "
            f"sudo cp -f {sh_quote(src)} {sh_quote(MACOS_LOCK_CACHE)} && "
            f"printf '%s\\n' {sh_quote(kind)} | sudo tee {sh_quote(MACOS_LOCK_CACHE_KIND)} >/dev/null && "
            f"date +%s%N | sudo tee {sh_quote(MACOS_LOCK_CACHE_STAMP)} >/dev/null && "
            f"sudo chmod 644 {sh_quote(MACOS_LOCK_CACHE)} {sh_quote(MACOS_LOCK_CACHE_KIND)} {sh_quote(MACOS_LOCK_CACHE_STAMP)}"
        )
        return {"ok": False, "kind": kind, "command": cmd}
    except OSError as e:
        raise ValueError(str(e))


def read_lock_mode():
    idle = read(HYPRIDLE_CONF)
    binds = read(BINDS_LUA)
    lock_cmd = ""
    m = re.search(r"(?m)^\s*lock_cmd\s*=\s*(.+?)\s*$", idle)
    if m:
        lock_cmd = m.group(1).strip()
    bind_lock = ""
    m = re.search(r'XF86ScreenSaver"[^)]*exec_cmd\("([^"]+)"\)', binds)
    if m:
        bind_lock = m.group(1).strip()
    uses_qs = "qs -c lockscreen" in lock_cmd or "glass-lock-qs" in lock_cmd or "qs -c lockscreen" in bind_lock or "glass-lock-qs" in bind_lock
    uses_hyprlock = "hyprlock" in lock_cmd or "hyprlock" in bind_lock
    return {"lock_cmd": lock_cmd, "bind_lock": bind_lock, "uses_qs": uses_qs, "uses_hyprlock": uses_hyprlock}


def read_hyprlock_summary():
    text = read(LOCK_CONF)
    out = {
        "path": LOCK_CONF,
        "exists": os.path.isfile(LOCK_CONF),
        "font": "",
        "clock_size": "",
        "bg_cmd": "",
        "weather": os.path.isfile(os.path.join(MACOS_LOCK_SCRIPTS, "weather.sh")),
        "bg_script": os.path.isfile(os.path.join(MACOS_LOCK_SCRIPTS, "bg.sh")),
    }
    m = re.search(r'(?m)^\$font\s*=\s*(.+?)\s*$', text)
    if m:
        out["font"] = m.group(1).strip()
    m = re.search(r'(?ms)^label\s*\{.*?font_size\s*=\s*(\d+)', text)
    if m:
        out["clock_size"] = m.group(1)
    m = re.search(r'(?m)^\s*path\s*=\s*(cmd\[update:[^\]]+\][^\n]+)', text)
    if m:
        out["bg_cmd"] = m.group(1).strip()
    return out


# ---------------- SDDM login screen ----------------
def _sddm_conf_files():
    files = [SDDM_CONF]
    try:
        files.extend(sorted(glob.glob(os.path.join(SDDM_CONF_DIR, "*.conf"))))
    except OSError:
        pass
    return [p for p in files if os.path.isfile(p)]


def _sddm_main_config():
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read(_sddm_conf_files())
    except (configparser.Error, OSError):
        return parser
    return parser


def _sddm_values(path):
    parser = configparser.RawConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read(path)
    except (configparser.Error, OSError):
        return {}
    if parser.has_section("General"):
        return dict(parser.items("General"))
    values = {}
    for section in parser.sections():
        values.update(dict(parser.items(section)))
    return values


def _sddm_lookup(values, *names, default=""):
    lower = {k.lower(): v for k, v in values.items()}
    for name in names:
        value = lower.get(name.lower())
        if value is not None:
            return value
    return default


def _sddm_actual_key(values, *names):
    lower = {k.lower(): k for k in values}
    for name in names:
        key = lower.get(name.lower())
        if key:
            return key
    return ""


def _sddm_unquote(value):
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _sddm_kind(path):
    return "video" if str(path).lower().endswith(VID) else "image"


def _sddm_qml_string(text, prop):
    m = re.search(r'property\s+string\s+' + re.escape(prop) + r'\s*:\s*"([^"]+)"', text)
    return os.path.expanduser(m.group(1)) if m else ""


def sddm_theme_info():
    cfg = _sddm_main_config()
    try:
        name = _sddm_unquote(cfg.get("Theme", "Current", fallback=""))
    except (configparser.Error, ValueError):
        name = ""
    configured = ""
    try:
        configured = _sddm_unquote(cfg.get("Theme", "ThemeDir", fallback=""))
    except (configparser.Error, ValueError):
        pass

    dirs = [configured, SDDM_THEMES, SDDM_THEMES_LOCAL]
    theme_dir = ""
    if name:
        for base in dirs:
            if not base:
                continue
            candidate = os.path.join(base, name)
            if os.path.isdir(candidate):
                theme_dir = candidate
                break

    main = read(os.path.join(theme_dir, "Main.qml")) if theme_dir else ""
    return {
        "name": name,
        "dir": theme_dir,
        "conf": os.path.join(theme_dir, "theme.conf") if theme_dir else "",
        "main": main,
        "cache": _sddm_qml_string(main, "cachePath"),
        "kind": _sddm_qml_string(main, "cacheKindPath"),
    }


def _sddm_default_path(info, values):
    candidates = []
    if info["dir"]:
        candidates.extend([
            os.path.join(info["dir"], "assets", "background.jpg"),
            os.path.join(info["dir"], "background.jpg"),
        ])
    bg = _sddm_unquote(_sddm_lookup(values, "background", "Background"))
    if bg:
        candidates.append(bg if os.path.isabs(bg) else os.path.join(info["dir"], bg))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def read_sddm_settings():
    info = sddm_theme_info()
    values = _sddm_values(info["conf"]) if info["conf"] else {}
    out = dict(info)
    out.update({
        "theme": info["name"],
        "theme_dir": info["dir"],
        "theme_conf": info["conf"],
        "blur_key": _sddm_actual_key(values, "backgroundBlur"),
        "dim_key": _sddm_actual_key(values, "backgroundDim"),
        "clock_key": _sddm_actual_key(values, "clockFormat"),
        "date_key": _sddm_actual_key(values, "dateFormat"),
        "blur": 48,
        "dim": 0.12,
        "clock_format": "h:mm",
        "date_format": "ddd MMM d",
        "clock_24h": False,
        "clock_seconds": False,
        "default_wallpaper": _sddm_default_path(info, values),
        "wallpaper": "",
        "wallpaper_kind": "image",
    })
    if out["blur_key"]:
        out["blur"] = _lock_int(_sddm_lookup(values, out["blur_key"]), 48)
    if out["dim_key"]:
        out["dim"] = _lock_float(_sddm_lookup(values, out["dim_key"]), 0.12)
    if out["clock_key"]:
        out["clock_format"] = _sddm_unquote(_sddm_lookup(values, out["clock_key"])) or "h:mm"
        out["clock_24h"] = "H" in out["clock_format"]
        out["clock_seconds"] = "s" in out["clock_format"]
    if out["date_key"]:
        out["date_format"] = _sddm_unquote(_sddm_lookup(values, out["date_key"]))

    cache = info["cache"]
    if cache and os.path.isfile(cache):
        out["wallpaper"] = cache
        kind = read(info["kind"], "").strip().lower()
        out["wallpaper_kind"] = kind if kind in ("image", "video") else _sddm_kind(cache)
    else:
        fallback = _sddm_default_path(info, values)
        out["wallpaper"] = fallback
        out["wallpaper_kind"] = _sddm_kind(fallback)
    return out


def _sddm_patch(text, key, value):
    value = str(value).replace("\n", " ").replace("\r", " ")
    pattern = re.compile(r"(?m)^([ \t]*)" + re.escape(key) + r"\s*=(.*)$", re.I)
    match = pattern.search(text)
    if match:
        raw = match.group(2).strip()
        quote = raw[0] if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'" else ""
        return text[:match.start()] + f"{match.group(1)}{key}={quote}{value}{quote}" + text[match.end():]

    general = re.search(r"(?m)^\[General\][ \t]*\r?$", text)
    if general:
        start = general.end()
        next_section = re.search(r"(?m)^\[[^\]]+\][ \t]*\r?$", text[start:])
        end = start + next_section.start() if next_section else len(text)
        block = text[start:end]
        if block and not block.endswith("\n"):
            block += "\n"
        return text[:start] + block + f"{key}={value}\n" + text[end:]
    return text.rstrip("\n") + f"\n[General]\n{key}={value}\n"


def set_sddm_values(updates):
    info = sddm_theme_info()
    conf = info["conf"]
    if not conf or not os.path.isfile(conf):
        raise ValueError("This SDDM theme has no editable theme.conf")
    text = read(conf)
    for key, value in updates.items():
        text = _sddm_patch(text, key, value)
    backup_once(conf)
    write_atomic(conf, text)
    return True


def _sddm_copy_public(src, dst):
    if os.path.realpath(src) == os.path.realpath(dst):
        os.chmod(dst, 0o644)
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + f".tmp-{os.getpid()}"
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o644)
    os.replace(tmp, dst)


def set_sddm_wallpaper(src):
    src = os.path.expanduser(str(src))
    if not os.path.isfile(src):
        raise ValueError("That login wallpaper no longer exists")
    info = sddm_theme_info()
    if not info["name"]:
        raise ValueError("No SDDM theme was detected")

    kind = _sddm_kind(src)
    cache = info["cache"]
    if cache:
        try:
            _sddm_copy_public(src, cache)
            kind_path = info["kind"] or cache + ".kind"
            write_atomic(kind_path, kind + "\n")
            os.chmod(kind_path, 0o644)
            return cache
        except OSError:
            if os.path.exists(cache):
                raise

    if not info["dir"]:
        raise ValueError("No SDDM theme directory was found")
    values = _sddm_values(info["conf"])
    target_dir = os.path.join(info["dir"], "assets")
    if not os.path.isdir(target_dir):
        target_dir = os.path.join(info["dir"], "backgrounds")
    if not os.path.isdir(target_dir):
        target_dir = info["dir"]
    ext = os.path.splitext(src)[1].lower() or (".mp4" if kind == "video" else ".jpg")
    target = os.path.join(target_dir, "login-wallpaper" + ext)
    _sddm_copy_public(src, target)

    key = _sddm_actual_key(values, "Background", "background")
    if not key:
        key = "Background" if re.search(r"config\.Background", info["main"]) else "background"
    set_sddm_values({key: os.path.relpath(target, info["dir"])})
    return target


def set_sddm_default_wallpaper():
    info = sddm_theme_info()
    values = _sddm_values(info["conf"]) if info["conf"] else {}
    path = _sddm_default_path(info, values)
    if not path:
        raise ValueError("This SDDM theme has no default wallpaper")
    return set_sddm_wallpaper(path)


# ---------------- misc ----------------
# ---------------- launcher app visibility ----------------
def _data_dirs():
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    dirs = [home]
    for path in system.split(":"):
        if path and path not in dirs:
            dirs.append(path)
    return dirs


def find_desktop_file(desktop_id):
    for base in _data_dirs():
        path = os.path.join(base, "applications", desktop_id)
        if os.path.isfile(path):
            return path
    return ""


def load_hidden_apps():
    try:
        data = json.loads(read(HIDDEN_APPS, "{}"))
    except ValueError:
        data = {}
    apps = data.get("apps") if isinstance(data, dict) else None
    return apps if isinstance(apps, dict) else {}


def save_hidden_apps(apps):
    write_atomic(HIDDEN_APPS, json.dumps({"apps": apps}, indent=2) + "\n")
    return apps


def hidden_app_ids():
    return set(load_hidden_apps())


def _desktop_entry(path):
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str.lower
    try:
        parser.read(path, encoding="utf-8")
        return parser["Desktop Entry"]
    except Exception:
        return {}


def launcher_apps(include_hidden=None):
    """List XDG apps that a launcher would normally show, plus any we hid."""
    include_hidden = set(include_hidden or [])
    seen = {}
    for base in _data_dirs():
        appdir = os.path.join(base, "applications")
        if not os.path.isdir(appdir):
            continue
        for path in sorted(glob.glob(os.path.join(appdir, "*.desktop"))):
            desktop_id = os.path.basename(path)
            if desktop_id in seen:
                continue
            entry = _desktop_entry(path)
            if not entry or entry.get("Type", "Application").strip() != "Application":
                continue
            hidden = (entry.get("Hidden", "false").strip().lower() == "true"
                      or entry.get("NoDisplay", "false").strip().lower() == "true")
            if hidden and desktop_id not in include_hidden:
                continue
            name = (entry.get("Name") or desktop_id).strip() or desktop_id
            seen[desktop_id] = {
                "id": desktop_id,
                "name": name,
                "icon": (entry.get("Icon") or "").strip(),
                "comment": (entry.get("Comment") or "").strip(),
                "path": path,
            }
    return sorted(seen.values(), key=lambda app: app["name"].lower())


def _set_desktop_keys(text, values):
    """Set keys inside [Desktop Entry] without rewriting the rest of the file."""
    wanted = {key.lower(): value for key, value in values.items()}
    lines = (text or "").splitlines()
    out = []
    group = ""
    inserted = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if group.lower() == "desktop entry" and not inserted:
                out += [f"{key}={value}" for key, value in values.items()]
                inserted = True
            group = stripped[1:-1].strip()
            out.append(line)
            continue
        if group.lower() == "desktop entry" and "=" in stripped:
            key = stripped.split("=", 1)[0].strip().lower()
            if key in wanted:
                out.append(f"{key}={wanted[key]}")
                continue
        out.append(line)
    if group.lower() == "desktop entry" and not inserted:
        out += [f"{key}={value}" for key, value in values.items()]
        inserted = True
    if not inserted:
        out = ["[Desktop Entry]"] + [f"{key}={value}" for key, value in values.items()] + [""] + out
    return "\n".join(out).rstrip() + "\n"


def hide_app(desktop_id):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.desktop", desktop_id or ""):
        raise ValueError("Invalid application id")
    apps = load_hidden_apps()
    if desktop_id in apps:
        return True

    source = find_desktop_file(desktop_id)
    if not source:
        raise ValueError("That desktop entry could not be found")

    target = os.path.join(USER_APPLICATIONS, desktop_id)
    existed = os.path.isfile(target)
    original = read(target) if existed else read(source)
    if not original.strip():
        raise ValueError("That desktop entry is empty")

    os.makedirs(USER_APPLICATIONS, exist_ok=True)
    backup = ""
    if existed:
        os.makedirs(HIDDEN_APP_BACKUPS, exist_ok=True)
        backup = os.path.join(HIDDEN_APP_BACKUPS, desktop_id + ".orig")
        write_atomic(backup, original)
    patched = _set_desktop_keys(original, {"Hidden": "true", "NoDisplay": "true"})
    write_atomic(target, patched)
    try:
        os.chmod(target, 0o644)
    except OSError:
        pass

    apps[desktop_id] = {"target": target, "existed": existed, "backup": backup}
    save_hidden_apps(apps)
    return True


def unhide_app(desktop_id):
    apps = load_hidden_apps()
    meta = apps.pop(desktop_id, None)
    if meta is None:
        return True

    target = str(meta.get("target") or os.path.join(USER_APPLICATIONS, desktop_id))
    if meta.get("existed"):
        backup = str(meta.get("backup") or "")
        original = read(backup) if backup and os.path.isfile(backup) else ""
        if original.strip():
            write_atomic(target, original)
        elif os.path.isfile(target):
            restored = _set_desktop_keys(read(target), {"Hidden": "false", "NoDisplay": "false"})
            write_atomic(target, restored)
    elif os.path.isfile(target):
        try:
            os.remove(target)
        except OSError:
            pass

    save_hidden_apps(apps)
    return True


def human_size(n):
    """Return a compact byte size, e.g. 15.6 GiB."""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if abs(n) < 1024.0 or unit == "PiB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PiB"


def human_duration(seconds):
    """Return a compact uptime, e.g. 3d 7h."""
    try:
        seconds = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return "0m"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _meminfo():
    info = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    info[key] = int(parts[0]) * 1024  # kB -> bytes
    except OSError:
        pass
    return info


def _thermal_c():
    temps = []
    try:
        import glob
        for path in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
            value = read(path)
            if value.lstrip("-").isdigit():
                c = int(value) / 1000.0
                if 0 < c < 110:
                    temps.append(c)
    except Exception:
        pass
    return max(temps) if temps else None


def system_snapshot():
    """Live RAM, swap, storage, and related system numbers."""
    mem = _meminfo()
    total = mem.get("MemTotal", 0)
    available = mem.get("MemAvailable") or mem.get("MemFree", 0)
    used = max(0, total - available)
    swap_total = mem.get("SwapTotal", 0)
    swap_free = mem.get("SwapFree", swap_total)
    swap_used = max(0, swap_total - swap_free)

    try:
        disk = shutil.disk_usage(HOME)
    except OSError:
        disk = shutil.disk_usage("/")
    try:
        uptime = float(read("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        uptime = 0.0
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = 0.0
    try:
        processes = sum(name.isdigit() for name in os.listdir("/proc"))
    except OSError:
        processes = 0

    return {
        "ram": {
            "used": used, "total": total, "available": available,
            "fraction": used / total if total else 0.0,
        },
        "swap": {
            "used": swap_used, "total": swap_total,
            "fraction": swap_used / swap_total if swap_total else 0.0,
        },
        "disk": {
            "path": HOME, "used": disk.used, "total": disk.total,
            "free": disk.free,
            "fraction": disk.used / disk.total if disk.total else 0.0,
        },
        "load": load,
        "cores": os.cpu_count() or 1,
        "uptime": uptime,
        "processes": processes,
        "temp": _thermal_c(),
    }


def monitors_summary(data):
    out = []
    for m in data if isinstance(data, list) else []:
        try:
            out.append(f"{m['name']}  {m['width']}x{m['height']}@{round(m['refreshRate'])}Hz  scale {m['scale']:g}")
        except (KeyError, TypeError, ValueError):
            continue
    return out
