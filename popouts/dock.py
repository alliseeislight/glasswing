import json
import os
import socket
import time

from gi.repository import Gio, Gdk

from glass import *
import shell_cfg as C

HERE = os.path.dirname(os.path.abspath(__file__))
POPUP = os.path.join(HERE, "popup.sh")
ROFI_THEME = os.path.expanduser("~/.config/rofi/glass.rasi")

# Hyprland's Lua dispatch syntax differs between builds, so try the likely forms and remember the one that works.
FOCUS_EXPRS = [
    'hl.dsp.focus({ window = "address:%s" })',
    'hl.dsp.window.focus({ window = "address:%s" })',
    'hl.dsp.focus_window("address:%s")',
]
_focus_ok = None


def focus(address):
    global _focus_ok
    order = list(range(len(FOCUS_EXPRS)))
    if _focus_ok is not None:
        order.remove(_focus_ok)
        order.insert(0, _focus_ok)
    for i in order:
        rc, out = run_rc("hyprctl", "dispatch", FOCUS_EXPRS[i] % address, timeout=3)
        if rc == 0 and out.strip().lower() == "ok":
            _focus_ok = i
            return True
    print("dock: could not focus", address, "- tried", len(order), "forms")
    return False


def clients():
    try:
        data = json.loads(run("hyprctl", "clients", "-j"))
    except Exception:
        return []
    out = []
    for c in data:
        cls = (c.get("class") or "").strip()
        if not cls or not c.get("mapped", True) or c.get("hidden"):
            continue
        out.append({"class": cls, "address": c.get("address", ""), "focus": c.get("focusHistoryID", 99)})
    return out


def build_index():
    """window class (lower-case) -> desktop id"""
    idx = {}
    for info in Gio.AppInfo.get_all():
        try:
            if not info.should_show():
                continue
        except Exception:
            pass
        did = info.get_id() or ""
        keys = {did.lower().removesuffix(".desktop")}
        try:
            wm = info.get_startup_wm_class()
            if wm:
                keys.add(wm.lower())
        except Exception:
            pass
        exe = info.get_executable()
        if exe:
            keys.add(os.path.basename(exe).lower())
        for k in keys:
            idx.setdefault(k, did)
    return idx


POSITIONS = ("bottom", "left", "right")

TRIGGER_PX = 5   # cursor this close to the dock's edge reveals it
ZONE_PAD = 16    # extra px away from the dock that still counts as being on it


def normalise_position(value):
    value = str(value or "bottom").lower()
    return value if value in POSITIONS else "bottom"


