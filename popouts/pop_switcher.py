"""Window switcher (Mission Control style): shows open windows, click one to focus it."""

import json
import os

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango
from gi.repository import Gtk4LayerShell as LS

from glass import Popup, bg, run, fire, label, clear, scrolled

def _app_image(icon):
    if icon and os.path.isabs(icon) and os.path.isfile(icon):
        gicon = Gio.FileIcon.new(Gio.File.new_for_path(icon))
    else:
        gicon = Gio.ThemedIcon.new_with_default_fallbacks(icon or "application-x-executable")
    img = Gtk.Image.new_from_gicon(gicon)
    img.set_pixel_size(56)
    img.add_css_class("app-icon")
    return img


COLS = 4


def _icon_name(ic):
    if isinstance(ic, Gio.ThemedIcon):
        names = ic.get_names()
        return names[0] if names else None
    if isinstance(ic, Gio.FileIcon):
        f = ic.get_file()
        return f.get_path() if f is not None else None
    return None


def _icon_map():
    m = {}
    try:
        apps = Gio.AppInfo.get_all()
    except Exception:
        return m
    for app in apps:
        try:
            stem = (app.get_id() or "").lower()
            if stem.endswith(".desktop"):
                stem = stem[:-8]
            name = _icon_name(app.get_icon())
            if not stem or not name:
                continue
            m[stem] = name
            m[stem.split(".")[-1]] = name
        except Exception:
            continue
    return m


class Switcher(Popup):
    name = "switcher"
    width = 900
    centered = True
    autohide = False
    top = 0

    def __init__(self, app):
        self.wins = []
        self.cards = []
        self.sel = 0
        self._icons = None
        super().__init__(app)
        self.win.add_css_class("launcher")
        LS.set_namespace(self.win, "glass-launcher")
        LS.set_layer(self.win, LS.Layer.OVERLAY)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE)
        for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(self.win, edge, True)
            LS.set_margin(self.win, edge, 0)

    def place(self, x):
        pass

    def build(self, root):
        root.remove_css_class("pad")
        root.set_size_request(-1, -1)
        overlay = Gtk.Overlay()
        root.append(overlay)

        backdrop = Gtk.Box(hexpand=True, vexpand=True)
        backdrop.add_css_class("launcher-backdrop")
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_a: self.hide())
        backdrop.add_controller(click)
        overlay.set_child(backdrop)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.add_css_class("launcher-card")
        card.set_size_request(760, -1)
        card.set_halign(Gtk.Align.CENTER)
        card.set_valign(Gtk.Align.CENTER)
        overlay.add_overlay(card)
        self.card = card

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        head.add_css_class("launcher-head")
        head.append(label("Windows", "launcher-title"))
        self.count = label("", "dimtext", xalign=1.0, hexpand=True)
        head.append(self.count)
        card.append(head)

        self.flow = Gtk.FlowBox()
        self.flow.add_css_class("app-flow")
        self.flow.set_max_children_per_line(COLS)
        self.flow.set_min_children_per_line(2)
        self.flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.flow.set_activate_on_single_click(False)
        self.flow.set_homogeneous(True)
        self.flow.set_row_spacing(12)
        self.flow.set_column_spacing(12)
        self.flow.set_valign(Gtk.Align.START)
        card.append(scrolled(self.flow, 520))

        self.empty = label("No open windows", "launcher-empty", xalign=0.5)
        self.empty.set_visible(False)
        card.append(self.empty)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        self.win.add_controller(keys)

    def on_show(self):
        self.card.remove_css_class("open")
        bg(self._work, self._render)
        GLib.timeout_add(30, self._open_card)

    def _open_card(self):
        self.card.add_css_class("open")
        return False

    def hide(self):
        try:
            self.card.remove_css_class("open")
        except Exception:
            pass
        super().hide()

    def _work(self):
        out = run("hyprctl", "clients", "-j")
        try:
            data = json.loads(out)
        except Exception:
            return None
        wins = [w for w in data if w.get("mapped") and w.get("address")]
        wins.sort(key=lambda w: w.get("focusHistoryID", 999))
        return wins

    def _render(self, wins=None, *rest):
        clear(self.flow)
        self.cards = []
        if not isinstance(wins, list):
            self.count.set_text("Could not read windows")
            return
        if self._icons is None:
            self._icons = _icon_map()
        self.wins = wins
        self.empty.set_visible(not wins)
        self.count.set_text(f"{len(wins)} open" if wins else "")
        for w in wins:
            btn = self._tile(w)
            self.flow.append(btn)
            self.cards.append(btn)
        self.sel = 1 if len(wins) > 1 else 0
        self._mark()

    def _icon_for(self, w):
        cls = (w.get("class") or w.get("initialClass") or "").lower()
        return self._icons.get(cls) or self._icons.get(cls.split(".")[-1]) or cls or "application-x-executable"

    def _ws_label(self, w):
        name = str((w.get("workspace") or {}).get("name", "?"))
        if name.startswith("special:"):
            return name.split(":", 1)[1].title()
        return "Workspace " + name

    def _tile(self, w):
        btn = Gtk.Button()
        btn.add_css_class("app-tile")
        btn.set_focusable(False)
        btn.set_size_request(170, 140)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(_app_image(self._icon_for(w)))
        title = w.get("title") or w.get("class") or "Window"
        name = label(title, "app-name", xalign=0.5)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_max_width_chars(20)
        box.append(name)
        box.append(label(self._ws_label(w), "dimtext", xalign=0.5))
        btn.set_child(box)
        btn.connect("clicked", lambda _b, a=w["address"]: self.focus(a))
        return btn

    def _mark(self):
        child = self.flow.get_child_at_index(self.sel)
        if child is not None:
            self.flow.select_child(child)

    def focus(self, address):
        self.hide()
        fire("hyprctl", "dispatch", 'hl.dsp.focus({ window = "address:%s" })' % address)

    def _activate(self):
        if self.wins and 0 <= self.sel < len(self.wins):
            self.focus(self.wins[self.sel]["address"])

    def on_key(self, _ctl, keyval, _code, _state):
        n = len(self.cards)
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._activate()
            return True
        step = {
            Gdk.KEY_Right: 1, Gdk.KEY_Tab: 1,
            Gdk.KEY_Left: -1, Gdk.KEY_ISO_Left_Tab: -1,
            Gdk.KEY_Down: COLS, Gdk.KEY_Up: -COLS,
        }.get(keyval)
        if step is not None and n:
            if abs(step) == 1:
                self.sel = (self.sel + step) % n
            else:
                self.sel = max(0, min(n - 1, self.sel + step))
            self._mark()
            return True
        return False
