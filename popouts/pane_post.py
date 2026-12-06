# Post-class patches for SettingsPopup (runs after the class exists).
_orig_build = SettingsPopup.build


def _build_no_dots(self, root):
    _orig_build(self, root)
    try:
        shell = root.get_first_child()
        sidebar = shell.get_first_child()
        dots = sidebar.get_first_child()
        dots.set_visible(False)
    except Exception as e:
        print(f"could not hide the window dots: {e}", flush=True)


SettingsPopup.build = _build_no_dots
SettingsPopup.NAV = [
    (e[0], "Keyboard Shortcuts") + tuple(e[2:]) if len(e) > 1 and e[1] == "Keyboard" else e
    for e in SettingsPopup.NAV
]

if "LoginScreenPane" in globals():
    _nav = list(SettingsPopup.NAV)
    for _i, _e in enumerate(_nav):
        if len(_e) > 1 and _e[1] == "Wallpaper":
            _nav.insert(_i + 1, ("item", "Login Screen", "\U000f033e", "#8e8e93", LoginScreenPane))
            break
    SettingsPopup.NAV = _nav


try:
    import dock as _dockmod
    import shell_cfg as _SC2

    _orig_hide = _dockmod.Dock.hide_dock
    _orig_dinit = _dockmod.Dock.__init__

    def _hide_dock_v2(self, *a, **k):
        if getattr(self, "autohide", True) is False:
            return None
        return _orig_hide(self, *a, **k)

    def _dock_init_v2(self, *a, **k):
        _orig_dinit(self, *a, **k)
        try:
            self.autohide = bool(_SC2.load().get("dock", {}).get("autohide", True))
        except Exception:
            self.autohide = True

    _dockmod.Dock.hide_dock = _hide_dock_v2
    _dockmod.Dock.__init__ = _dock_init_v2
except Exception as _e:
    print("dock autohide patch failed:", _e, flush=True)


# ---------------------------------------------------------------- Pictures pane
# Appended to pane_post.py. Chooses the pictures for the Rust "picture" desktop widget.
# Everything is stored in shell.json (widgets.pictures.dir / .selected, widgets.items.picture.enabled);
# the Rust widgets process watches that file and updates within a couple of seconds.
import os as _pos
import threading as _pth

import shell_cfg as _PSC
from gi.repository import Gdk as _PGdk, GdkPixbuf as _PPix, GLib as _PGLib, Gtk as _PGtk
from glass import bg as _pbg, clear as _pclear


def _pic_cover(path, tw=210, th=130):
    fmt, iw, ih = _PPix.Pixbuf.get_file_info(path)
    if not iw or not ih:
        raise ValueError("unsupported image")
    s = max(tw / iw, th / ih)
    nw, nh = max(tw, int(iw * s + 0.5)), max(th, int(ih * s + 0.5))
    pix = _PPix.Pixbuf.new_from_file_at_scale(path, nw, nh, False)
    x, y = max(0, (pix.get_width() - tw) // 2), max(0, (pix.get_height() - th) // 2)
    return pix.new_subpixbuf(x, y, min(tw, pix.get_width()), min(th, pix.get_height())).copy()

_PIC_EXT = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".bmp", ".gif")


