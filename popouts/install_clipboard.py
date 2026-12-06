#!/usr/bin/env python3
"""Adds the glass clipboard popup. Run from inside the popouts folder."""
import os
import re
import shutil
import time

HERE = os.path.dirname(os.path.abspath(__file__))
COMP = os.path.normpath(os.path.join(HERE, "..", "..", "components"))
STAMP = str(int(time.time()))


def read(p):
    with open(p) as f:
        return f.read()


def write(p, s):
    shutil.copy(p, p + ".pre-clip-" + STAMP)
    with open(p, "w") as f:
        f.write(s)


def patch(path, old, new, marker):
    s = read(path)
    if marker in s:
        print("already patched:", os.path.basename(path), "(", marker, ")")
        return
    if old not in s:
        print("!! could not patch", os.path.basename(path), "- expected text not found")
        return
    write(path, s.replace(old, new, 1))
    print("patched", os.path.basename(path))


# 1. glass.py: let a popup centre itself instead of sitting under a bar module
patch(
    os.path.join(HERE, "glass.py"),
    """    def place(self, x):
        sw = screen_width()
        left = int(max(EDGE, min(x - self.width / 2, sw - self.width - EDGE)))
        LS.set_margin(self.win, LS.Edge.LEFT, left)
""",
    """    centered = False
    top = TOP_MARGIN

    def place(self, x):
        sw = screen_width()
        if self.centered:
            left = int((sw - self.width) / 2)
        else:
            left = int(max(EDGE, min(x - self.width / 2, sw - self.width - EDGE)))
        LS.set_margin(self.win, LS.Edge.LEFT, left)
        LS.set_margin(self.win, LS.Edge.TOP, self.top)
""",
    "self.centered",
)

# 2. glassd.py: register the popup
gd = os.path.join(HERE, "glassd.py")
patch(gd, "from pop_calendar import CalendarPopup\n",
      "from pop_calendar import CalendarPopup\nfrom pop_clipboard import ClipboardPopup\n", "ClipboardPopup")
patch(gd, '    "volume": VolumePopup,\n', '    "volume": VolumePopup,\n    "clipboard": ClipboardPopup,\n', '"clipboard"')


# 3. binds.lua: replace the old SUPER + V clipboard bind
def call_end(text, start):
    i = text.index("(", start)
    depth, n = 0, len(text)
    while i < n:
        if text.startswith("--", i):
            i = text.find("\n", i)
            if i < 0:
                return -1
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
            i = text.index("]]", i) + 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


binds = os.path.join(COMP, "binds.lua")
NEW_BIND = ('hl.bind("SUPER + V", hl.dsp.exec_cmd(os.getenv("HOME") .. '
            '"/.config/hypr/scripts/popouts/popup.sh clipboard"))')
if os.path.exists(binds):
    s = read(binds)
    if "popup.sh clipboard" in s:
        print("binds.lua already has the clipboard bind")
    else:
        pat = re.compile(r'hl\.bind\(\s*(?:M\s*\.\.\s*" \+ V"|"SUPER \+ V")')
        spans = []
        for m in pat.finditer(s):
            ls = s.rfind("\n", 0, m.start()) + 1
            if s[ls:m.start()].lstrip().startswith("--"):
                continue
            e = call_end(s, m.start())
            if e > 0:
                spans.append((ls, s.find("\n", e) if s.find("\n", e) >= 0 else len(s)))
        for a, b in reversed(spans):
            block = s[a:b]
            s = s[:a] + "\n".join("-- " + l if l.strip() else l for l in block.split("\n")) + s[b:]
        s = s.rstrip("\n") + "\n\n" + NEW_BIND + "\n"
        write(binds, s)
        print(f"binds.lua: disabled {len(spans)} old SUPER+V bind(s), added the glass clipboard bind")
else:
    print("!! binds.lua not found at", binds)

# 4. autostart: make sure the clipboard history is actually being recorded
au = os.path.join(COMP, "autostart.lua")
if os.path.exists(au):
    s = read(au)
    if "cliphist store" in s:
        print("autostart already records clipboard history")
    else:
        m = re.search(r'^([ \t]*)hl\.exec_cmd\("swaync"\)\n', s, re.M)
        if m:
            ind = m.group(1)
            add = (f'{ind}hl.exec_cmd("wl-paste --type text --watch cliphist store")\n'
                   f'{ind}hl.exec_cmd("wl-paste --type image --watch cliphist store")\n')
            write(au, s[:m.end()] + add + s[m.end():])
            print("autostart: added cliphist watchers")
        else:
            print("!! couldn't find the swaync line in autostart.lua - add the two wl-paste lines by hand")
print("done")
