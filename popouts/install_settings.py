#!/usr/bin/env python3
"""Adds the glass Settings app. Run from inside the popouts folder (after install_clipboard.py)."""
import os
import shutil
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HYPRDIR = os.path.normpath(os.path.join(HERE, "..", ".."))
COMP = os.path.join(HYPRDIR, "components")
STAMP = str(int(time.time()))
BIND_KEY = "SUPER + comma"


def read(p):
    with open(p) as f:
        return f.read()


def write(p, s):
    shutil.copy(p, p + ".pre-settings-" + STAMP)
    with open(p, "w") as f:
        f.write(s)


def patch(path, old, new, marker):
    s = read(path)
    if marker in s:
        print("already patched:", os.path.basename(path), "|", marker)
        return True
    if old not in s:
        print("!! could not patch", os.path.basename(path), "- expected text not found:", old.strip().splitlines()[0])
        return False
    write(path, s.replace(old, new, 1))
    print("patched", os.path.basename(path), "|", marker)
    return True


glass = os.path.join(HERE, "glass.py")
if "centered = False" not in read(glass):
    print("!! run install_clipboard.py first (it adds the base changes this needs)")
    raise SystemExit(1)

# --- glass.py: popups keep a reference to the app, can opt out of auto-hide, extra styles
patch(glass, "        self.hidden_at = 0.0\n", "        self.app = app\n        self.hidden_at = 0.0\n", "self.app = app")
patch(glass, "    centered = False\n", "    centered = False\n    autohide = True\n", "autohide = True")
patch(glass, "        elif self.was_active and win.get_visible():",
      "        elif self.autohide and self.was_active and win.get_visible():", "self.autohide and")

SW = ["#a8b8e6", "#9fd8c0", "#e8aebf", "#efbf9a", "#c3aee8", "#9fcfe8", "#d9cc9a", "#aeb8c4"]
css = (
    "button.swatch { min-width: 30px; min-height: 30px; padding: 0; border-radius: 30px; "
    "border: 2px solid rgba(255,255,255,0.25); box-shadow: none; background-image: none; }\n"
    "button.swatch.on { border: 2px solid #ffffff; }\n"
    + "".join(f"button.sw{i} {{ background-color: {c}; }}\n" for i, c in enumerate(SW))
    + "button.thumbbtn { background: transparent; background-image: none; border: 2px solid transparent; "
    "box-shadow: none; padding: 2px; border-radius: 18px; }\n"
    "button.thumbbtn:hover { background-color: rgba(255,255,255,0.12); }\n"
    "button.thumbbtn.on { border: 2px solid @glass_accent; }\n"
    ".thumb { border-radius: 14px; }\n"
)
anchor = "label.year { color: rgba(255,255,255,0.55); font-size: 20px; }\n"
patch(glass, anchor, anchor + css, "button.thumbbtn")

patch(glass, "button.chip {\n  background-color: rgba(255,255,255,0.10);",
      "button.chip {\n  background-image: none;\n  background-color: rgba(255,255,255,0.10);", "button.chip {\n  background-image: none;")

# --- glassd.py: register the window
gd = os.path.join(HERE, "glassd.py")
patch(gd, "from pop_clipboard import ClipboardPopup\n",
      "from pop_clipboard import ClipboardPopup\nfrom pop_settings import SettingsPopup\n", "SettingsPopup")
patch(gd, '    "clipboard": ClipboardPopup,\n', '    "clipboard": ClipboardPopup,\n    "settings": SettingsPopup,\n', '"settings"')

# --- accent.py: honour a manually chosen accent
ac = os.path.join(HERE, "accent.py")
patch(ac, "import colorsys\nimport os\nimport re\n", "import colorsys\nimport json\nimport os\nimport re\n", "import json")
patch(
    ac,
    "def compute(path=KITTY):",
    '''def _manual():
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


def compute(path=KITTY):''',
    "def _manual",
)
patch(ac, "    cols = _parse(path)\n    best = None\n",
      "    manual = _manual()\n    if manual:\n        return manual\n    cols = _parse(path)\n    best = None\n", "manual = _manual()")

# --- hyprland.lua: load the overrides written by the Settings app
hl = os.path.join(HYPRDIR, "hyprland.lua")
LOAD = 'pcall(dofile, os.getenv("HOME") .. "/.config/glass/hypr-user.lua")'
if os.path.exists(hl):
    s = read(hl)
    if "hypr-user.lua" in s:
        print("hyprland.lua already loads the overrides")
    else:
        write(hl, s.rstrip("\n") + "\n\n-- Settings app overrides (blur, rounding, gaps)\n" + LOAD + "\n")
        print("hyprland.lua: now loads the Settings overrides")
else:
    print("!! hyprland.lua not found at", hl, "- add this line at its end:\n   " + LOAD)

# --- binds.lua: SUPER + comma opens Settings
binds = os.path.join(COMP, "binds.lua")
if os.path.exists(binds):
    s = read(binds)
    if "popup.sh settings" in s:
        print("binds.lua already has the settings bind")
    elif '+ comma"' in s or '"SUPER + comma"' in s:
        print("!! SUPER + comma is already bound - pick another key for popup.sh settings")
    else:
        line = ('hl.bind("SUPER + comma", hl.dsp.exec_cmd(os.getenv("HOME") .. '
                '"/.config/hypr/scripts/popouts/popup.sh settings"))')
        write(binds, s.rstrip("\n") + "\n\n" + line + "\n")
        print("binds.lua: SUPER + comma opens Settings")
print("done")
