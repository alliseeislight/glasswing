# Overrides batch 2: dropdown fix, About, Keyboard Shortcuts, Notifications.
import json
import math
import os
import re
import shutil
import subprocess

import glass as _glass
from gi.repository import Gdk, GLib, Gtk

from glass import Popup, bg, clear, fire, run, run_rc


# ---------------------------------------------------------------- dropdown fix
def _popover_open(widget):
    w = widget.get_first_child()
    while w is not None:
        if isinstance(w, Gtk.Popover) and w.get_visible():
            return True
        if _popover_open(w):
            return True
        w = w.get_next_sibling()
    return False


def _active_changed_v2(self, win, _p):
    if win.is_active():
        self.was_active = True
        return
    if not (self.autohide and self.was_active and win.get_visible()):
        return

    def check():
        try:
            if win.is_active() or not win.get_visible():
                return False
            if _popover_open(win):
                return True
            self.hide()
        except Exception as e:
            print(f"autohide check failed: {e}", flush=True)
        return False

    GLib.timeout_add(250, check)


Popup._active_changed = _active_changed_v2


# ------------------------------------------------------------------------ css
_P2_CSS_DONE = False
_P2_CSS = b"""
.kbd { background-color: rgba(255, 255, 255, 0.14); border-radius: 7px; padding: 2px 9px; font-weight: bold; font-size: 12px; }
.about-logo { font-size: 96px; color: #ffffff; font-family: "Symbols Nerd Font", "Symbols Nerd Font Mono", "JetBrainsMono Nerd Font", "Hack Nerd Font", monospace; }
"""