def cursor_pos():
    # read the cursor from the Hyprland socket, fall back to hyprctl
    try:
        sig = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        path = os.path.join(os.environ["XDG_RUNTIME_DIR"], "hypr", sig, ".socket.sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            s.connect(path)
            s.sendall(b"/cursorpos")
            data = s.recv(128).decode().strip()
    except Exception:
        data = (run("hyprctl", "cursorpos", timeout=1) or "").strip()
    try:
        x, y = data.split(",")
        return int(float(x)), int(float(y))
    except Exception:
        return None


class Dock:
    def __init__(self, app):
        self.win = None
        cfg = C.load()
        self.full = cfg
        self.cfg = cfg["dock"]
        if not self.cfg.get("enabled", True):
            return
        self.index = build_index()
        self.sig = None
        self.size = int(self.cfg.get("icon_size", 44))
        self.position = normalise_position(self.cfg.get("position", "bottom"))
        self.anim_id = None

        if not self.cfg.get("pinned"):
            ids = [i.get_id() for i in Gio.AppInfo.get_all() if i.get_id()]
            self.cfg["pinned"] = C.default_pinned(ids)
            C.save(self.full)

        win = Gtk.ApplicationWindow(application=app)
        win.add_css_class("dock")
        if self.is_vertical():
            win.add_css_class("vertical")
        LS.init_for_window(win)
        LS.set_namespace(win, "glass-dock")
        LS.set_layer(win, LS.Layer.TOP)
        self.apply_anchors(win)
        LS.set_keyboard_mode(win, LS.KeyboardMode.NONE)
        # NO exclusive zone - overlay on top of windows
        self.box = Gtk.Box(orientation=self.box_orientation(), spacing=4)
        self.box.add_css_class("dockpad")
        win.set_child(self.box)
        self.win = win
        win.present()

        # State
        self.enabled = True
        self.visible = False
        self.target_visible = False
        self.animating = False
        self.last_activity = time.monotonic()
        self.hide_delay = 5.0  # seconds
        try:
            import json, os
            ms=json.load(open(os.path.expanduser("~/.config/glass/mac-settings.json")))
            self.hide_delay=float(ms.get("dock",{}).get("autohide_delay",5.0))
            cfg.get("dock",{})["icon_size"]=cfg.get("dock",{}).get("icon_size",self.size)
        except Exception:
            pass

        # Mouse tracking
        self.cursor_monitor = None
        self.autohide = bool(self.cfg.get("autohide", True))
        self.hide_delay = float(self.cfg.get("hide_delay", self.hide_delay))
        self.setup_mouse_tracking()

        # Animation
        self.dock_height = self.get_height()
        if self.autohide:
            self.start_animation()
        else:
            self.target_visible = True
            self.visible = True
            LS.set_margin(self.win, self.edge(), 8)

        # Initial refresh
        self.refresh()
        GLib.timeout_add_seconds(1, self.tick)

    # ---------------------------------------------------------------- geometry
    def is_vertical(self):
        return self.position in ("left", "right")

    def box_orientation(self):
        return Gtk.Orientation.VERTICAL if self.is_vertical() else Gtk.Orientation.HORIZONTAL

    def sep_orientation(self):
        return Gtk.Orientation.HORIZONTAL if self.is_vertical() else Gtk.Orientation.VERTICAL

    def edge(self):
        return {
            "bottom": LS.Edge.BOTTOM,
            "left": LS.Edge.LEFT,
            "right": LS.Edge.RIGHT,
        }[self.position]

    def get_thickness(self):
        """Dock cross-section (height at bottom, width at the sides)."""
        return self.size + 24  # icon + padding + dots

    def get_height(self):
        """Backwards-compatible name used by the settings pane."""
        return self.get_thickness()

    def apply_anchors(self, win=None):
        win = win or self.win
        if not win:
            return
        LS.set_anchor(win, LS.Edge.TOP, False)
        for edge, on in ((LS.Edge.BOTTOM, self.position == "bottom"),
                         (LS.Edge.LEFT, self.position == "left"),
                         (LS.Edge.RIGHT, self.position == "right")):
            LS.set_anchor(win, edge, on)
            if edge != self.edge():
                LS.set_margin(win, edge, 0)
        LS.set_margin(win, self.edge(), -self.get_thickness())  # start hidden

    def set_position(self, position):
        position = normalise_position(position)
        if not self.win or position == self.position:
            return
        if self.anim_id is not None:
            GLib.source_remove(self.anim_id)
            self.anim_id = None
        self.animating = False
        self.position = position
        self.cfg["position"] = position
        (self.win.add_css_class if self.is_vertical() else self.win.remove_css_class)("vertical")
        self.box.set_orientation(self.box_orientation())
        self.visible = False
        self.target_visible = False
        self.last_activity = time.monotonic()
        self.apply_anchors()
        self.dock_height = self.get_thickness()
        self.sig = None
        self.win.present()
        self.refresh()

    def set_enabled(self, on):
        self.enabled = on
        self.cfg["enabled"] = on
        if not self.win:
            return
        self.target_visible = False
        self.visible = False
        LS.set_margin(self.win, self.edge(), -self.dock_height)
        if on:
            self.sig = None
            self.win.present()
            self.refresh()
        else:
            self.win.set_visible(False)

    def setup_mouse_tracking(self):
        """Track mouse position to show/hide dock"""
        # Add motion controller to the dock window itself
        motion = Gtk.EventControllerMotion.new()
        motion.connect("enter", lambda *_a: self.record_activity())
        motion.connect("leave", lambda *_a: self.check_hide())
        self.win.add_controller(motion)

        # Also poll cursor position using hyprctl for global position
        GLib.timeout_add(100, self.check_cursor_position)

    def monitor_geom(self):
        try:
            display = Gdk.Display.get_default()
            mon = display.get_monitor_at_surface(self.win.get_surface())
            return mon.get_geometry() if mon else None
        except Exception:
            return None

    def pointer_metrics(self, x, y, geom):
        """Return (distance from dock edge, half-width of reveal half, on monitor)."""
        right = geom.x + geom.width
        bottom = geom.y + geom.height
        if self.position == "left":
            return x - geom.x, geom.width / 2.0, geom.y <= y < bottom
        if self.position == "right":
            return right - x, geom.width / 2.0, geom.y <= y < bottom
        return bottom - y, geom.height / 2.0, geom.x <= x < right

    def check_cursor_position(self):
        # dock edge reveals, far half of the monitor hides, 5s off the dock hides
        if not self.win or not self.enabled:
            return True
        pos = cursor_pos()
        geom = self.monitor_geom()
        if pos is None or geom is None:
            return True
        x, y = pos
        from_edge, half, on_monitor = self.pointer_metrics(x, y, geom)

        if not on_monitor or from_edge > half:
            self.hide_dock()
            return True

        zone = self.dock_height + 8 + ZONE_PAD
        at_edge = from_edge <= TRIGGER_PX
        over_dock = self.target_visible and from_edge <= zone
        if at_edge or over_dock:
            self.last_activity = time.monotonic()
            if not self.target_visible:
                self.show_dock()
        elif self.target_visible and time.monotonic() - self.last_activity > self.hide_delay:
            self.hide_dock()
        return True

    def check_hide(self):
        """Check if we should hide when mouse leaves dock"""
        if self.target_visible and time.monotonic() - self.last_activity > self.hide_delay:
            # Check if cursor is actually at bottom
            self.check_cursor_position()

    def show_dock(self):
        self.target_visible = True
        self.last_activity = time.monotonic()
        if not self.visible:
            self.start_animation()

    def hide_dock(self):
        self.target_visible = False
        if self.visible:
            self.start_animation()

    def start_animation(self):
        if self.animating:
            return
        self.animating = True
        self.animate_step()

    def animate_step(self):
        if not self.win:
            self.animating = False
            self.anim_id = None
            return False

        edge = self.edge()
        current_margin = LS.get_margin(self.win, edge)
        target_margin = 8 if self.target_visible else -self.dock_height

        # Smooth animation
        diff = target_margin - current_margin
        if abs(diff) < 2:
            LS.set_margin(self.win, edge, target_margin)
            self.visible = self.target_visible
            self.animating = False
            self.anim_id = None
            return False

        # Ease out animation
        step = diff * 0.3
        new_margin = current_margin + step
        LS.set_margin(self.win, edge, int(new_margin))

        # Continue animation
        self.anim_id = GLib.timeout_add(16, self.animate_step)
        return False

    def record_activity(self):
        self.last_activity = time.monotonic()
        if not self.target_visible:
            self.show_dock()

    # ---------------------------------------------------------------- state
    def tick(self):
        if not self.enabled:
            return True
        self.refresh()
        # Check auto-hide
        if self.visible and self.target_visible:
            if time.monotonic() - self.last_activity > self.hide_delay:
                self.hide_dock()
        return True

    def refresh(self):
        bg(clients, self.apply)

    def lookup(self, cls):
        c = cls.lower()
        return self.index.get(c) or self.index.get(c.replace("_", "-")) or self.index.get(c.replace("-", "_"))

    def apply(self, wins):
        running = {}
        for w in wins:
            did = self.lookup(w["class"]) or ("class:" + w["class"].lower())
            running.setdefault(did, []).append(w)
        items = []
        for did in self.cfg.get("pinned", []):
            info = Gio.DesktopAppInfo.new(did)
            if info is None:
                continue
            items.append({"id": did, "info": info, "wins": running.pop(did, []), "pinned": True,
                          "name": info.get_name(), "class": ""})
        extra = []
        for did, ws in running.items():
            info = Gio.DesktopAppInfo.new(did) if not did.startswith("class:") else None
            extra.append({"id": did, "info": info, "wins": ws, "pinned": False,
                          "name": info.get_name() if info else ws[0]["class"], "class": ws[0]["class"]})
        sig = tuple((i["id"], len(i["wins"]), i["pinned"]) for i in items + extra)
        if sig == self.sig:
            return
        self.sig = sig
        self.rebuild(items, extra)

    # ---------------------------------------------------------------- ui
    def rebuild(self, items, extra):
        clear(self.box)
        self.box.append(self.special("view-app-grid-symbolic", "Apps", self.open_launcher))
        self.box.append(self.sep())
        for it in items:
            self.box.append(self.make(it))
        if extra:
            self.box.append(self.sep())
            for it in extra:
                self.box.append(self.make(it))
        self.box.append(self.sep())
        self.box.append(self.special("preferences-system", "Settings", lambda: fire(POPUP, "settings")))

    def sep(self):
        s = Gtk.Separator(orientation=self.sep_orientation())
        s.add_css_class("docksep")
        return s

    def icon(self, it):
        img = Gtk.Image()
        info = it.get("info")
        if info is not None and info.get_icon() is not None:
            img.set_from_gicon(info.get_icon())
        else:
            img.set_from_icon_name((it.get("class") or "").lower() or "application-x-executable")
        img.set_pixel_size(self.size)
        return img

    def make(self, it):
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        btn = Gtk.Button()
        btn.add_css_class("dockbtn")
        btn.set_child(self.icon(it))
        btn.set_tooltip_text(it["name"])
        btn.connect("clicked", lambda _b, it=it: self.activate(it))
        # Track activity on hover
        hover = Gtk.EventControllerMotion.new()
        hover.connect("enter", lambda *_a: self.record_activity())
        btn.add_controller(hover)
        right = Gtk.GestureClick.new()
        right.set_button(3)
        right.connect("pressed", lambda *_a, it=it: self.toggle_pin(it))
        btn.add_controller(right)
        col.append(btn)
        dot = Gtk.Box()
        dot.add_css_class("dockdot")
        dot.set_halign(Gtk.Align.CENTER)
        dot.set_opacity(1.0 if it["wins"] else 0.0)
        col.append(dot)
        return col

    def special(self, icon_name, tip, fn):
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        btn = Gtk.Button()
        btn.add_css_class("dockbtn")
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(self.size)
        btn.set_child(img)
        btn.set_tooltip_text(tip)
        btn.connect("clicked", lambda _b: fn())
        hover = Gtk.EventControllerMotion.new()
        hover.connect("enter", lambda *_a: self.record_activity())
        btn.add_controller(hover)
        col.append(btn)
        dot = Gtk.Box()
        dot.add_css_class("dockdot")
        dot.set_opacity(0.0)
        col.append(dot)
        return col

    # ---------------------------------------------------------------- actions
    def open_launcher(self):
        fire(POPUP, "launcher")

    def activate(self, it):
        self.record_activity()
        if it["wins"]:
            best = sorted(it["wins"], key=lambda w: w["focus"])[0]
            if focus(best["address"]):
                GLib.timeout_add(200, lambda: (self.refresh(), False)[1])
                return
        info = it.get("info")
        if info is not None and info.get_filename():
            fire("gio", "launch", info.get_filename())
        GLib.timeout_add(1500, lambda: (self.refresh(), False)[1])

    def toggle_pin(self, it):
        if it["info"] is None:
            return
        pinned = self.cfg.setdefault("pinned", [])
        if it["id"] in pinned:
            pinned.remove(it["id"])
        else:
            pinned.append(it["id"])
        C.save(self.full)
        self.sig = None
        self.refresh()