class PicturesPane(MacPane):
    def build(self):
        self.search_terms = ["pictures", "photos", "picture widget", "widget", "gallery", "desktop widget"]
        self._gen = 0
        self._guard = False
        self.buttons = {}
        self.picked = []
        self.box.append(_mac_label("Pictures", "mac-title"))
        card = mac_card()
        row, self.show_sw = mac_toggle_row("Picture widget", "Show the picture card on the desktop", True, self._on_show_toggle)
        card.append(row)
        self.box.append(card)

        top = _PGtk.Box(orientation=_PGtk.Orientation.HORIZONTAL, spacing=8)
        self.sub = _mac_label("", "mac-sub", xalign=0.0)
        self.sub.set_hexpand(True)
        top.append(self.sub)
        for text, fn in (("Select all", self._select_all), ("Clear", self._clear_all), ("Refresh", self._refresh)):
            b = _PGtk.Button(label=text)
            b.add_css_class("mac-action")
            b.connect("clicked", fn)
            top.append(b)
        self.box.append(top)

        self.flow = _PGtk.FlowBox()
        self.flow.set_selection_mode(_PGtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(3)
        self.flow.set_min_children_per_line(2)
        self.flow.set_column_spacing(8)
        self.flow.set_row_spacing(8)
        self.flow.set_homogeneous(True)
        self.box.append(self.flow)
        self.box.append(self._status)

    # ---- config
    def _dir(self):
        d = _PSC.load().get("widgets", {}).get("pictures", {}).get("dir", "~/Pictures/pics")
        return _pos.path.expanduser(d)

    def _save_picked(self):
        cfg = _PSC.load()
        cfg.setdefault("widgets", {}).setdefault("pictures", {})["selected"] = list(self.picked)
        _PSC.save(cfg)

    def _on_show_toggle(self, _s, state):
        if self._guard:
            return False
        cfg = _PSC.load()
        cfg.setdefault("widgets", {}).setdefault("items", {}).setdefault("picture", {})["enabled"] = bool(state)
        _PSC.save(cfg)
        self.set_status("Picture widget " + ("on" if state else "off"))
        return False

    # ---- listing
    def on_show(self):
        cfg = _PSC.load().get("widgets", {})
        self._guard = True
        try:
            self.show_sw.set_active(bool(cfg.get("items", {}).get("picture", {}).get("enabled", True)))
        finally:
            self._guard = False
        self.picked = list(cfg.get("pictures", {}).get("selected", []))
        self.sub.set_text("Scanning " + self._dir() + " ...")
        _pbg(self._scan, self._populate)

    def _refresh(self, _b=None):
        self.on_show()

    def _scan(self):
        d = self._dir()
        try:
            names = [n for n in _pos.listdir(d) if n.lower().endswith(_PIC_EXT)]
        except Exception:
            return []
        return sorted(names)[:300]

    def _populate(self, names=None, *rest):
        _pclear(self.flow)
        self.buttons = {}
        if not isinstance(names, list) or not names:
            self.sub.set_text("No pictures found in " + self._dir())
            return
        self.sub.set_text(f"{len(names)} pictures in {self._dir()}")
        jobs = []
        for name in names:
            btn = _PGtk.Button()
            btn.add_css_class("thumbbtn")
            btn.set_halign(_PGtk.Align.CENTER)
            pic = _PGtk.Picture()
            pic.set_size_request(210, 130)
            pic.set_halign(_PGtk.Align.CENTER)
            pic.set_can_shrink(False)
            pic.add_css_class("thumb")
            pic.set_overflow(_PGtk.Overflow.HIDDEN)
            btn.set_child(pic)
            btn.connect("clicked", lambda _b, n=name: self._toggle(n))
            self.flow.append(btn)
            self.buttons[name] = btn
            jobs.append((_pos.path.join(self._dir(), name), pic))
        self._mark()
        self._gen += 1
        _pth.Thread(target=self._thumb_worker, args=(jobs, self._gen), daemon=True).start()

    def _thumb_worker(self, jobs, gen):
        for path, pic in jobs:
            if gen != self._gen:
                return
            try:
                pix = _pic_cover(path)
            except Exception as e:
                print(f"picture thumb error {path}: {e}", flush=True)
                continue
            _PGLib.idle_add(self._set_thumb, pic, pix, gen)

    def _set_thumb(self, pic, pix, gen):
        if gen == self._gen:
            try:
                pic.set_paintable(_PGdk.Texture.new_for_pixbuf(pix))
            except Exception as e:
                print(f"picture thumb set error: {e}", flush=True)
        return False

    # ---- selection
    def _mark(self):
        for n, b in self.buttons.items():
            (b.add_css_class if n in self.picked else b.remove_css_class)("on")
        k = len(self.picked)
        self.set_status("None picked: the widget shows every picture" if k == 0
                        else "1 picture picked" if k == 1
                        else f"{k} pictures picked, rotating every minute")

    def _toggle(self, name):
        if name in self.picked:
            self.picked.remove(name)
        else:
            self.picked.append(name)
        self._save_picked()
        self._mark()

    def _select_all(self, _b=None):
        self.picked = list(self.buttons.keys())
        self._save_picked()
        self._mark()

    def _clear_all(self, _b=None):
        self.picked = []
        self._save_picked()
        self._mark()


try:
    _nav2 = list(SettingsPopup.NAV)
    if not any(len(_e) > 1 and _e[1] == "Pictures" for _e in _nav2):
        for _i, _e in enumerate(_nav2):
            if len(_e) > 1 and _e[1] == "Wallpaper":
                _nav2.insert(_i + 1, ("item", "Pictures", "\U000f02e9", "#34aadc", PicturesPane))
                break
        SettingsPopup.NAV = _nav2
except Exception as _pe:
    print("Pictures pane not added:", _pe, flush=True)