def _p2_css():
    global _P2_CSS_DONE
    if _P2_CSS_DONE:
        return
    _P2_CSS_DONE = True
    try:
        prov = Gtk.CssProvider()
        prov.load_from_data(_P2_CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
    except Exception as e:
        print(f"p2 css failed: {e}", flush=True)


def _p2_rd(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return ""


def _p2_disks():
    out = run("df", "-B1", "--output=source,target,size,used,avail", "-x", "tmpfs", "-x", "devtmpfs", "-x", "efivarfs", "-x", "squashfs", "-x", "overlay")
    disks = []
    seen = set()
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue
        src, mnt = parts[0], parts[1]
        try:
            size, used, avail = int(parts[2]), int(parts[3]), int(parts[4])
        except ValueError:
            continue
        if not src.startswith("/dev/") or src in seen or size <= 0:
            continue
        seen.add(src)
        disks.append((src, mnt, size, used, avail))
    return disks


def _kernel_pkg(rel):
    base = _p2_rd("/usr/lib/modules/" + rel + "/pkgbase")
    if base:
        return base
    for suffix, pkg in (("-zen", "linux-zen"), ("-lts", "linux-lts"), ("-hardened", "linux-hardened")):
        if suffix in rel:
            return pkg
    return "linux"


def _norm_kernel(rel):
    return re.sub(r"-(?=[a-z])", ".", rel, count=1)


# ----------------------------------------------------------------------- About
class AboutPane(MacPane):
    COLORS = [(0.39, 0.62, 0.98), (0.98, 0.62, 0.20), (0.35, 0.78, 0.45), (0.70, 0.45, 0.90)]

    def build(self):
        _p2_css()
        self.search_terms = ["about", "this pc", "system", "kernel", "update", "storage", "arch", "memory", "processor", "software"]
        self._busy = False
        self.segs = []

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        logo = Gtk.Label(label="\uf303")
        logo.add_css_class("about-logo")
        logo.set_valign(Gtk.Align.CENTER)
        head.append(logo)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        info.set_valign(Gtk.Align.CENTER)
        self.name = _mac_label("This PC", "mac-title", xalign=0.0)
        self.os_lbl = _mac_label("", "mac-sub", xalign=0.0)
        self.cpu_lbl = _mac_label("", "mac-body", xalign=0.0)
        self.mem_lbl = _mac_label("", "mac-body", xalign=0.0)
        for w in (self.name, self.os_lbl, self.cpu_lbl, self.mem_lbl):
            info.append(w)
        head.append(info)
        self.box.append(head)

        mac_section(self.box, "Storage")
        self.stor_lbl = _mac_label("Reading disks...", "mac-body", xalign=0.0)
        self.box.append(self.stor_lbl)
        self.bar = Gtk.DrawingArea()
        self.bar.set_size_request(-1, 22)
        self.bar.set_draw_func(self._draw)
        self.box.append(self.bar)
        self.legend = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.box.append(self.legend)
        manage = Gtk.Button(label="Manage...")
        manage.add_css_class("mac-action")
        manage.set_halign(Gtk.Align.START)
        manage.connect("clicked", lambda _b: fire("xdg-open", os.path.expanduser("~")))
        self.box.append(manage)

        mac_section(self.box, "Update my kernel")
        card = mac_card()
        self.v_run = _mac_label("...", "mac-sub")
        self.v_latest = _mac_label("checking...", "mac-sub")
        self.v_pk = _mac_label("checking...", "mac-sub")
        card.append(mac_row("Running kernel", None, self.v_run))
        card.append(mac_row("Latest kernel", "From the Arch repositories", self.v_latest))
        card.append(mac_row("Latest software", "Packages with a newer version", self.v_pk))
        self.up_btn = Gtk.Button(label="Update")
        self.up_btn.add_css_class("mac-action")
        self.up_btn.connect("clicked", self._on_update)
        card.append(mac_row("Update", "Full system update, the kernel is included", self.up_btn))
        self.pw_rev = Gtk.Revealer()
        pw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pw_box.append(_mac_label("Enter your password to run the update", "mac-sub", xalign=0.0))
        pw_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pw = Gtk.PasswordEntry()
        self.pw.set_show_peek_icon(True)
        self.pw.set_hexpand(True)
        self.pw.connect("activate", self._start)
        go = Gtk.Button(label="Start update")
        go.add_css_class("mac-action")
        go.connect("clicked", self._start)
        pw_row.append(self.pw)
        pw_row.append(go)
        pw_box.append(pw_row)
        self.pw_rev.set_child(pw_box)
        card.append(self.pw_rev)
        self.prog = Gtk.ProgressBar()
        self.prog.set_visible(False)
        card.append(self.prog)
        self.up_status = _mac_label("", "mac-sub", xalign=0.0)
        self.up_status.set_wrap(True)
        card.append(self.up_status)
        self.box.append(card)
        self.box.append(self._status)

    def _draw(self, _a, cr, w, h):
        if w <= 0 or h <= 0:
            return
        r = 5
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.clip()
        cr.set_source_rgba(0.5, 0.5, 0.55, 0.25)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        x = 0.0
        for frac, col in self.segs:
            sw = max(0.0, frac * w)
            cr.set_source_rgba(col[0], col[1], col[2], 0.95)
            cr.rectangle(x, 0, sw, h)
            cr.fill()
            x += sw + 2

    def on_show(self):
        bg(self._work_fast, self._render_fast)
        bg(self._work_updates, self._render_updates)

    def _work_fast(self):
        d = {}
        d["model"] = _p2_rd("/sys/class/dmi/id/product_name") or "This PC"
        osr = {}
        for line in _p2_rd("/etc/os-release").splitlines():
            k, _, v = line.partition("=")
            osr[k] = v.strip().strip('"')
        d["os"] = osr.get("PRETTY_NAME", "Linux")
        cpu = ""
        for line in _p2_rd("/proc/cpuinfo").splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
        cpu = re.sub(r"\((R|TM)\)", "", cpu)
        cpu = re.sub(r"\s+CPU\b", "", cpu)
        d["cpu"] = re.sub(r"\s+", " ", cpu).strip()
        mem_kb = 0
        for line in _p2_rd("/proc/meminfo").splitlines():
            if line.startswith("MemTotal:"):
                mem_kb = int(line.split()[1])
                break
        d["mem"] = round(mem_kb / 1048576.0)
        rel = os.uname().release
        pkg = _kernel_pkg(rel)
        d["running"] = rel
        d["installed"] = (run("pacman", "-Q", pkg).split() + ["", ""])[1]
        d["disks"] = _p2_disks()
        return d

    def _render_fast(self, d=None, *rest):
        if not isinstance(d, dict):
            self.set_status("About error: " + str(d))
            return
        self.name.set_text(d["model"])
        self.os_lbl.set_text(d["os"])
        self.cpu_lbl.set_text("Processor   " + d["cpu"])
        self.mem_lbl.set_text("Memory   " + str(d["mem"]) + " GB")
        running = d["running"]
        inst = d["installed"]
        if inst and _norm_kernel(running) != inst:
            self.v_run.set_text(running + "  (restart to use " + inst + ")")
        else:
            self.v_run.set_text(running)
        disks = d["disks"]
        total = sum(x[2] for x in disks)
        avail = sum(x[4] for x in disks)
        if total:
            self.stor_lbl.set_text(f"{L.human_size(total)} ({L.human_size(avail)} available)")
        self.segs = []
        clear(self.legend)
        names = {"/": "System", "/home": "Home", "/boot": "Boot"}
        for i, (src, mnt, size, used, av) in enumerate(disks):
            col = self.COLORS[i % len(self.COLORS)]
            if total:
                self.segs.append((used / total, col))
            hexcol = "#%02x%02x%02x" % tuple(int(c * 255) for c in col)
            lab = Gtk.Label()
            lab.set_markup('<span foreground="%s">&#9679;</span> %s %s' % (hexcol, GLib.markup_escape_text(names.get(mnt, mnt)), L.human_size(used)))
            self.legend.append(lab)
        self.bar.queue_draw()

    def _work_updates(self):
        rel = os.uname().release
        pkg = _kernel_pkg(rel)
        rc, out = run_rc("checkupdates", timeout=90)
        installed = (run("pacman", "-Q", pkg).split() + ["", ""])[1]
        if rc not in (0, 2):
            return {"error": True}
        ups = [l.split() for l in out.splitlines() if "->" in l]
        latest = ""
        for u in ups:
            if len(u) >= 4 and u[0] == pkg:
                latest = u[3]
        return {"count": len(ups), "latest": latest, "installed": installed}

    def _render_updates(self, d=None, *rest):
        if not isinstance(d, dict) or d.get("error"):
            self.v_latest.set_text("Could not check")
            self.v_pk.set_text("Could not check (offline?)")
            self.up_btn.set_sensitive(not self._busy)
            return
        if d["latest"]:
            self.v_latest.set_text(d["latest"] + "  (newer)")
        else:
            self.v_latest.set_text((d["installed"] or "?") + "  (up to date)")
        cnt = d["count"]
        self.v_pk.set_text(f"{cnt} update{'s' if cnt != 1 else ''} available" if cnt else "Everything is up to date")
        self.up_btn.set_sensitive(cnt > 0 and not self._busy)

    def _on_update(self, _b):
        show = not self.pw_rev.get_reveal_child()
        self.pw_rev.set_reveal_child(show)
        if show:
            self.pw.grab_focus()

    def _start(self, _w):
        pw = self.pw.get_text()
        if not pw or self._busy:
            return
        self.pw.set_text("")
        self._busy = True
        self.pw_rev.set_reveal_child(False)
        self.up_btn.set_sensitive(False)
        self.prog.set_visible(True)
        self.prog.set_fraction(0.0)
        self.up_status.set_text("Starting the update...")
        import threading
        threading.Thread(target=self._update_worker, args=(pw,), daemon=True).start()

    def _update_worker(self, pw):
        try:
            proc = subprocess.Popen(
                ["sudo", "-S", "-p", "", "pacman", "-Syu", "--noconfirm", "--color", "never"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, env=_glass.ENV,
            )
            proc.stdin.write(pw + "\n")
            proc.stdin.close()
        except Exception as e:
            GLib.idle_add(self._update_done, 1, "Could not start: " + str(e), False)
            return
        last = ""
        authfail = False
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            low = line.lower()
            if "incorrect password" in low or "no password was provided" in low or "try again" in low:
                authfail = True
            last = line
            m = re.match(r"^\((\d+)/(\d+)\)\s+(.*)$", line)
            if m and int(m.group(2)) > 0:
                GLib.idle_add(self._update_progress, int(m.group(1)) / int(m.group(2)), m.group(3))
            elif "downloading" in low:
                GLib.idle_add(self._update_progress, None, "Downloading packages...")
        rc = proc.wait()
        GLib.idle_add(self._update_done, rc, last, authfail)

    def _update_progress(self, frac, text):
        if frac is None:
            self.prog.pulse()
        else:
            self.prog.set_fraction(frac)
        self.up_status.set_text(text)
        return False

    def _update_done(self, rc, last, authfail):
        self._busy = False
        self.prog.set_visible(False)
        self.up_btn.set_sensitive(True)
        if rc == 0:
            self.up_status.set_text("Update finished.")
        elif authfail:
            self.up_status.set_text("Wrong password. Try again.")
        else:
            self.up_status.set_text("Update failed: " + last)
        self.on_show()
        return False


# ------------------------------------------------------------ Keyboard Shortcuts
_MODS = {"SUPER": "Super", "MOD4": "Super", "WIN": "Super", "SHIFT": "Shift", "CTRL": "Ctrl", "CONTROL": "Ctrl", "ALT": "Alt", "MOD1": "Alt"}
_KEYS = {
    "RETURN": "Enter", "SPACE": "Space", "TAB": "Tab", "ESCAPE": "Esc", "PRINT": "Print Screen",
    "BACKSPACE": "Backspace", "DELETE": "Delete", "LEFT": "Left", "RIGHT": "Right", "UP": "Up", "DOWN": "Down",
    "MOUSE:272": "Left click", "MOUSE:273": "Right click", "MOUSE_DOWN": "Scroll down", "MOUSE_UP": "Scroll up",
}
_DSP_NAMES = {
    "window.close": "Close window", "window.kill": "Force close window", "window.float": "Toggle floating",
    "window.toggle_float": "Toggle floating", "window.fullscreen": "Fullscreen", "window.pin": "Pin window",
    "window.drag": "Drag window", "window.resize": "Resize window", "window.move": "Move window",
    "window.cycle_next": "Next window", "window.pseudo": "Pseudo-tile", "workspace": "Go to workspace",
    "focus": "Move focus", "exit": "Exit Hyprland",
}


def _key_parts(key):
    out = []
    for p in re.split(r"\s*\+\s*", key.strip()):
        if not p:
            continue
        u = p.upper()
        if u in _MODS:
            out.append(_MODS[u])
        elif u in _KEYS:
            out.append(_KEYS[u])
        elif u.startswith("XF86"):
            out.append(re.sub(r"(?<!^)(?=[A-Z])", " ", p[4:]))
        elif len(p) == 1:
            out.append(p.upper())
        else:
            out.append(p if p.isdigit() else p.capitalize())
    return out


def _lua_first_arg(src, start):
    depth = 0
    q = None
    i = start
    n = len(src)
    while i < n:
        c = src[i]
        if q:
            if c == "\\":
                i += 2
                continue
            if c == q:
                q = None
        else:
            if c in ('"', "'"):
                q = c
            elif c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    return src[start:i], i
                depth -= 1
            elif c == "," and depth == 0:
                return src[start:i], i
        i += 1
    return src[start:], n


def _lua_eval_key(expr, vars_):
    out = []
    for p in [x.strip() for x in expr.split("..")]:
        if len(p) >= 2 and p[0] in "\"'" and p[-1] == p[0]:
            out.append(p[1:-1])
        elif p in vars_:
            out.append(vars_[p])
        elif p.isdigit():
            out.append(p)
        else:
            out.append("N")
    return "".join(out)


def _scan_binds(path):
    try:
        with open(path) as f:
            src = f.read()
    except Exception:
        return []
    vars_ = dict(re.findall(r'local\s+(\w+)\s*=\s*"([^"]*)"', src))
    ms = []
    for m in re.finditer(r"hl\.bind\(", src):
        ls = src.rfind("\n", 0, m.start()) + 1
        if src[ls:m.start()].strip().startswith("--"):
            continue
        ms.append(m)
    found = []
    for idx, m in enumerate(ms):
        arg, end = _lua_first_arg(src, m.end())
        stop = ms[idx + 1].start() if idx + 1 < len(ms) else len(src)
        body = src[end:min(stop, end + 700)]
        before = src[max(0, m.start() - 200):m.start()]
        found.append((_lua_eval_key(arg, vars_), body, before))
    return found


def _describe(body, before):
    desc = re.search(r'description\s*=\s*"([^"]*)"', body)
    exe = re.search(r"exec_cmd\(\s*(?:\[\[(.*?)\]\]|\"(.*?)\"|'(.*?)')", body, re.S)
    dsp = re.search(r"hl\.dsp\.([\w\.]+)", body)
    plug = re.search(r"hl\.plugin\.(\w+)\.(\w+)", body)
    cat = "Other"
    name = ""
    if exe:
        cmd = (exe.group(1) or exe.group(2) or exe.group(3) or "").strip()
        words = cmd.split()
        name = "Run " + (os.path.basename(words[0]) if words else cmd)
        cat = "Apps and commands"
    elif plug:
        name = plug.group(2).replace("_", " ").title() + " (" + plug.group(1) + ")"
        cat = "Windows"
    elif dsp:
        raw = dsp.group(1)
        if raw == "exec_cmd":
            name = "Run a command"
            cat = "Apps and commands"
        else:
            name = _DSP_NAMES.get(raw) or raw.replace("window.", "").replace("workspace.", "workspace ").replace("_", " ").replace(".", " ").strip().capitalize()
            if raw.startswith("window"):
                cat = "Windows"
            elif raw.startswith(("workspace", "focus")):
                cat = "Workspaces and focus"
    note = ""
    for line in reversed(before.splitlines()):
        s = line.strip()
        if not s:
            continue
        if s.startswith("--"):
            note = s.lstrip("-").strip()
        break
    if note.lower().startswith("old bind"):
        note = ""
    if desc and desc.group(1).strip():
        return desc.group(1).strip(), cat
    if note:
        return note, cat
    return name or "Custom action", cat


def _gather_shortcuts():
    root = os.path.realpath(os.path.expanduser("~/.config/hypr"))
    found = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in ("scripts", ".git", "__pycache__")]
        for fn in sorted(fns):
            if fn.endswith(".lua"):
                found.extend(_scan_binds(os.path.join(dp, fn)))
    seen = set()
    cats = {}
    for key, body, before in found:
        desc, cat = _describe(body, before)
        parts = _key_parts(key)
        sig = (tuple(parts), desc)
        if sig in seen:
            continue
        seen.add(sig)
        cats.setdefault(cat, []).append((desc, parts))
    groups = []
    for cat in ("Apps and commands", "Windows", "Workspaces and focus", "Other"):
        if cat in cats:
            groups.append((cat, sorted(cats[cat], key=lambda r: r[0].lower())))
    groups.append(("Trackpad gestures", [
        ("Switch workspace", ["3 fingers", "Swipe left / right"]),
        ("Show desktop", ["3 fingers", "Swipe down"]),
        ("Window switcher", ["3 fingers", "Swipe up"]),
    ]))
    return groups


class KeyboardPane(MacPane):
    def build(self):
        _p2_css()
        self.search_terms = ["keyboard", "shortcuts", "keybinds", "hotkeys", "binds"]
        self.groups = []
        self.box.append(_mac_label("Keyboard Shortcuts", "mac-title"))
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search shortcuts")
        self.search.connect("search-changed", lambda _e: self._fill())
        self.box.append(self.search)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.box.append(self.list)
        self.box.append(self._status)

    def on_show(self):
        bg(_gather_shortcuts, self._loaded)

    def _loaded(self, groups=None, *rest):
        if not isinstance(groups, list):
            self.set_status("Could not read shortcuts: " + str(groups))
            return
        self.groups = groups
        self._fill()

    def _fill(self):
        clear(self.list)
        q = self.search.get_text().strip().lower()
        shown = 0
        for cat, rows in self.groups:
            rows2 = [r for r in rows if not q or q in r[0].lower() or q in " ".join(r[1]).lower()]
            if not rows2:
                continue
            shown += len(rows2)
            mac_section(self.list, cat)
            card = mac_card()
            for desc, parts in rows2:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                row.add_css_class("mac-row")
                d = _mac_label(desc, "mac-body", xalign=0.0)
                d.set_hexpand(True)
                d.set_wrap(True)
                row.append(d)
                chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
                chips.set_valign(Gtk.Align.CENTER)
                for p in parts:
                    chip = Gtk.Label(label=p)
                    chip.add_css_class("kbd")
                    chips.append(chip)
                row.append(chips)
                card.append(row)
            self.list.append(card)
        if not shown:
            self.list.append(_mac_label("No shortcuts found", "mac-sub", xalign=0.0))


# ---------------------------------------------------------------- Notifications
class NotificationsPane(MacPane):
    CFG = os.path.expanduser("~/.config/swaync/config.json")
    POS = [
        ("Top right", "right", "top"), ("Top left", "left", "top"), ("Top center", "center", "top"),
        ("Bottom right", "right", "bottom"), ("Bottom left", "left", "bottom"), ("Bottom center", "center", "bottom"),
    ]

    def build(self):
        self.search_terms = ["notifications", "focus", "do not disturb", "dnd", "notification position", "timeout"]
        self._guard = False
        self._deb = 0
        self.box.append(_mac_label("Notifications & Focus", "mac-title"))
        card = mac_card()
        row, self.dnd_sw = mac_toggle_row("Do Not Disturb", "Silence notification pop-ups", False, self._on_dnd)
        card.append(row)
        self.box.append(card)
        card2 = mac_card()
        names = [p[0] for p in self.POS]
        prow, self.pos_dd = mac_dropdown_row("Notification position", names, names[0], self._on_pos, "Where pop-ups appear")
        card2.append(prow)
        self.dur = mac_slider_row("Pop-up duration", 2, 30, 5, 1, 0, self._on_dur, "Seconds before a pop-up disappears")
        card2.append(self.dur)
        trow, _b = mac_button_row("Send a test notification", None, "Send", self._test)
        card2.append(trow)
        self.box.append(card2)
        self.box.append(self._status)

    def on_show(self):
        bg(self._work, self._render)

    def _work(self):
        cfg = {}
        try:
            with open(self.CFG) as f:
                cfg = json.load(f)
        except Exception:
            pass
        dnd = run("swaync-client", "-D").strip().lower() == "true"
        return cfg, dnd

    def _render(self, cfg=None, dnd=None, *rest):
        if not isinstance(cfg, dict):
            self.set_status("Notification error: " + str(cfg))
            return
        self._guard = True
        try:
            self.dnd_sw.set_active(bool(dnd))
            x = cfg.get("positionX", "right")
            y = cfg.get("positionY", "top")
            for i, (_n, px, py) in enumerate(self.POS):
                if px == x and py == y:
                    self.pos_dd.set_selected(i)
            t = float(cfg.get("timeout", 5))
            row = self.dur
            row._guard["g"] = True
            row._adj.set_value(t)
            row._val_lbl.set_text(row._fmt(t))
            row._guard["g"] = False
        finally:
            self._guard = False

    def _write_cfg(self, **kv):
        try:
            with open(self.CFG) as f:
                cfg = json.load(f)
        except Exception as e:
            self.set_status("Could not read the swaync config: " + str(e))
            return False
        try:
            if not os.path.exists(self.CFG + ".bak"):
                shutil.copy(self.CFG, self.CFG + ".bak")
            cfg.update(kv)
            with open(self.CFG, "w") as f:
                json.dump(cfg, f, indent=2)
                f.write("\n")
        except Exception as e:
            self.set_status("Could not save the swaync config: " + str(e))
            return False
        bg(lambda: run("swaync-client", "-R"))
        return True

    def _on_dnd(self, _s, state):
        if self._guard:
            return False
        flag = "-dn" if state else "-df"
        bg(lambda: run("swaync-client", flag))
        return False

    def _on_pos(self, name):
        if self._guard or not name:
            return
        for n, px, py in self.POS:
            if n == name:
                self._write_cfg(positionX=px, positionY=py)
                bg(lambda: run("notify-send", "Glass Arch", "Notifications will appear here"))
                return

    def _on_dur(self, v):
        if self._guard:
            return
        if self._deb:
            GLib.source_remove(self._deb)
        self._deb = GLib.timeout_add(500, self._apply_dur, int(v))

    def _apply_dur(self, v):
        self._deb = 0
        self._write_cfg(timeout=v, **{"timeout-low": v, "timeout-critical": v})
        return False

    def _test(self, _b):
        fire("notify-send", "Glass Arch", "This is a test notification")
