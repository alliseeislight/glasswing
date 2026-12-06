import hashlib
import json
import math
import os
import queue
import re
import shutil
import subprocess
import threading
import time

import cairo
import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gio", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import GdkPixbuf, Gio, Pango, PangoCairo

from glass import *
import settings_logic as L
import shell_cfg as SC
import theme
import shlex
import glob, json as _json

HOME = os.path.expanduser("~")
KITTY = shutil.which("kitty") or "kitty"

# App installer cache
APP_CACHE_FILE = os.path.join(HOME, ".cache", "glass-app-cache.json")
APP_CACHE_TTL = 86400  # 24 hours


def hypr_get(keys):
    out = {}
    for k in keys:
        try:
            d = json.loads(run("hyprctl", "getoption", k, "-j"))
            for t in ("int", "float"):
                if t in d:
                    out[k] = d[t]
                    break
        except Exception:
            pass
    return out


def apply_palette_files(path):
    """Re-run wallust on a wallpaper (video -> one frame first), then reload everything that reads it."""
    src = path
    if path.lower().endswith(L.VID):
        src = "/tmp/glass-wall-frame.png"
        run_rc("ffmpeg", "-y", "-ss", "1", "-i", path, "-frames:v", "1", src, timeout=30)
    rc, text = run_rc("wallust", "run", src, timeout=60)
    run("pkill", "-USR1", "kitty")
    run("pkill", "-SIGUSR2", "waybar")
    run("swaync-client", "-rs")
    run("hyprctl", "reload")
    return rc, text


# ---------------------------------------------------------------- pages
class Page:
    def __init__(self, owner):
        self.owner = owner
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.status = label("", "dimtext")
        self.build()
        self.box.append(self.status)

    def say(self, text):
        self.status.set_text(text)

    def build(self):
        pass

    def on_show(self):
        pass


def sec(text):
    return label(text.upper(), "sec")


class CombinedPage(Page):
    """One sidebar entry made from several existing pages, in order."""

    def __init__(self, owner, parts):
        self.parts = parts
        self.children = []
        super().__init__(owner)

    def build(self):
        for i, (heading, cls) in enumerate(self.parts):
            if i:
                self.box.append(Gtk.Separator())
            self.box.append(sec(heading))
            child = cls(self.owner)
            child.say = self.say
            child.status.set_visible(False)
            self.adopt(child)
            self.children.append(child)

    def adopt(self, page):
        source = page.box
        children = []
        child = source.get_first_child()
        while child is not None:
            children.append(child)
            child = child.get_next_sibling()
        for child in children:
            if child is page.status:
                continue
            source.remove(child)
            self.box.append(child)

    def on_show(self):
        for child in self.children:
            child.on_show()


class SliderRow:
    def __init__(self, page, title, key, lo, hi):
        self.page, self.key, self.guard = page, key, False
        self.box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        t = label(title, "plain")
        t.set_size_request(140, -1)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.val = label("", "pct", xalign=1.0)
        self.box.append(t)
        self.box.append(self.scale)
        self.box.append(self.val)
        self.scale.connect("value-changed", self.changed)

    def set(self, v):
        self.guard = True
        self.scale.set_value(v)
        self.guard = False
        self.val.set_text(str(int(round(v))))

    def changed(self, scale):
        if self.guard:
            return
        v = int(round(scale.get_value()))
        self.val.set_text(str(v))
        self.page.queue(self.key, v)


class FloatSliderRow:
    def __init__(self, page, title, key, lo, hi, step=0.01, digits=2):
        self.page, self.key, self.guard = page, key, False
        self.step, self.digits = step, digits
        self.box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        t = label(title, "plain")
        t.set_size_request(140, -1)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.val = label("", "pct", xalign=1.0)
        self.box.append(t)
        self.box.append(self.scale)
        self.box.append(self.val)
        self.scale.connect("value-changed", self.changed)
        self.set(lo)

    def set(self, v):
        self.guard = True
        self.scale.set_value(float(v))
        self.guard = False
        self.val.set_text(f"{float(v):.{self.digits}f}")

    def changed(self, scale):
        if self.guard:
            return
        v = round(scale.get_value() / self.step) * self.step
        self.val.set_text(f"{v:.{self.digits}f}")
        self.page.queue(self.key, round(v, 4))


class LockPreview(Gtk.Overlay):
    """Small, Windows-style preview of what the login or lock screen will look like."""

    W, H = 320, 180

    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.state = {}
        self._bg_token = 0
        self._bg_timer = None
        self._bg_sig = None
        self._has_bg = False

        self.set_size_request(self.W, self.H)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_halign(Gtk.Align.START)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.add_css_class("preview")

        self.bg = Gtk.Picture()
        self.bg.set_size_request(self.W, self.H)
        self.bg.set_content_fit(Gtk.ContentFit.COVER)
        self.bg.set_hexpand(True)
        self.bg.set_vexpand(True)
        self.set_child(self.bg)

        self.layer = Gtk.DrawingArea()
        self.layer.set_size_request(self.W, self.H)
        self.layer.set_hexpand(True)
        self.layer.set_vexpand(True)
        self.layer.set_draw_func(self.draw)
        self.add_overlay(self.layer)

        GLib.timeout_add_seconds(1, self._tick)

    def set_state(self, state):
        self.state = dict(state or {})
        self.layer.queue_draw()
        if self._bg_timer:
            GLib.source_remove(self._bg_timer)
        self._bg_timer = GLib.timeout_add(110, self._render_bg)

    def _tick(self):
        if self.get_mapped():
            self.layer.queue_draw()
        return True

    def _source(self):
        st = self.state
        if self.mode == "sddm":
            path = str(st.get("wallpaper", "") or "")
            kind = str(st.get("wallpaper_kind", "image"))
        else:
            path = str(st.get("wallpaper", "screenshot") or "screenshot")
            if path == "screenshot":
                path = L.current_wallpaper()
            kind = "video" if path.lower().endswith(L.VID) else "image"
        return path, kind

    def _params(self):
        st = self.state
        if self.mode == "sddm":
            try:
                blur = max(0.0, min(12.0, float(st.get("blur", 48)) / 8.0))
            except (TypeError, ValueError):
                blur = 6.0
            return blur, 1.0, 1.0
        try:
            blur_size = float(st.get("blur_size", 8))
            passes = float(st.get("blur_passes", 4))
            blur = max(0.0, min(14.0, blur_size * 0.55 + max(0.0, passes - 1) * 0.65))
            bright = max(0.10, min(1.5, float(st.get("brightness", 0.72))))
            sat = max(0.0, min(2.0, 1.0 + float(st.get("vibrancy", 0.25))))
            return blur, bright, sat
        except (TypeError, ValueError):
            return 6.0, 0.72, 1.25

    def _render_bg(self):
        self._bg_timer = None
        path, kind = self._source()
        blur, bright, sat = self._params()
        sig = (path, kind, round(blur, 2), round(bright, 3), round(sat, 3))
        if sig == self._bg_sig:
            return False
        self._bg_sig = sig
        self._bg_token += 1
        token = self._bg_token

        if not path or not os.path.isfile(path):
            self._has_bg = False
            self.bg.set_paintable(None)
            self.layer.queue_draw()
            return False

        os.makedirs(os.path.join(HOME, ".cache", "glass"), exist_ok=True)
        out = os.path.join(HOME, ".cache", "glass", f"lock-preview-{self.mode}-{token}.png")

        def work():
            return self._make_bg(path, kind, blur, bright, sat, out)

        def done(result):
            if token != self._bg_token:
                if result:
                    try:
                        os.remove(result)
                    except OSError:
                        pass
                return
            if result:
                try:
                    pix = GdkPixbuf.Pixbuf.new_from_file(result)
                    self.bg.set_paintable(Gdk.Texture.new_for_pixbuf(pix))
                    self._has_bg = True
                except Exception:
                    self._has_bg = False
                    self.bg.set_paintable(None)
                try:
                    os.remove(result)
                except OSError:
                    pass
            else:
                self._has_bg = False
                self.bg.set_paintable(None)
            self.layer.queue_draw()

        bg(work, done)
        return False

    @staticmethod
    def _make_bg(src, kind, blur, brightness, saturation, out):
        frame = src
        temporary = ""
        try:
            if kind == "video" or src.lower().endswith(L.VID):
                if not shutil.which("ffmpeg"):
                    return ""
                temporary = out + ".frame.png"
                rc, _text = run_rc(
                    "ffmpeg", "-y", "-ss", "0.5", "-i", src, "-frames:v", "1",
                    "-vf", f"scale={LockPreview.W}:{LockPreview.H}:force_original_aspect_ratio=increase,"
                           f"crop={LockPreview.W}:{LockPreview.H}",
                    temporary, timeout=25,
                )
                if rc != 0 or not os.path.isfile(temporary):
                    return ""
                frame = temporary

            magick = shutil.which("magick") or shutil.which("convert")
            if not magick:
                return ""
            cmd = [
                magick, frame, "-auto-orient",
                "-resize", f"{LockPreview.W}x{LockPreview.H}^",
                "-gravity", "center",
                "-extent", f"{LockPreview.W}x{LockPreview.H}",
            ]
            if blur > 0.05:
                cmd += ["-blur", f"0x{blur:.1f}"]
            if abs(brightness - 1.0) > 0.01 or abs(saturation - 1.0) > 0.01:
                cmd += ["-modulate", f"{brightness * 100:.1f},{saturation * 100:.1f},100"]
            cmd.append(out)
            rc, _text = run_rc(*cmd, timeout=25)
            return out if rc == 0 and os.path.isfile(out) else ""
        except Exception:
            return ""
        finally:
            if temporary:
                try:
                    os.remove(temporary)
                except OSError:
                    pass

    @staticmethod
    def _rounded(cr, x, y, w, h, r):
        r = max(0.0, min(r, w / 2.0, h / 2.0))
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2.0)
        cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
        cr.close_path()

    @staticmethod
    def _text(cr, text, x, y, size, color=(1, 1, 1, 1), center=True, bold=False):
        text = str(text)
        if not text:
            return
        layout = PangoCairo.create_layout(cr)
        layout.set_text(text, -1)
        font = Pango.FontDescription(f"Inter {max(1.0, float(size)):.1f}")
        font.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
        layout.set_font_description(font)
        tw, th = layout.get_pixel_size()
        if center:
            x -= tw / 2.0
            y -= th / 2.0
        cr.set_source_rgba(*color)
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, layout)

    def draw(self, _area, cr, width, height):
        if width <= 1 or height <= 1:
            return
        if self.mode == "sddm":
            try:
                dim = max(0.0, min(1.0, float(self.state.get("dim", 0.12))))
            except (TypeError, ValueError):
                dim = 0.12
            if dim > 0:
                cr.set_source_rgba(0, 0, 0, dim)
                cr.paint()
            self._draw_sddm(cr, width, height)
        else:
            self._draw_hyprlock(cr, width, height)

    def _draw_sddm(self, cr, width, height):
        st = self.state
        s = height / 180.0
        cx = width / 2.0
        # macos-lock style: big clock top-center, date below, widgets left, password bottom
        clock_fmt = st.get("clock_format", st.get("clockFormat", "h:mm"))
        date_fmt = st.get("date_format", st.get("dateFormat", "ddd d MMM"))
        clock = self._qt_clock(clock_fmt)
        clock_size = max(20.0, min(52.0, 44.0 * s))
        clock_y = height * 0.22
        self._text(cr, clock, cx, clock_y, clock_size, (1, 1, 1, 0.95), bold=True)
        date_size = max(7.0, min(11.0, 9.0 * s))
        self._text(cr, self._qt_date(date_fmt), cx, clock_y + clock_size * 0.55,
                   date_size, (1, 1, 1, 0.78))

        # left widgets hint
        if st.get("widgetsEnabled", True):
            wx = 14.0 * s
            wy = height * 0.28
            cr.set_source_rgba(1, 1, 1, 0.14)
            self._rounded(cr, wx, wy, 34 * s, 34 * s, 6 * s)
            cr.fill()
            self._text(cr, str(time.strftime("%-d")), wx + 17 * s, wy + 18 * s, 10 * s, (1, 1, 1, 0.9), bold=True)
            if st.get("ringsEnabled", True):
                for i, col in enumerate([(0.38,0.84,0.56,0.85),(0.39,0.62,0.97,0.85),(1.0,0.72,0.32,0.85),(0.96,0.86,0.43,0.85)]):
                    ry = wy + 42 * s + i * 11 * s
                    cr.set_source_rgba(1,1,1,0.12)
                    cr.set_line_width(2.2*s)
                    cr.arc(wx+8*s, ry, 4*s, 0, 2*math.pi)
                    cr.stroke()
                    cr.set_source_rgba(*col)
                    cr.arc(wx+8*s, ry, 4*s, -math.pi/2, 1.2*math.pi)
                    cr.stroke()
            if st.get("weatherEnabled", True):
                self._text(cr, "󰖐 18°C", wx + 1*s, wy + 92*s, 6.5*s, (1,1,1,0.72), center=False)

        # bottom avatar + user + password
        user = os.environ.get("USER") or "user"
        avatar_r = max(7.0, 10.0 * s)
        avatar_y = height * 0.78
        cr.arc(cx, avatar_y, avatar_r, 0, 2 * math.pi)
        cr.set_source_rgba(0.66, 0.72, 0.90, 0.82)
        cr.fill()
        self._text(cr, user[:1].upper(), cx, avatar_y, avatar_r * 0.9, (0.06, 0.07, 0.10, 0.95), bold=True)
        self._text(cr, user, cx, avatar_y + avatar_r + 6.0 * s, 6.5 * s, (1, 1, 1, 0.86))
        iw = max(80.0, min(width - 30.0, 120.0 * s))
        ih = max(12.0, 16.0 * s)
        ix, iy = cx - iw / 2.0, height * 0.90 - ih / 2.0
        self._rounded(cr, ix, iy, iw, ih, ih / 2.0)
        cr.set_source_rgba(1, 1, 1, 0.12)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.22)
        cr.set_line_width(1.0)
        cr.stroke()
        self._text(cr, "Enter Password", cx, iy + ih / 2.0, 6.0 * s, (1, 1, 1, 0.55))

    def _draw_hyprlock(self, cr, width, height):
        st = self.state
        s = height / 900.0
        cx, cy = width / 2.0, height / 2.0

        def number(key, default, lo, hi):
            try:
                return max(lo, min(hi, float(st.get(key, default))))
            except (TypeError, ValueError):
                return default

        card_w = max(28.0, min(width - 18.0, number("card_width", 440, 0, 1200) * s))
        card_h = max(28.0, min(height - 18.0, number("card_height", 380, 0, 1200) * s))
        card_x, card_y = cx - card_w / 2.0, cy + 10.0 * s - card_h / 2.0
        radius = max(0.0, min(card_w / 2.0, card_h / 2.0,
                              number("card_rounding", 36, 0, 200) * s))
        self._rounded(cr, card_x, card_y, card_w, card_h, radius)
        cr.set_source_rgba(0.08, 0.09, 0.13, number("card_opacity", 0.40, 0, 0.8))
        cr.fill_preserve()
        if number("card_border", 1, 0, 20) > 0:
            cr.set_source_rgba(1, 1, 1, 0.26)
            cr.set_line_width(max(0.8, number("card_border", 1, 0, 20) * s))
            cr.stroke()
        else:
            cr.new_path()

        clock_size = max(10.0, min(32.0, number("clock_size", 88, 24, 300) * s))
        clock = self._hypr_clock()
        self._text(cr, clock, cx, cy + 120.0 * s, clock_size, (1, 1, 1, 0.96), bold=True)

        if st.get("show_date", True):
            date_size = max(6.0, min(16.0, number("date_size", 18, 6, 80) * s))
            date = self._hypr_date()
            self._text(cr, date, cx, cy + 50.0 * s, date_size, (1, 1, 1, 0.70))

        if st.get("show_user", True):
            self._text(cr, os.environ.get("USER") or "user", cx, cy - 20.0 * s,
                       max(6.0, min(14.0, 16.0 * s)), (0.66, 0.72, 0.90, 0.95))

        iw = max(56.0, min(width - 24.0, number("input_width", 320, 80, 1200) * s))
        ih = max(12.0, min(30.0, number("input_height", 52, 20, 180) * s))
        ix, iy = cx - iw / 2.0, cy - 90.0 * s - ih / 2.0
        inset = max(0.0, min(iw / 2.0, ih / 2.0,
                            number("input_rounding", 26, 0, 100) * s))
        self._rounded(cr, ix, iy, iw, ih, inset)
        cr.set_source_rgba(1, 1, 1, 0.10)
        cr.fill_preserve()
        cr.set_source_rgba(0.66, 0.72, 0.90, 0.50)
        cr.set_line_width(1.0)
        cr.stroke()
        placeholder = re.sub(r"<[^>]+>", "", str(st.get("placeholder", "Enter password"))).strip()
        self._text(cr, placeholder or "Enter password", cx, iy + ih / 2.0,
                   max(6.0, min(11.0, 14.0 * s)), (1, 1, 1, 0.55))

    def _hypr_clock(self):
        st = self.state
        if st.get("clock_24h", True):
            fmt = "%H:%M"
        else:
            fmt = "%-I:%M"
        if st.get("clock_seconds", False):
            fmt += ":%S"
        if not st.get("clock_24h", True):
            fmt += " %p"
        return time.strftime(fmt)

    def _hypr_date(self):
        try:
            return time.strftime(str(self.state.get("date_format", "%A, %d %B")))
        except ValueError:
            return time.strftime("%A, %d %B")

    @staticmethod
    def _qt_clock(fmt):
        tokens = re.findall(r"HH|hh|H|h|mm|ss|AP|ap|.", str(fmt or "h:mm"))
        mapping = {
            "HH": "%H", "hh": "%I", "H": "%-H", "h": "%-I",
            "mm": "%M", "ss": "%S", "AP": "%p", "ap": "%p",
        }
        try:
            return time.strftime("".join(mapping.get(token, token) for token in tokens))
        except ValueError:
            return time.strftime("%-I:%M")

    @staticmethod
    def _qt_date(fmt):
        tokens = re.findall(r"dddd|ddd|dd|d|MMMM|MMM|MM|M|yyyy|yy|y|.", str(fmt or "ddd MMM d"))
        mapping = {
            "dddd": "%A", "ddd": "%a", "dd": "%d", "d": "%-d",
            "MMMM": "%B", "MMM": "%b", "MM": "%m", "M": "%-m",
            "yyyy": "%Y", "yy": "%y", "y": "%Y",
        }
        try:
            return time.strftime("".join(mapping.get(token, token) for token in tokens))
        except ValueError:
            return time.strftime("%a %b %-d")


class StatGraph(Gtk.Box):
    """Compact donut-style pie chart with the percentage in the middle."""

    def __init__(self, title, color):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.color = tuple(max(0, min(1, c / 255.0)) for c in color)
        self.fraction = 0.0

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.append(label(title.upper(), "sec", hexpand=True))
        self.append(head)

        self.graph = Gtk.DrawingArea()
        self.graph.set_size_request(148, 148)
        self.graph.set_halign(Gtk.Align.CENTER)
        self.graph.add_css_class("statgraph")
        self.graph.set_draw_func(self.draw)
        self.append(self.graph)

        self.detail = label("", "dimtext")
        self.detail.set_wrap(True)
        self.detail.set_justify(Gtk.Justification.CENTER)
        self.append(self.detail)

    def update(self, fraction, detail):
        self.fraction = max(0.0, min(1.0, float(fraction)))
        self.detail.set_text(detail)
        self.graph.queue_draw()

    def draw(self, _area, cr, width, height):
        if width <= 8 or height <= 8:
            return
        r, g, b = self.color
        cx, cy = width / 2.0, height / 2.0
        radius = min(width, height) / 2.0 - 10.0
        thickness = max(12.0, radius * 0.30)
        ring = radius - thickness / 2.0
        start = -math.pi / 2.0

        cr.set_source_rgba(1, 1, 1, 0.085)
        cr.set_line_width(thickness)
        cr.set_line_cap(cairo.LINE_CAP_BUTT)
        cr.arc(cx, cy, ring, 0, 2 * math.pi)
        cr.stroke()

        if self.fraction > 0:
            cr.set_source_rgba(r, g, b, 0.96)
            cr.set_line_width(thickness)
            cr.set_line_cap(cairo.LINE_CAP_ROUND if self.fraction < 0.98 else cairo.LINE_CAP_BUTT)
            end = start + 2 * math.pi * self.fraction
            if self.fraction >= 0.999:
                cr.arc(cx, cy, ring, 0, 2 * math.pi)
            else:
                cr.arc(cx, cy, ring, start, end)
            cr.stroke()

        font_size = max(22.0, min(34.0, radius * 0.42))
        LockPreview._text(cr, f"{self.fraction * 100:.0f}%", cx, cy - 5,
                          font_size, (1, 1, 1, 0.97), center=True, bold=True)
        LockPreview._text(cr, "USED", cx, cy + max(16.0, font_size * 0.62),
                          max(8.0, font_size * 0.34), (1, 1, 1, 0.50), center=True)


class LookPage(Page):
    SLIDERS = [
        ("Blur size", "decoration:blur:size", 1, 20),
        ("Blur passes", "decoration:blur:passes", 1, 6),
        ("Corner rounding", "decoration:rounding", 0, 32),
        ("Gaps between windows", "general:gaps_in", 0, 20),
        ("Gaps to screen edge", "general:gaps_out", 0, 40),
    ]

    def build(self):
        self.timer = None
        self.rows = []
        self.box.append(sec("Accent colour"))
        modes = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.auto_btn = Gtk.Button(label="Follow wallpaper")
        self.auto_btn.add_css_class("chip")
        self.auto_btn.connect("clicked", lambda _b: self.set_accent("auto"))
        modes.append(self.auto_btn)
        self.box.append(modes)
        sw = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        sw.set_margin_top(4)
        self.swatches = []
        for i, hexv in enumerate(L.SWATCHES):
            b = Gtk.Button()
            b.add_css_class("swatch")
            b.add_css_class(f"sw{i}")
            b.connect("clicked", lambda _b, h=hexv: self.set_accent("manual", h))
            sw.append(b)
            self.swatches.append((b, hexv))
        self.box.append(sw)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Glass & layout"))
        for title, key, lo, hi in self.SLIDERS:
            r = SliderRow(self, title, key, lo, hi)
            self.rows.append(r)
            self.box.append(r.box)
        reset = Gtk.Button(label="Reset to the rice defaults")
        reset.add_css_class("chip")
        reset.set_halign(Gtk.Align.START)
        reset.connect("clicked", lambda _b: self.reset())
        self.box.append(reset)

    def on_show(self):
        self.mark_accent()
        keys = [r.key for r in self.rows]
        bg(lambda: hypr_get(keys), self.fill)

    def fill(self, vals):
        for r in self.rows:
            if r.key in vals:
                r.set(vals[r.key])

    def mark_accent(self):
        st = L.load_settings()
        manual = st.get("accent_mode") == "manual"
        cur = (st.get("accent") or "").lower()
        (self.auto_btn.remove_css_class if manual else self.auto_btn.add_css_class)("current")
        for b, hexv in self.swatches:
            (b.add_css_class if manual and hexv == cur else b.remove_css_class)("on")

    def set_accent(self, mode, hexv=None):
        st = L.load_settings()
        st["accent_mode"] = mode
        if hexv:
            st["accent"] = hexv
        L.save_settings(st)
        self.mark_accent()
        self.owner.app.refresh_accent()
        self.say("Accent follows your wallpaper" if mode == "auto" else "Accent set")

    def queue(self, key, value):
        st = L.load_settings()
        st.setdefault("hypr", {})[key] = value
        L.save_settings(st)
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(500, self.apply)

    def apply(self):
        self.timer = None

        def work():
            L.write_atomic(L.USER_LUA, L.lua_text(L.load_settings().get("hypr", {})))
            run("hyprctl", "reload")
            return run("hyprctl", "configerrors").strip()

        def done(err):
            self.say("Applied" if not err else "Hyprland rejected a value: " + err.splitlines()[0][:110])

        self.say("Applying…")
        bg(work, done)
        return False

    def reset(self):
        st = L.load_settings()
        st["hypr"] = {}
        L.save_settings(st)
        self.say("Resetting…")

        def work():
            L.write_atomic(L.USER_LUA, L.lua_text({}))
            run("hyprctl", "reload")
            return hypr_get([r.key for r in self.rows])

        def done(vals):
            self.fill(vals)
            self.say("Back to the rice defaults")

        bg(work, done)


class WallpaperPage(Page):
    def build(self):
        self.thumbs = {}
        self.buttons = {}
        self.cur = ""
        self.video_queue = queue.Queue()
        threading.Thread(target=self._video_worker, daemon=True).start()
        self.box.append(sec("Wallpaper"))
        self.mode = "desktop"
        self.desktop_cur = L.current_wallpaper()
        self.login_cur = ""
        try:
            info = L.read_sddm_settings()
            cache = info.get("wallpaper", "")
            if cache and os.path.isfile(cache):
                import hashlib
                def digest(path):
                    h = hashlib.sha256()
                    with open(path, "rb") as f:
                        for chunk in iter(lambda: f.read(1024 * 1024), b""):
                            h.update(chunk)
                    return h.digest()
                cached_hash = digest(cache)
                for candidate, _is_video in L.wallpapers():
                    try:
                        if digest(candidate) == cached_hash:
                            self.login_cur = candidate
                            break
                    except OSError:
                        pass
        except Exception:
            pass
        modes = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.desktop_mode_btn = Gtk.ToggleButton(label="Desktop")
        self.login_mode_btn = Gtk.ToggleButton(label="Login Screen")
        self.login_mode_btn.set_group(self.desktop_mode_btn)
        self.desktop_mode_btn.set_active(True)
        for b in (self.desktop_mode_btn, self.login_mode_btn):
            b.add_css_class("chip")
            modes.append(b)
        self.desktop_mode_btn.connect("toggled", lambda b: self.switch_mode("desktop") if b.get_active() else None)
        self.login_mode_btn.connect("toggled", lambda b: self.switch_mode("login") if b.get_active() else None)
        self.box.append(modes)
        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(3)
        self.flow.set_min_children_per_line(2)
        self.flow.set_column_spacing(8)
        self.flow.set_row_spacing(8)
        self.flow.set_homogeneous(True)
        self.box.append(self.flow)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        nxt = Gtk.Button(label="Next wallpaper")
        nxt.add_css_class("chip")
        nxt.connect("clicked", lambda _b: self.next_wall())
        row.append(nxt)
        if shutil.which("waypaper"):
            wp = Gtk.Button(label="Open Waypaper")
            wp.add_css_class("chip")
            wp.connect("clicked", lambda _b: (fire("waypaper"), self.owner.hide()))
            row.append(wp)
        self.box.append(row)
        self.desktop_controls = row

        self.box.append(Gtk.Separator())
        self.box.append(sec("Colour style"))
        self.pal_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pal_btns = {}
        for name in L.PALETTES:
            b = Gtk.Button(label=name)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, n=name: self.set_palette(n))
            self.pal_row.append(b)
            self.pal_btns[name] = b
        self.box.append(self.pal_row)
        self.pal_row.set_visible(True)


    def on_show(self):
        self.desktop_cur = L.current_wallpaper()
        if not self.buttons:
            self.fill_grid()
        self.mark()
        pal = L.palette_get()
        for n, b in self.pal_btns.items():
            (b.add_css_class if n == pal else b.remove_css_class)("current")

    def switch_mode(self, mode):
        self.mode = mode
        if hasattr(self, "desktop_controls"):
            self.desktop_controls.set_visible(mode == "desktop")
        if hasattr(self, "pal_row"):
            self.pal_row.set_visible(mode == "desktop")
        self.mark()
        self.say("Choose a wallpaper for the " + ("desktop" if mode == "desktop" else "login screen"))

    def fill_grid(self):
        walls = L.wallpapers()
        if not walls:
            self.flow.append(label("Put images or videos in ~/Pictures/wallpapers", "dimtext"))
            return
        for path, is_video in walls:
            btn = Gtk.Button()
            btn.add_css_class("thumbbtn")
            btn.set_tooltip_text(os.path.basename(path))
            if is_video:
                holder = Gtk.Overlay()
                holder.set_size_request(self.TW, self.TH)
                holder.set_overflow(Gtk.Overflow.HIDDEN)
                holder.add_css_class("thumb")
                holder.add_css_class("thumbbox")
                pic = Gtk.Picture()
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_hexpand(True)
                pic.set_vexpand(True)
                holder.set_child(pic)
                badge = Gtk.Label(label="󰕧")
                badge.add_css_class("videobadge")
                badge.set_halign(Gtk.Align.CENTER)
                badge.set_valign(Gtk.Align.CENTER)
                holder.add_overlay(badge)
                btn.set_child(holder)
                self.video_queue.put((path, pic))
            else:
                pic = Gtk.Picture()
                pic.set_size_request(self.TW, self.TH)
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.add_css_class("thumb")
                pic.set_overflow(Gtk.Overflow.HIDDEN)
                btn.set_child(pic)
                bg(lambda p=path: self.load_thumb(p), lambda pix, pc=pic: self.set_thumb(pc, pix))
            btn.connect("clicked", lambda _b, p=path: self.apply_wall(p))
            self.flow.append(btn)
            self.buttons[path] = btn

    def _video_worker(self):
        while True:
            path, pic = self.video_queue.get()
            try:
                thumb = self.video_thumb(path)
                pix = self.load_thumb(thumb) if thumb else None
            except Exception:
                pix = None
            GLib.idle_add(self._video_done, pic, pix)

    @staticmethod
    def _video_done(pic, pix):
        if pix is not None:
            pic.set_paintable(Gdk.Texture.new_for_pixbuf(pix))
        return False

    @staticmethod
    def video_thumb(path):
        if not shutil.which("ffmpeg"):
            return ""
        try:
            stat = os.stat(path)
            key = f"{path}|{stat.st_mtime_ns}|{stat.st_size}"
        except OSError:
            key = path
        digest = hashlib.sha256(key.encode("utf-8", "surrogateescape")).hexdigest()[:24]
        outdir = os.path.join(HOME, ".cache", "glass", "video-thumbs")
        out = os.path.join(outdir, digest + ".jpg")
        if os.path.isfile(out) and os.path.getsize(out) > 0:
            return out
        os.makedirs(outdir, exist_ok=True)
        tmp = out + ".tmp.jpg"
        vf = "scale=480:270:force_original_aspect_ratio=increase,crop=480:270"
        for seek in ("1", "0"):
            rc, _text = run_rc(
                "ffmpeg", "-y", "-ss", seek, "-i", path, "-frames:v", "1",
                "-vf", vf, "-q:v", "3", tmp, timeout=25,
            )
            if rc == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
                try:
                    os.replace(tmp, out)
                    return out
                except OSError:
                    pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        return ""

    TW, TH = 172, 97

    @staticmethod
    def load_thumb(path, tw=None, th=None):
        try:
            tw = tw or WallpaperPage.TW
            th = th or WallpaperPage.TH
            info = GdkPixbuf.Pixbuf.get_file_info(path)
            w, h = info[1], info[2]
            k = max(tw / w, th / h)
            sw, sh = max(tw, int(w * k + 0.5)), max(th, int(h * k + 0.5))
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, sw, sh, False)
            return pix.new_subpixbuf((sw - tw) // 2, (sh - th) // 2, tw, th)
        except Exception:
            return None

    @staticmethod
    def set_thumb(pic, pix):
        if pix is not None:
            pic.set_paintable(Gdk.Texture.new_for_pixbuf(pix))

    def mark(self):
        current = self.desktop_cur if self.mode == "desktop" else self.login_cur
        for p, b in self.buttons.items():
            (b.add_css_class if p == current else b.remove_css_class)("on")

    def apply_wall(self, path):
        target = self.mode
        self.say("Applying " + ("desktop" if target == "desktop" else "login screen") + " wallpaper…")
        def work():
            if target == "login":
                L.set_sddm_wallpaper(path)
                return 0
            script = os.path.join(L.HYPR, "scripts", "cycle_wall.sh")
            rc, _t = run_rc(script, path, timeout=40)
            if rc != 0:
                return rc
            apply_palette_files(path)
            return 0
        def done(rc):
            if rc == 0:
                if target == "login":
                    self.login_cur = path
                    self.say("Login screen wallpaper updated")
                else:
                    self.desktop_cur = path
                    self.say("Desktop wallpaper and colours updated")
                self.mark()
            else:
                self.say("Wallpaper couldn't be applied")
        bg(work, done)

    def next_wall(self):
        script = os.path.join(L.HYPR, "scripts", "cycle_wall.sh")
        if os.path.exists(script):
            fire(script)
            self.say("Cycling wallpaper…")
            GLib.timeout_add(2500, lambda: (self.on_show(), False)[1])
        else:
            self.say("cycle_wall.sh not found")

    def set_palette(self, name):
        if not L.palette_set(name):
            self.say("Couldn't find the palette line in wallust.toml")
            return
        self.say("Regenerating colours…")
        wall = self.cur or L.current_wallpaper()
        if not wall:
            self.say("Palette saved — pick a wallpaper to apply it")
            return
        bg(lambda: apply_palette_files(wall), lambda _r: (self.say("Colour style applied"), self.on_show()))


class LockPage(Page):
    DATE_FORMATS = [
        ("Weekday, date", "%A, %d %B"),
        ("Weekday", "%A"),
        ("Day, month", "%d %B"),
        ("Short", "%d %b %Y"),
        ("ISO", "%Y-%m-%d"),
    ]

    def build(self):
        self.timer = None
        self.syncing = False
        self.chooser = None
        self.rows = []
        self.switches = {}
        self.date_btns = {}
        self.lookalike = "macos-lock lookalike" in L.read(L.LOCK_CONF)

        self.box.append(sec("Hyprlock config (legacy editor)"))
        warn = label(
            "This editor writes the old Hyprlock card layout. Your current hyprlock.conf is the macos-lock lookalike; "
            "legacy saves are blocked to avoid overwriting it. Use the Session lock section or edit hyprlock.conf directly.",
            "dimtext",
        ) if self.lookalike else label("Edits ~/.config/hypr/hyprlock.conf for the legacy card-style lock.", "dimtext")
        warn.set_wrap(True)
        self.box.append(warn)

        self.box.append(sec("Lock screen wallpaper"))
        self.preview = LockPreview("hyprlock")
        self.box.append(self.preview)
        self.wall_label = label("", "dimtext")
        self.box.append(self.wall_label)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for text, fn in (
            ("Blurred desktop", self.use_blurred),
            ("Use desktop wallpaper", self.use_desktop),
            ("Choose image…", self.choose_wall),
        ):
            b = Gtk.Button(label=text)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, f=fn: f())
            row.append(b)
        self.box.append(row)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Background"))
        self.slider("Blur size", "blur_size", 0, 20)
        self.slider("Blur passes", "blur_passes", 1, 6)
        self.slider("Brightness", "brightness", 0.10, 1.00, 0.01, 2)
        self.slider("Vibrancy", "vibrancy", 0.00, 0.80, 0.01, 2)
        self.slider("Noise", "noise", 0.000, 0.080, 0.005, 3)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Card"))
        self.slider("Width", "card_width", 320, 720)
        self.slider("Height", "card_height", 240, 620)
        self.slider("Opacity", "card_opacity", 0.00, 0.80, 0.01, 2)
        self.slider("Rounding", "card_rounding", 0, 64)
        self.slider("Border", "card_border", 0, 4)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Clock & labels"))
        self.switch("24-hour clock", "clock_24h")
        self.switch("Show seconds", "clock_seconds")
        self.switch("Show date", "show_date")
        self.switch("Show username", "show_user")
        self.slider("Clock size", "clock_size", 48, 150)
        self.slider("Date size", "date_size", 10, 34)

        self.date_flow = Gtk.FlowBox()
        self.date_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.date_flow.set_max_children_per_line(3)
        self.date_flow.set_min_children_per_line(2)
        self.date_flow.set_column_spacing(8)
        self.date_flow.set_row_spacing(8)
        for title, fmt in self.DATE_FORMATS:
            b = Gtk.Button(label=title)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, f=fmt: self.set_date_format(f))
            self.date_flow.append(b)
            self.date_btns[fmt] = b
        self.box.append(self.date_flow)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Password field"))
        self.placeholder = Gtk.Entry()
        self.placeholder.set_placeholder_text("Placeholder text")
        self.placeholder.connect("changed", self.placeholder_changed)
        self.box.append(self.placeholder)
        self.slider("Width", "input_width", 200, 600)
        self.slider("Height", "input_height", 36, 90)
        self.slider("Rounding", "input_rounding", 0, 45)

        reset = Gtk.Button(label="Reset lock screen")
        reset.add_css_class("chip")
        reset.set_halign(Gtk.Align.START)
        reset.set_margin_top(6)
        reset.connect("clicked", lambda _b: self.reset())
        self.box.append(reset)

    def slider(self, title, key, lo, hi, step=None, digits=2):
        if step is None:
            row = SliderRow(self, title, key, lo, hi)
        else:
            row = FloatSliderRow(self, title, key, lo, hi, step, digits)
        self.rows.append(row)
        self.box.append(row.box)

    def switch(self, title, key):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(title, "plain", hexpand=True))
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.connect("state-set", lambda _s, state, k=key: self.flip(k, state))
        row.append(sw)
        self.box.append(row)
        self.switches[key] = sw

    def on_show(self):
        st = L.load_lock_settings()
        self.syncing = True
        for row in self.rows:
            row.set(st.get(row.key, L.LOCK_DEFAULTS.get(row.key, 0)))
        for key, sw in self.switches.items():
            sw.set_active(bool(st.get(key, L.LOCK_DEFAULTS.get(key))))
        self.placeholder.set_text(str(st.get("placeholder", "")))
        self.mark_date(st.get("date_format", L.LOCK_DEFAULTS["date_format"]))
        self.refresh_preview(st)
        self.syncing = False

    def flip(self, key, state):
        if not self.syncing:
            self.queue(key, bool(state))
        return False

    def placeholder_changed(self, _entry):
        if not self.syncing:
            self.queue("placeholder", self.placeholder.get_text())

    def mark_date(self, fmt):
        for key, b in self.date_btns.items():
            (b.add_css_class if key == fmt else b.remove_css_class)("current")

    def set_date_format(self, fmt):
        self.mark_date(fmt)
        self.queue("date_format", fmt)

    def queue(self, key, value):
        if self.syncing:
            return
        st = L.load_lock_settings()
        st[key] = value
        L.save_lock_settings(st)
        self.refresh_preview(st)
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(400, self.apply)
        self.say("Saving lock screen…")

    def apply(self):
        self.timer = None
        try:
            L.apply_lock_settings(L.load_lock_settings())
        except Exception as e:
            self.say(str(e))
            return False
        self.say("Saved — changes appear next time you lock.")
        return False

    def reset(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        L.save_lock_settings(dict(L.LOCK_DEFAULTS))
        self.on_show()
        self.apply()

    def refresh_preview(self, st):
        path = str(st.get("wallpaper", "screenshot"))
        if path == "screenshot":
            src = L.current_wallpaper()
            if src and src.lower().endswith(L.VID):
                self.wall_label.set_text("Blurred desktop (from the current video wallpaper)")
            elif src:
                self.wall_label.set_text("Blurred desktop")
            else:
                self.wall_label.set_text("No desktop wallpaper found")
        else:
            self.wall_label.set_text(os.path.basename(path) or path)
        self.preview.set_state(st)

    def use_blurred(self):
        self.set_wallpaper("screenshot")

    def use_desktop(self):
        path = L.current_wallpaper()
        if not path or not os.path.isfile(path):
            self.say("No current desktop wallpaper was found.")
            return
        if path.lower().endswith(L.VID):
            out = os.path.join(HOME, ".local", "share", "glasswing", "lock-wallpaper.png")
            self.say("Extracting a frame from the video wallpaper…")

            def work():
                os.makedirs(os.path.dirname(out), exist_ok=True)
                rc, _t = run_rc("ffmpeg", "-y", "-ss", "1", "-i", path,
                                "-frames:v", "1", out, timeout=30)
                return rc == 0 and os.path.isfile(out)

            def done(ok):
                if ok:
                    self.set_wallpaper(out)
                else:
                    self.say("Couldn't extract a frame from the video wallpaper.")
            bg(work, done)
            return
        self.set_wallpaper(path)

    def choose_wall(self):
        dialog = Gtk.FileDialog()
        dialog.set_title("Choose lock screen wallpaper")
        filt = Gtk.FileFilter()
        filt.set_name("Images")
        for ext in L.LOCK_IMG:
            filt.add_pattern("*" + ext)
            filt.add_pattern("*" + ext.upper())
        dialog.set_default_filter(filt)
        if os.path.isdir(L.WALLS):
            dialog.set_initial_folder(Gio.File.new_for_path(L.WALLS))
        self.chooser = dialog

        def done(dlg, result):
            self.chooser = None
            try:
                chosen = dlg.open_finish(result)
                self.accept_wall(chosen.get_path() if chosen else "")
            except Exception:
                return

        try:
            dialog.open(getattr(self.owner, "win", None), None, done, None)
        except Exception as e:
            self.say(str(e))

    def accept_wall(self, path):
        if not path or not os.path.isfile(path):
            self.say("That image could not be opened.")
            return
        if not path.lower().endswith(L.LOCK_IMG):
            self.say("Choose a JPG, PNG, WebP, or BMP image.")
            return
        self.set_wallpaper(path)

    def set_wallpaper(self, path):
        self.queue("wallpaper", path)


class LoginPage(Page):
    DATE_FORMATS = [
        ("Weekday, date", "ddd d MMM"),
        ("Weekday, full month", "dddd, MMMM d"),
        ("Short weekday", "ddd MMM d"),
        ("ISO date", "yyyy-MM-dd"),
        ("Day/month/year", "dd/MM/yyyy"),
    ]

    def build(self):
        self.timer = None
        self.pending = {}
        self.syncing = False
        self.chooser = None
        self.rows = []
        self.switches = {}
        self.date_btns = {}

        st = L.read_sddm_settings()
        self.sddm_ready = bool(st.get("theme"))
        self.macos = st.get("theme") == "macos-lock" or os.path.isfile(L.MACOS_LOCK_CONF)

        self.box.append(sec("Login screen"))
        self.theme_label = label("", "plain")
        self.box.append(self.theme_label)
        note = label(
            "Controls the SDDM macos-lock theme. Wallpaper is synced to /var/cache/macos-lock so the greeter can read it.",
            "dimtext",
        )
        note.set_wrap(True)
        self.box.append(note)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_chip = label("", "chip")
        status_row.append(self.status_chip)
        install_btn = Gtk.Button(label="Copy install command")
        install_btn.add_css_class("chip")
        install_btn.connect("clicked", self.copy_install_cmd)
        status_row.append(install_btn)
        self.box.append(status_row)

        self.box.append(sec("Wallpaper"))
        self.preview = LockPreview("sddm")
        self.box.append(self.preview)
        self.wall_label = label("", "dimtext")
        self.box.append(self.wall_label)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for text, fn in (
            ("Use desktop wallpaper", self.use_desktop),
            ("Choose image/video…", self.choose_wall),
            ("Sync now", self.sync_current_cache),
        ):
            b = Gtk.Button(label=text)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, f=fn: f())
            row.append(b)
        self.box.append(row)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Clock & date"))
        self.clock24 = self.switch_row("24-hour clock", self.clock_changed)
        self.clock_seconds = self.switch_row("Show seconds", self.clock_changed)
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(3)
        flow.set_min_children_per_line(2)
        flow.set_column_spacing(8)
        flow.set_row_spacing(8)
        for title, fmt in self.DATE_FORMATS:
            b = Gtk.Button(label=title)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, f=fmt: self.set_date_format(f))
            flow.append(b)
            self.date_btns[fmt] = b
        self.box.append(flow)
        self.slider("Clock size", "clockSize", 120, 360)
        self.slider("Clock weight", "clockWeight", 400, 800)
        self.slider("Clock stretch", "clockStretch", 0.90, 1.10, 0.01, 2)
        self.text_entry("Clock font family", "clockFont", "Nunito")

        self.box.append(Gtk.Separator())
        self.box.append(sec("Background"))
        self.slider("Blur", "backgroundBlur", 0, 64)
        self.slider("Dim", "backgroundDim", 0.0, 0.50, 0.01, 2)
        self.switch("Allow video wallpapers", "videoEnabled")
        self.slider("Live wallpaper poll (ms)", "liveWallpaperPollMs", 0, 10000)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Widgets"))
        self.switch("Show widgets", "widgetsEnabled")
        self.switch("Show calendar", "calendarEnabled")
        self.switch("Show rings (BAT/RAM/CPU/BRT)", "ringsEnabled")
        self.slider("Widget scale", "widgetScale", 0.8, 2.0, 0.05, 2)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Weather"))
        self.switch("Show weather", "weatherEnabled")
        self.text_entry("City label", "weatherCity", "Karuri")
        self.text_entry("Latitude", "weatherLat", "-1.11")
        self.text_entry("Longitude", "weatherLon", "36.84")

        self.box.append(Gtk.Separator())
        self.box.append(sec("Session lock"))
        self.lock_mode_label = label("", "dimtext")
        self.lock_mode_label.set_wrap(True)
        self.box.append(self.lock_mode_label)
        hint = label("Use the Session lock tab for test buttons, wiring, and recovery notes.", "dimtext")
        hint.set_wrap(True)
        self.box.append(hint)

    def slider(self, title, key, lo, hi, step=None, digits=2):
        if step is None:
            row = SliderRow(self, title, key, lo, hi)
        else:
            row = FloatSliderRow(self, title, key, lo, hi, step, digits)
        self.rows.append(row)
        self.box.append(row.box)

    def switch(self, title, key):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(title, "plain", hexpand=True))
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.connect("state-set", lambda _s, state, k=key: self.flip(k, state))
        row.append(sw)
        self.box.append(row)
        self.switches[key] = sw

    def switch_row(self, title, callback):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(title, "plain", hexpand=True))
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.connect("state-set", lambda _s, _state: callback())
        row.append(sw)
        self.box.append(row)
        return sw

    def text_entry(self, title, key, placeholder=""):
        self.box.append(label(title, "dimtext"))
        entry = Gtk.Entry()
        entry.set_placeholder_text(placeholder)
        entry.connect("changed", lambda e, k=key: self.text_changed(k, e.get_text()))
        self.box.append(entry)
        setattr(self, f"entry_{key}", entry)

    def on_show(self):
        st_sddm = L.read_sddm_settings()
        st = L.read_macos_lock_settings()
        mode = L.read_lock_mode()
        self.syncing = True
        theme_name = st_sddm.get("theme") or "unknown"
        self.theme_label.set_text(f"SDDM theme: {theme_name}  •  config: {os.path.basename(st.get('path',''))}")
        status = L.macos_lock_theme_status()
        bits = []
        bits.append("cache ok" if status.get("cache_exists") else "cache missing")
        bits.append(status.get("cache_kind") or "no kind")
        bits.append("QS lock ready" if status.get("qs_lock_exists") else "QS lock missing")
        self.status_chip.set_text(" · ".join(bits))
        self.lock_mode_label.set_text(
            f"hypridle lock_cmd: {mode.get('lock_cmd') or 'unset'}\n"
            f"XF86ScreenSaver bind: {mode.get('bind_lock') or 'unset'}"
        )

        for row in self.rows:
            row.set(st.get(row.key, 0))
        for key, sw in self.switches.items():
            sw.set_active(bool(st.get(key, False)))
        self.clock24.set_active("H" in str(st.get("clockFormat", "h:mm")))
        self.clock_seconds.set_active("s" in str(st.get("clockFormat", "h:mm")))
        self.mark_date(st.get("dateFormat", "ddd d MMM"))
        for key in ("clockFont", "weatherCity", "weatherLat", "weatherLon"):
            e = getattr(self, f"entry_{key}", None)
            if e:
                e.set_text(str(st.get(key, "")))
        self.refresh_preview(st_sddm, st)
        self.syncing = False

    def text_changed(self, key, value):
        if self.syncing:
            return
        self.queue(key, value.strip())

    def flip(self, key, state):
        if not self.syncing:
            self.queue(key, bool(state))
        return False

    def clock_changed(self):
        if self.syncing:
            return False
        fmt = "HH:mm" if self.clock24.get_active() else "h:mm"
        if self.clock_seconds.get_active():
            fmt += ":ss"
        self.queue("clockFormat", fmt)
        return False

    def mark_date(self, fmt):
        for key, b in self.date_btns.items():
            (b.add_css_class if key == fmt else b.remove_css_class)("current")

    def set_date_format(self, fmt):
        self.mark_date(fmt)
        self.queue("dateFormat", fmt)

    def queue(self, key, value):
        if self.syncing:
            return
        self.pending[key] = value
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(450, self.apply)
        self.say("Saving login screen…")

    def apply(self):
        self.timer = None
        updates, self.pending = self.pending, {}
        if not updates:
            return False
        try:
            L.save_macos_lock_settings(updates)
        except Exception as e:
            self.say(str(e))
            return False
        self.say("Saved to theme.conf. SDDM picks it up next login; live cache changes poll automatically.")
        self.on_show()
        return False

    def refresh_preview(self, st_sddm, st_lock):
        path = str(st_sddm.get("wallpaper", "") or "")
        if not path or not os.path.isfile(path):
            self.wall_label.set_text("No login wallpaper cache found")
        else:
            kind = st_sddm.get("wallpaper_kind", "image")
            self.wall_label.set_text(f"{os.path.basename(path)} ({kind})  •  {L.MACOS_LOCK_CACHE}")
        preview_state = dict(st_sddm)
        preview_state["blur"] = st_lock.get("backgroundBlur", 24)
        preview_state["dim"] = st_lock.get("backgroundDim", 0.12)
        preview_state["clock_format"] = st_lock.get("clockFormat", preview_state.get("clock_format", "h:mm"))
        preview_state["date_format"] = st_lock.get("dateFormat", preview_state.get("date_format", "ddd d MMM"))
        preview_state["widgetsEnabled"] = st_lock.get("widgetsEnabled", True)
        preview_state["calendarEnabled"] = st_lock.get("calendarEnabled", True)
        preview_state["ringsEnabled"] = st_lock.get("ringsEnabled", True)
        preview_state["weatherEnabled"] = st_lock.get("weatherEnabled", True)
        self.preview.set_state(preview_state)

    def use_desktop(self):
        path = L.current_wallpaper()
        if not path or not os.path.isfile(path):
            self.say("No current desktop wallpaper was found.")
            return
        self.set_wallpaper(path)

    def choose_wall(self):
        dialog = Gtk.FileDialog()
        dialog.set_title("Choose login screen wallpaper")
        filt = Gtk.FileFilter()
        filt.set_name("Images and videos")
        for ext in L.IMG + L.VID:
            filt.add_pattern("*" + ext)
            filt.add_pattern("*" + ext.upper())
        dialog.set_default_filter(filt)
        if os.path.isdir(L.WALLS):
            dialog.set_initial_folder(Gio.File.new_for_path(L.WALLS))
        self.chooser = dialog

        def done(dlg, result):
            self.chooser = None
            try:
                chosen = dlg.open_finish(result)
                self.accept_wall(chosen.get_path() if chosen else "")
            except Exception:
                return
        try:
            dialog.open(getattr(self.owner, "win", None), None, done, None)
        except Exception as e:
            self.say(str(e))

    def accept_wall(self, path):
        if not path or not os.path.isfile(path):
            self.say("That file could not be opened.")
            return
        if not path.lower().endswith(L.IMG + L.VID):
            self.say("Choose an image or video file.")
            return
        self.set_wallpaper(path)

    def set_wallpaper(self, path):
        self.say("Syncing login wallpaper to /var/cache/macos-lock…")
        st = L.read_macos_lock_settings()

        def work():
            try:
                return L.sync_macos_lock_wallpaper(path, video_enabled=st.get("videoEnabled", True))
            except Exception as e:
                return {"ok": False, "error": str(e)}

        def done(res):
            if res.get("ok"):
                self.say(f"Synced {res.get('kind','image')} wallpaper to macos-lock cache.")
                self.on_show()
                return
            if res.get("command"):
                try:
                    subprocess.run(["wl-copy"], input=res["command"].encode(), check=False)
                    self.say("Need sudo to write /var/cache/macos-lock. Command copied to clipboard.")
                except Exception:
                    self.say("Need sudo to write /var/cache/macos-lock. See terminal/log for command.")
                print(res["command"])
                return
            self.say(res.get("error", "Could not sync wallpaper."))
        bg(work, done)

    def sync_current_cache(self):
        # Re-sync desktop wallpaper as a convenience
        self.use_desktop()

    def copy_install_cmd(self, _btn=None):
        cmd = L.macos_lock_install_cmd()
        try:
            subprocess.run(["wl-copy"], input=cmd.encode(), check=False)
            self.say("Install command copied to clipboard.")
        except Exception:
            self.say(cmd)


class SessionLockPage(Page):
    """Hyprlock / Quickshell lock-session status and actions."""

    def build(self):
        self.box.append(label("Lock screen", "title"))
        intro = label("Hyprland session lock status. hyprlock lookalike is active; Quickshell lockscreen is opt-in and should be tested before binding.", "dimtext")
        intro.set_wrap(True)
        self.box.append(intro)

        self.status_cards = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.card_active = self._status_card("󰌾", "Active lock", "…")
        self.card_qs = self._status_card("󰘔", "Quickshell", "…")
        self.card_hl = self._status_card("󰒓", "Hyprlock", "…")
        for c in (self.card_active, self.card_qs, self.card_hl):
            self.status_cards.append(c)
        self.box.append(self.status_cards)

        self.box.append(sec("Actions"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for text, fn in (
            ("Test Quickshell lock", self.test_qs),
            ("Test hyprlock", self.test_hyprlock),
            ("Open hyprlock.conf", self.open_hyprlock),
            ("Open hypridle.conf", self.open_hypridle),
        ):
            b = Gtk.Button(label=text)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, f=fn: f())
            row.append(b)
        self.box.append(row)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Current wiring"))
        self.wiring = label("", "dimtext")
        self.wiring.set_wrap(True)
        self.box.append(self.wiring)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Safety / recovery"))
        notes = label(
            "Quickshell lock is not bound by default. Test on a live session only after you have a TTY ready.\n"
            "Recovery: Ctrl+Alt+F2 → login → pkill -f 'qs -c lockscreen' or pkill hyprlock.\n"
            "Debug auto-unlock: env LOCK_DEBUG=1 qs -c lockscreen (20s).",
            "dimtext",
        )
        notes.set_wrap(True)
        self.box.append(notes)

    def _status_card(self, icon, title, value):
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        frame.add_css_class("card")
        frame.set_hexpand(True)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        top.append(label(icon, "dimtext"))
        top.append(label(title, "dimtext", hexpand=True))
        frame.append(top)
        v = label(value, "plain")
        v.set_wrap(True)
        frame.append(v)
        frame._value = v
        return frame

    def on_show(self):
        mode = L.read_lock_mode()
        hl = L.read_hyprlock_summary()
        active = "Quickshell" if mode.get("uses_qs") else ("hyprlock" if mode.get("uses_hyprlock") else "unknown")
        self.card_active._value.set_text(active)
        self.card_qs._value.set_text("ready" if os.path.isfile(os.path.join(L.QS_LOCK_DIR, "shell.qml")) else "missing")
        self.card_hl._value.set_text("lookalike" if "macos-lock" in L.read(L.LOCK_CONF) else ("present" if hl.get("exists") else "missing"))
        self.wiring.set_text(
            f"hypridle lock_cmd: {mode.get('lock_cmd') or 'unset'}\n"
            f"XF86ScreenSaver bind: {mode.get('bind_lock') or 'unset'}\n"
            f"hyprlock font: {hl.get('font') or 'unknown'}  clock: {hl.get('clock_size') or '?'}\n"
            f"background: {hl.get('bg_cmd') or 'static/screenshot'}\n"
            f"macos-lock scripts: {'ok' if hl.get('bg_script') else 'missing'}  weather: {'ok' if hl.get('weather') else 'missing'}"
        )

    def test_qs(self):
        fire("sh", "-c", "pgrep -f 'qs -c lockscreen' >/dev/null || qs -c lockscreen")
        self.say("Launched Quickshell lock (if not already running).")

    def test_hyprlock(self):
        fire("sh", "-c", "pidof hyprlock >/dev/null || hyprlock")
        self.say("Launched hyprlock.")

    def open_hyprlock(self):
        fire(KITTY, "--", "sh", "-c", f"${{EDITOR:-nano}} {L.sh_quote(L.LOCK_CONF)}; echo; read -p 'Press enter to close'")

    def open_hypridle(self):
        fire(KITTY, "--", "sh", "-c", f"${{EDITOR:-nano}} {L.sh_quote(L.HYPRIDLE_CONF)}; echo; read -p 'Press enter to close'")


class LoginLockPage(Page):
    """Navigable hub for login screen and lock screen settings."""

    TABS = [
        ("󰍂", "Login screen", LoginPage),
        ("󰌾", "Session lock", SessionLockPage),
        ("󰒓", "Hyprlock legacy", LockPage),
    ]

    def build(self):
        self.current = self.TABS[0][1]
        self.pages = {}
        self.tab_btns = {}

        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        head.append(label("Login & Lock Screen", "title"))
        sub = label("Manage your SDDM macos-lock login screen, live wallpaper cache, Hyprland session lock, and Quickshell lock.", "dimtext")
        sub.set_wrap(True)
        head.append(sub)
        self.box.append(head)

        # Quick status cards
        self.overview = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.ov_login = self._ov_card("󰍂", "Login screen", "…")
        self.ov_lock = self._ov_card("󰌾", "Session lock", "…")
        self.ov_cache = self._ov_card("󰋩", "Wallpaper cache", "…")
        for c in (self.ov_login, self.ov_lock, self.ov_cache):
            self.overview.append(c)
        self.box.append(self.overview)

        tabs = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tabs.set_margin_top(4)
        tabs.set_margin_bottom(6)
        for icon, title, _cls in self.TABS:
            b = Gtk.Button(label=f"{icon} {title}")
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, t=title: self.show_tab(t))
            tabs.append(b)
            self.tab_btns[title] = b
        self.box.append(tabs)

        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(150)
        for _icon, title, cls in self.TABS:
            page = cls(self.owner)
            page.say = self.say
            page.status.set_visible(False)
            self.pages[title] = page
            sc = Gtk.ScrolledWindow()
            sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            sc.set_min_content_height(300)
            sc.set_child(page.box)
            self.stack.add_named(sc, title)
        self.box.append(self.stack)
        self.show_tab(self.current, show=False)

    def _ov_card(self, icon, title, value):
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        frame.add_css_class("card")
        frame.set_hexpand(True)
        frame.set_margin_top(2)
        frame.set_margin_bottom(2)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        top.append(label(icon, "dimtext"))
        top.append(label(title, "dimtext", hexpand=True))
        frame.append(top)
        v = label(value, "plain")
        v.set_wrap(True)
        frame.append(v)
        frame._value = v
        return frame

    def show_tab(self, title, show=True):
        self.current = title
        self.stack.set_visible_child_name(title)
        for t, b in self.tab_btns.items():
            (b.add_css_class if t == title else b.remove_css_class)("current")
        if show and title in self.pages:
            self.pages[title].on_show()

    def refresh_overview(self):
        try:
            st = L.read_macos_lock_settings()
            mode = L.read_lock_mode()
            kind = st.get("cache_kind") or "missing"
            self.ov_login._value.set_text(f"{os.path.basename(st.get('path','theme.conf'))} · {st.get('clockFormat','h:mm')}")
            lock = "Quickshell" if mode.get("uses_qs") else ("hyprlock" if mode.get("uses_hyprlock") else "unknown")
            self.ov_lock._value.set_text(lock)
            self.ov_cache._value.set_text(kind)
        except Exception:
            pass

    def on_show(self):
        self.refresh_overview()
        self.show_tab(self.current, show=True)


class LinksPage(Page):
    LINKS = [
        ("󰖩", "Wi-Fi & networks", "nm-connection-editor", "networkmanager"),
        ("󰂯", "Bluetooth devices", "blueman-manager", "blueman"),
        ("󰕾", "Sound & audio", "pavucontrol", "pavucontrol"),
        ("󰍹", "Display & monitors", "hyprmod", "hyprmod"),
        ("󰃟", "GTK theme & cursor", "nwg-look", "nwg-look"),
        ("󰒓", "Hyprland (advanced)", "hyprmod", "hyprmod"),
    ]

    def build(self):
        self.box.append(sec("Open settings for"))
        for icon, title, cmd, pkg in self.LINKS:
            have = shutil.which(cmd) is not None
            hint = "" if have else f"yay -S {pkg}"
            btn = item(icon, title, hint, False, (lambda c=cmd: (fire(c), self.owner.hide())) if have else None)
            if not have:
                btn.set_sensitive(False)
            self.box.append(btn)
        self.box.append(Gtk.Separator())
        self.box.append(sec("Displays"))
        self.mon = label("Loading…", "dimtext")
        self.box.append(self.mon)

    def on_show(self):
        def fetch():
            try:
                return L.monitors_summary(json.loads(run("hyprctl", "monitors", "-j")))
            except Exception:
                return []

        bg(fetch, lambda m: self.mon.set_text("\n".join(m) or "No display info"))


class KeybindsPage(Page):
    def build(self):
        self.rows = []
        self.box.append(sec("Keybinds"))
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Search keys or actions")
        self.entry.connect("changed", lambda _e: self.render())
        self.box.append(self.entry)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.box.append(self.list)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        edit = Gtk.Button(label="Edit binds.lua")
        edit.add_css_class("chip")
        edit.connect("clicked", lambda _b: self.edit())
        rel = Gtk.Button(label="Reload Hyprland")
        rel.add_css_class("chip")
        rel.connect("clicked", lambda _b: (fire("hyprctl", "reload"), self.say("Reloaded")))
        row.append(edit)
        row.append(rel)
        self.box.append(row)

    def path(self):
        return os.path.join(L.HYPR, "components", "binds.lua")

    def on_show(self):
        self.entry.set_text("")
        bg(lambda: L.parse_binds(L.read(self.path())), self.set_rows)

    def set_rows(self, rows):
        self.rows = rows
        self.render()

    def render(self):
        clear(self.list)
        q = self.entry.get_text().strip().lower()
        shown = [r for r in self.rows if q in (r[0] + " " + r[1]).lower()][:60]
        if not shown:
            self.list.append(label("No keybinds found", "dimtext"))
            return
        for keys, act in shown:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            k = label(keys, "plain")
            k.set_size_request(190, -1)
            a = label(act, "dimtext", hexpand=True)
            a.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(k)
            row.append(a)
            self.list.append(row)

    def edit(self):
        fire(KITTY, "-e", "micro", self.path())
        self.owner.hide()


class StartupPage(Page):
    def build(self):
        self.box.append(sec("Runs at login"))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.box.append(self.list)
        self.box.append(label("Changes apply the next time you log in.", "dimtext"))

    def path(self):
        return os.path.join(L.HYPR, "components", "autostart.lua")

    def on_show(self):
        bg(lambda: L.parse_autostart(L.read(self.path())), self.render)

    def render(self, items):
        clear(self.list)
        if not items:
            self.list.append(label("No simple autostart entries found", "dimtext"))
            return
        for it in items:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            name = label(it["text"], "plain", hexpand=True)
            name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(it["enabled"])
            if it["protected"]:
                sw.set_sensitive(False)
                name.set_text(it["text"] + "  (needed by the popups)")
            sw.connect("state-set", lambda _s, state, i=it["idx"]: self.toggle(i, state))
            row.append(name)
            row.append(sw)
            self.list.append(row)

    def toggle(self, idx, state):
        p = self.path()
        L.backup_once(p)
        L.write_atomic(p, L.set_autostart(L.read(p), idx, state))
        self.say("Saved — takes effect next login")
        return False


class AppUninstallerPage(Page):
    def build(self):
        self.box.append(sec("App Uninstaller"))

        # Search entry
        self.search_entry = Gtk.Entry()
        self.search_entry.set_placeholder_text("Search installed packages...")
        self.search_entry.connect("changed", self.on_search_changed)
        self.search_entry.connect("activate", self.on_search_activate)
        self.box.append(self.search_entry)

        # Status label
        self.status_label = label("", "dimtext")
        self.box.append(self.status_label)

        # Results list
        self.results_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_max_content_height(420)
        scrolled.set_child(self.results_list)
        self.box.append(scrolled)

        # Action buttons
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        refresh = Gtk.Button(label="Refresh installed list")
        refresh.add_css_class("chip")
        refresh.connect("clicked", self.refresh_packages)
        btn_row.append(refresh)

        orphan = Gtk.Button(label="Remove orphans")
        orphan.add_css_class("chip")
        orphan.connect("clicked", self.remove_orphans)
        btn_row.append(orphan)

        self.box.append(btn_row)

        # State
        self.packages = []  # list of dicts: {name, size, description}
        self.search_timer = None
        self.removing = set()

    def on_show(self):
        self.search_entry.set_text("")
        self.refresh_packages()

    def refresh_packages(self, _btn=None):
        self.say("Fetching installed packages...")

        def work():
            # Get explicitly installed packages with sizes
            out = run("pacman", "-Qqe", timeout=30)
            pkgs = [line.strip() for line in out.splitlines() if line.strip()]

            # Get size info for each package
            detailed = []
            for pkg in pkgs:
                try:
                    # Get package info including size
                    info_out = run("pacman", "-Qi", pkg, timeout=10)
                    size = "?"
                    desc = ""
                    for line in info_out.splitlines():
                        if line.startswith("Installed Size"):
                            size = line.split(":", 1)[1].strip()
                        elif line.startswith("Description"):
                            desc = line.split(":", 1)[1].strip()
                    detailed.append({"name": pkg, "size": size, "desc": desc})
                except Exception:
                    detailed.append({"name": pkg, "size": "?", "desc": ""})
            return detailed

        def done(result):
            if isinstance(result, list):
                self.packages = result
                self.say(f"Found {len(self.packages)} installed packages")
                self.render_results()
            else:
                self.say("Failed to fetch packages")

        bg(work, done)

    def on_search_changed(self, entry):
        if self.search_timer:
            GLib.source_remove(self.search_timer)
            self.search_timer = None
        self.search_timer = GLib.timeout_add(200, self._render_later)

    def _render_later(self):
        self.search_timer = None
        self.render_results()
        return False

    def on_search_activate(self, entry):
        self.render_results()

    def render_results(self):
        clear(self.results_list)
        query = self.search_entry.get_text().strip().lower()

        if not query:
            self.results_list.append(label("Type to search installed packages...", "dimtext"))
            return

        # Filter packages
        matches = [p for p in self.packages if query in p["name"].lower()][:50]

        if not matches:
            self.results_list.append(label(f"No installed packages matching '{query}'", "dimtext"))
            return

        for pkg in matches:
            is_removing = pkg["name"] in self.removing

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.set_margin_top(4)
            row.set_margin_bottom(4)

            # Package info
            info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info_box.set_hexpand(True)

            name_label = label(pkg["name"], "plain", hexpand=True)
            name_label.set_ellipsize(Pango.EllipsizeMode.END)
            info_box.append(name_label)

            details = []
            if pkg["size"] != "?":
                details.append(f"Size: {pkg['size']}")
            if pkg["desc"]:
                details.append(pkg["desc"][:80])
            if details:
                detail_label = label(" · ".join(details), "dimtext", hexpand=True)
                detail_label.set_ellipsize(Pango.EllipsizeMode.END)
                info_box.append(detail_label)

            row.append(info_box)

            # Action
            if is_removing:
                badge = label("Removing...", "sec")
                badge.add_css_class("chip")
                row.append(badge)
            else:
                remove = Gtk.Button(label="Remove")
                remove.add_css_class("chip")
                remove.connect("clicked", lambda _b, p=pkg["name"]: self.remove_package(p))
                row.append(remove)

            self.results_list.append(row)

    def remove_package(self, pkg):
        self.removing.add(pkg)
        self.say(f"Waiting for authentication to remove {pkg}...")
        self.render_results()

        def work():
            # pkexec can show the desktop password dialog. yay/sudo cannot prompt
            # from this GTK popup because it has no controlling terminal.
            rc, out = run_rc(
                "pkexec", "/usr/bin/pacman", "-Rns", "--noconfirm", pkg, timeout=180
            )
            return rc, out, pkg

        def done(result):
            rc, out, pkg = result
            self.removing.discard(pkg)
            if rc == 0:
                self.say(f"Removed {pkg}")
                self.refresh_packages()
            else:
                lines = out.strip().splitlines()
                msg = lines[-1][:120] if lines else "unknown error"
                self.say(f"Failed to remove {pkg}: {msg}")
                self.render_results()

        bg(work, done)

    def remove_orphans(self, _btn=None):
        self.say("Removing orphaned packages...")

        def work():
            # Get orphans first
            out = run("pacman", "-Qtdq", timeout=30)
            orphans = [line.strip() for line in out.splitlines() if line.strip()]
            if not orphans:
                return 0, "No orphaned packages found"
            # Remove them through the desktop authentication agent.
            rc, out = run_rc(
                "pkexec", "/usr/bin/pacman", "-Rns", "--noconfirm", *orphans, timeout=300
            )
            return rc, out

        def done(result):
            rc, out = result
            if rc == 0:
                self.say("Orphans removed")
                self.refresh_packages()
            else:
                if "No orphaned" in out:
                    self.say("No orphaned packages")
                else:
                    lines = out.strip().splitlines()
                    msg = lines[-1][:120] if lines else "unknown error"
                    self.say(f"Failed: {msg}")

        bg(work, done)


# ---------------------------------------------------------------- window
class ShellPage(Page):
    def build(self):
        self.syncing = False
        self.sw = {}
        self.box.append(sec("Shell"))
        cfg = SC.load()
        for key, title in (("dock", "Dock"), ("bar", "Top bar")):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.append(label(title, "plain", hexpand=True))
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(bool(cfg[key].get("enabled", True)))
            sw.connect("state-set", lambda _s, state, k=key: self.toggle(k, state))
            row.append(sw)
            self.box.append(row)
            self.sw[key] = sw
        self.box.append(label("Changes apply right away and are remembered.", "dimtext"))

        popup = os.path.join(os.path.dirname(os.path.abspath(__file__)), "popup.sh")
        self.reload_cmd = "pkill -f '[g]lassd.py'; {} daemon; hyprctl reload".format(popup)
        reload_btn = Gtk.Button(label="Reload shell")
        reload_btn.add_css_class("chip")
        reload_btn.set_halign(Gtk.Align.START)
        reload_btn.set_tooltip_text(self.reload_cmd)
        reload_btn.connect("clicked", self.reload_shell)
        self.box.append(reload_btn)

    def reload_shell(self, _button):
        try:
            env = dict(os.environ)
            env.pop("LD_PRELOAD", None)
            env.pop("VIRTUAL_ENV", None)
            subprocess.Popen(["sh", "-c", self.reload_cmd], env=env,
                             start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.say("Reloading shell…")
        except Exception as e:
            self.say(str(e))
        return False

    def on_show(self):
        cfg = SC.load()
        self.syncing = True
        for key, sw in self.sw.items():
            sw.set_active(bool(cfg[key].get("enabled", True)))
        self.syncing = False

    def toggle(self, key, state):
        if self.syncing:
            return False
        cfg = SC.load()
        cfg[key]["enabled"] = bool(state)
        SC.save(cfg)
        self.owner.app.set_shell(key, bool(state))
        self.say({"dock": "Dock", "bar": "Top bar"}[key] + (" on" if state else " off"))
        return False


class SystemPage(Page):
    INTERVAL = 2

    def build(self):
        self.timer = None
        self.busy = False
        self.syncing = False
        try:
            ram_color = accent.compute()
        except Exception:
            ram_color = (168, 184, 230)

        self.box.append(sec("Settings window"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label("Always on", "plain", hexpand=True))
        self.always = Gtk.Switch()
        self.always.set_valign(Gtk.Align.CENTER)
        self.syncing = True
        self.always.set_active(bool(getattr(self.owner, "always_on", False)))
        self.syncing = False
        self.always.connect("state-set", self.always_changed)
        row.append(self.always)
        self.box.append(row)
        self.always_hint = label(
            "Keeps Settings open and blocks the lock screen while enabled.", "dimtext")
        self.always_hint.set_wrap(True)
        self.box.append(self.always_hint)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Memory"))
        self.ram = StatGraph("RAM", ram_color)
        self.box.append(self.ram)
        self.swap = label("", "dimtext")
        self.box.append(self.swap)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Storage"))
        home_name = os.path.basename(L.HOME) or L.HOME
        self.disk = StatGraph(f"Disk · {home_name}", (159, 216, 192))
        self.box.append(self.disk)
        self.disk_extra = label("", "dimtext")
        self.box.append(self.disk_extra)

        self.box.append(Gtk.Separator())
        self.box.append(sec("At a glance"))
        self.glance = label("", "dimtext")
        self.glance.set_wrap(True)
        self.box.append(self.glance)

        refresh = Gtk.Button(label="Refresh now")
        refresh.add_css_class("chip")
        refresh.set_halign(Gtk.Align.START)
        refresh.connect("clicked", lambda _b: self.refresh())
        self.box.append(refresh)

    def always_changed(self, _sw, state):
        if self.syncing:
            return False
        on = bool(state)
        try:
            settings = L.load_settings()
            settings["settings_always_on"] = on
            L.save_settings(settings)
            setter = getattr(self.owner, "set_always_on", None)
            if setter:
                setter(on)
            self.always_hint.set_text(
                "Settings stays open; automatic and manual locking are blocked." if on
                else "Keeps Settings open and blocks the lock screen while enabled.")
            self.say("Always on" if on else "Always on off")
        except Exception as e:
            self.say(str(e))
            return False
        return False

    def on_show(self):
        self.syncing = True
        self.always.set_active(bool(getattr(self.owner, "always_on", False)))
        self.syncing = False
        self.refresh()
        if self.timer is None:
            self.timer = GLib.timeout_add_seconds(self.INTERVAL, self.tick)

    def tick(self):
        if not self.owner.visible():
            self.timer = None
            return False
        self.refresh()
        return True

    def refresh(self):
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                return L.system_snapshot()
            except Exception:
                return None

        bg(work, self.apply)

    def apply(self, snap):
        self.busy = False
        if not snap:
            self.say("Couldn't read system stats")
            return

        ram = snap["ram"]
        swap = snap["swap"]
        disk = snap["disk"]
        self.ram.update(
            ram["fraction"],
            f"{L.human_size(ram['used'])} of {L.human_size(ram['total'])} used · "
            f"{L.human_size(ram['available'])} available",
        )
        if swap["total"]:
            self.swap.set_text(
                f"Swap: {L.human_size(swap['used'])} of {L.human_size(swap['total'])} used"
            )
        else:
            self.swap.set_text("Swap: disabled")
        self.disk.update(
            disk["fraction"],
            f"{L.human_size(disk['used'])} of {L.human_size(disk['total'])} used · "
            f"{L.human_size(disk['free'])} free",
        )
        self.disk_extra.set_text(f"Mount: {disk['path']}")

        temp = f" · {snap['temp']:.0f}°C" if snap.get("temp") else ""
        self.glance.set_text(
            f"Load {snap['load']:.2f} / {snap['cores']} cores · "
            f"Uptime {L.human_duration(snap['uptime'])} · "
            f"{snap['processes']} processes{temp}"
        )


class LauncherPage(Page):
    def build(self):
        self.apps = []
        self.hidden = set()
        self.busy = False
        self.syncing = False

        self.box.append(sec("Launcher apps"))
        note = label("Turn an app off to hide it from the launcher (Super + D).", "dimtext")
        note.set_wrap(True)
        self.box.append(note)

        self.search = Gtk.Entry()
        self.search.set_placeholder_text("Search apps")
        self.search.connect("changed", lambda _e: self.render())
        self.box.append(self.search)

        self.summary = label("", "dimtext")
        self.box.append(self.summary)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.box.append(self.list)

    def on_show(self):
        self.refresh()

    def refresh(self):
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                hidden = L.hidden_app_ids()
                return L.launcher_apps(hidden), hidden
            except Exception:
                return [], set()

        bg(work, self.loaded)

    def loaded(self, data):
        self.busy = False
        self.apps, self.hidden = data
        self.render()

    @staticmethod
    def app_image(icon_name):
        if icon_name and os.path.isabs(icon_name) and os.path.isfile(icon_name):
            icon = Gio.FileIcon.new(Gio.File.new_for_path(icon_name))
            return Gtk.Image.new_from_gicon(icon)
        return Gtk.Image.new_from_icon_name(icon_name or "application-x-executable")

    def render(self):
        clear(self.list)
        query = self.search.get_text().strip().lower()
        shown = [app for app in self.apps if query in app["name"].lower()]
        total = len(self.apps)
        self.summary.set_text(f"{total - len(self.hidden)} shown · {len(self.hidden)} hidden")

        if not shown:
            self.list.append(label("No apps match that search", "dimtext"))
            return

        for app in shown:
            app_id = app["id"]
            visible = app_id not in self.hidden
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            img = self.app_image(app["icon"])
            img.set_size_request(24, 24)
            row.append(img)

            name = label(app["name"], "plain", hexpand=True)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            self._dim(name, not visible)
            row.append(name)

            if app["comment"]:
                comment = label(app["comment"], "dimtext")
                comment.set_ellipsize(Pango.EllipsizeMode.END)
                comment.set_max_width_chars(24)
                row.append(comment)

            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            self.syncing = True
            sw.set_active(visible)
            self.syncing = False
            sw.connect("state-set",
                       lambda _s, state, i=app_id, s=sw, n=name: self.toggle(i, state, s, n))
            row.append(sw)
            self.list.append(row)

    @staticmethod
    def _dim(name, hidden):
        (name.add_css_class if hidden else name.remove_css_class)("dimtext")

    def toggle(self, app_id, visible, switch, name):
        if self.syncing:
            return False
        try:
            if visible:
                L.unhide_app(app_id)
                self.say(f"Showing {name.get_text()}")
            else:
                L.hide_app(app_id)
                self.say(f"Hidden {name.get_text()} from the launcher")
        except Exception as e:
            self.syncing = True
            switch.set_active(not visible)
            self.syncing = False
            self.say(str(e))
            return False

        self.hidden = L.hidden_app_ids()
        self._dim(name, not visible)
        self.summary.set_text(f"{len(self.apps) - len(self.hidden)} shown · {len(self.hidden)} hidden")
        bg(lambda: run("update-desktop-database", L.USER_APPLICATIONS, timeout=15))
        return False


# ---------------------------------------------------------------- personalization
class PersonalizationPage(Page):
    """Launcher appearance plus the desktop-widget master switch."""

    def __init__(self, owner):
        self.syncing = False
        self.theme_btns = {}
        super().__init__(owner)

    def build(self):
        self.box.append(sec("App Launcher"))
        self.box.append(label("Background", "dimtext"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for mode in theme.MODES:
            btn = Gtk.Button(label=mode.capitalize())
            btn.add_css_class("chip")
            btn.connect("clicked", lambda _b, m=mode: self.set_background(m))
            row.append(btn)
            self.theme_btns[mode] = btn
        self.box.append(row)

        self.box.append(Gtk.Separator())
        self.box.append(sec("Widgets"))
        master_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        master_row.append(label("Desktop widgets", "plain", hexpand=True))
        self.master = Gtk.Switch()
        self.master.set_valign(Gtk.Align.CENTER)
        self.master.connect("state-set", self.toggle_master)
        master_row.append(self.master)
        self.box.append(master_row)
        note = label("Turn the desktop widgets on or off.", "dimtext")
        note.set_wrap(True)
        self.box.append(note)
        cfg = SC.load()["widgets"]
        self.syncing = True
        self.master.set_active(bool(cfg.get("enabled", True)))
        self.syncing = False

    def on_show(self):
        self.syncing = True
        full = SC.load()
        mode = theme.normalise(full["launcher"].get("background"))
        for key, btn in self.theme_btns.items():
            (btn.add_css_class if key == mode else btn.remove_css_class)("current")
        self.master.set_active(bool(full["widgets"].get("enabled", True)))
        self.syncing = False

    def set_background(self, mode):
        if self.syncing:
            return
        try:
            full = SC.load()
            full["launcher"]["background"] = mode
            SC.save(full)
            self.owner.app.set_theme(mode)
            for key, btn in self.theme_btns.items():
                (btn.add_css_class if key == mode else btn.remove_css_class)("current")
            self.say(f"Launcher background: {mode.capitalize()}")
        except Exception as e:
            self.say(str(e))

    def toggle_master(self, _sw, state):
        if self.syncing:
            return False
        try:
            full = SC.load()
            full["widgets"]["enabled"] = bool(state)
            SC.save(full)
            self.owner.app.set_shell("widgets", bool(state))
            self.say("Desktop widgets " + ("on" if state else "off"))
        except Exception as e:
            self.say(str(e))
        return False


class AppearancePage(CombinedPage):
    """Everything visual, from the wallpaper to the launcher."""

    def __init__(self, owner):
        super().__init__(owner, [
            ("Look & feel", LookPage),
            ("Wallpaper & theme", WallpaperPage),
            ("Launcher & widgets", PersonalizationPage),
            ("Launcher apps", LauncherPage),
        ])


class SystemHubPage(CombinedPage):
    """System health, shell components, and startup apps."""

    def __init__(self, owner):
        super().__init__(owner, [
            ("System", SystemPage),
            ("Shell", ShellPage),
            ("Startup", StartupPage),
        ])


class AppsKeysPage(CombinedPage):
    """External settings, shortcuts, and app removal."""

    def __init__(self, owner):
        super().__init__(owner, [
            ("Quick links", LinksPage),
            ("Keybinds", KeybindsPage),
            ("App Uninstaller", AppUninstallerPage),
        ])


MAC_SETTINGS_FILE = os.path.join(L.CFG_DIR, "mac-settings.json")


def mac_settings_load():
    return L.load_mac_settings()


def mac_settings_save(d):
    return L.save_mac_settings(d)


def mac_get(path, default=None):
    d = mac_settings_load()
    cur = d
    for p in path.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return default
        cur = cur[p]
    return cur


def mac_set(path, value):
    d = mac_settings_load()
    cur = d
    parts = path.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value
    mac_settings_save(d)
    return d


def _mac_label(text, css="mac-body", **kw):
    return label(text, css, **kw)


def _mac_switch(active=False, cb=None):
    sw = Gtk.Switch()
    sw.set_valign(Gtk.Align.CENTER)
    sw.set_active(bool(active))
    if cb:
        sw.connect("state-set", cb)
    return sw


def mac_card():
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.add_css_class("mac-card")
    return box


def mac_section(parent, title):
    parent.append(_mac_label(title, "mac-heading", xalign=0.0))


def mac_row(title, subtitle=None, control=None):
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    row.add_css_class("mac-row")
    labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    labels.set_hexpand(True)
    labels.append(_mac_label(title, "mac-body", xalign=0.0))
    if subtitle:
        labels.append(_mac_label(subtitle, "mac-sub", xalign=0.0))
    row.append(labels)
    if control is not None:
        row.append(control)
    return row


def mac_toggle_row(title, subtitle=None, active=False, cb=None):
    sw = _mac_switch(active, cb)
    row = mac_row(title, subtitle, sw)
    return row, sw


def mac_slider_row(title, lo, hi, value, step=1, digits=0, cb=None, subtitle=None):
    row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    labels.set_hexpand(True)
    labels.append(_mac_label(title, "mac-body", xalign=0.0))
    if subtitle:
        labels.append(_mac_label(subtitle, "mac-sub", xalign=0.0))
    val_lbl = _mac_label("", "mac-sub")
    top.append(labels)
    top.append(val_lbl)
    adj = Gtk.Adjustment(value=float(value), lower=float(lo), upper=float(hi), step_increment=float(step), page_increment=float(step*10))
    scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
    scale.set_draw_value(False)
    scale.set_hexpand(True)
    def fmt(v):
        return f"{int(round(v))}" if digits == 0 else f"{v:.{digits}f}"
    val_lbl.set_text(fmt(value))
    guard = {"g": False}
    def changed(_s):
        if guard["g"]:
            return
        v = adj.get_value()
        if digits == 0:
            v = int(round(v))
        val_lbl.set_text(fmt(v))
        if cb:
            cb(v)
    scale.connect("value-changed", changed)
    row.append(top)
    row.append(scale)
    row._adj = adj
    row._guard = guard
    row._val_lbl = val_lbl
    row._fmt = fmt
    return row


def mac_dropdown_row(title, options, selected=None, cb=None, subtitle=None):
    dd = Gtk.DropDown.new_from_strings([str(o) for o in options] or [""])
    if selected in options:
        dd.set_selected(options.index(selected))
    elif options:
        dd.set_selected(0)
    if cb:
        dd.connect("notify::selected", lambda d, _p: cb(options[d.get_selected()] if 0 <= d.get_selected() < len(options) else None))
    row = mac_row(title, subtitle, dd)
    return row, dd


def mac_button_row(title, subtitle=None, button_label="Open", cb=None):
    btn = Gtk.Button(label=button_label)
    btn.add_css_class("mac-action")
    if cb:
        btn.connect("clicked", cb)
    return mac_row(title, subtitle, btn), btn


def mac_missing(parent, tools):
    missing = [t for t in tools if not shutil.which(t)]
    if missing:
        parent.append(_mac_label(f"Missing: {', '.join(missing)}", "mac-sub", xalign=0.0))
    return missing


def mac_set_sensitive_if(tool, *widgets):
    ok = shutil.which(tool) is not None
    for w in widgets:
        w.set_sensitive(ok)
    return ok


_GLASS_PROV = None
def _glass_load(path=None):
    global _GLASS_PROV
    try:
        from gi.repository import Gdk
        d = Gdk.Display.get_default()
        if _GLASS_PROV is None:
            _GLASS_PROV = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(d, _GLASS_PROV, Gtk.STYLE_PROVIDER_PRIORITY_USER + 100)
        _GLASS_PROV.load_from_path(path or os.path.expanduser('~/.config/glass/liquid-glass.css'))
    except Exception as e:
        print('glass css:', e)


class MacPane:
    def __init__(self, owner):
        self.owner = owner
        _glass_load()
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.search_terms = []
        self._status = _mac_label("", "mac-sub", xalign=0.0)
        self._status.set_wrap(True)
        try:
            self.build()
        except Exception as e:
            self.box.append(_mac_label(self.__class__.__name__, "mac-title"))
            self.box.append(_mac_label(f"Error building pane: {e}", "mac-sub", xalign=0.0))

    def build(self):
        pass

    def on_show(self):
        pass

    def set_status(self, msg=""):
        try: self._status.set_text(msg or "")
        except Exception: pass



class AboutPane(MacPane):
    def build(self):
        self.search_terms = ["about", "pc", "model", "cpu", "ram", "kernel", "storage", "software", "update"]
        self.box.append(_mac_label("About This PC", "mac-title"))
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        icon = Gtk.Image.new_from_icon_name("computer-laptop-symbolic")
        icon.set_pixel_size(96)
        icon.set_valign(Gtk.Align.START)
        top.append(icon)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.name_lbl = _mac_label("PC", "mac-big")
        self.model_lbl = _mac_label("", "mac-body")
        self.cpu_lbl = _mac_label("", "mac-sub")
        self.mem_lbl = _mac_label("", "mac-sub")
        self.kernel_lbl = _mac_label("", "mac-sub")
        for w in (self.name_lbl, self.model_lbl, self.cpu_lbl, self.mem_lbl, self.kernel_lbl):
            w.set_xalign(0.0)
            info.append(w)
        top.append(info)
        self.box.append(top)

        self.box.append(Gtk.Separator())
        self.box.append(_mac_label("Storage", "mac-heading"))
        self.storage_sub = _mac_label("", "mac-sub", xalign=0.0)
        self.box.append(self.storage_sub)
        self.storage_bar = Gtk.DrawingArea()
        self.storage_bar.set_size_request(-1, 22)
        self.storage_bar.add_css_class("mac-storage-bar")
        self.storage_segs = []
        self.storage_bar.set_draw_func(self._draw_storage)
        self.box.append(self.storage_bar)
        manage = Gtk.Button(label="Manage...")
        manage.add_css_class("mac-action")
        manage.set_halign(Gtk.Align.START)
        manage.connect("clicked", lambda _b: fire(shutil.which("dolphin") or shutil.which("nautilus") or "xdg-open", HOME))
        self.box.append(manage)

        self.box.append(Gtk.Separator())
        self.box.append(_mac_label("Software", "mac-heading"))
        self.soft_lbl = _mac_label("", "mac-body", xalign=0.0)
        self.soft_lbl.set_wrap(True)
        self.box.append(self.soft_lbl)
        upd = Gtk.Button(label="Update")
        upd.add_css_class("mac-action")
        upd.set_halign(Gtk.Align.START)
        upd.connect("clicked", self._update)
        self.box.append(upd)

    def _draw_storage(self, _a, cr, w, h):
        if w <= 0 or h <= 0:
            return
        radius = 4
        cr.new_sub_path()
        cr.arc(w-radius, radius, radius, -math.pi/2, 0)
        cr.arc(w-radius, h-radius, radius, 0, math.pi/2)
        cr.arc(radius, h-radius, radius, math.pi/2, math.pi)
        cr.arc(radius, radius, radius, math.pi, 3*math.pi/2)
        cr.close_path()
        cr.clip()
        x = 0
        for frac, color in self.storage_segs:
            sw = max(0, frac * w)
            cr.set_source_rgba(*color)
            cr.rectangle(x, 0, sw, h)
            cr.fill()
            x += sw
        if x < w:
            cr.set_source_rgba(0.5, 0.5, 0.55, 0.25)
            cr.rectangle(x, 0, w-x, h)
            cr.fill()

    def _update(self, _b):
        term = shutil.which("kitty") or os.environ.get("TERMINAL") or "xterm"
        if shutil.which("kitty"):
            fire("kitty", "--", "sh", "-c", "sudo pacman -Syu; echo; read -rp 'Press enter to close'")
        else:
            fire(term, "-e", "sh", "-c", "sudo pacman -Syu; echo; read -rp 'Press enter to close'")

    def on_show(self):
        def work():
            host = run("hostnamectl", "--static").strip() or os.uname().nodename
            model = cpu = mem = ""
            kernel = os.uname().release
            for line in run("hostnamectl").splitlines():
                if "Hardware Model:" in line:
                    model = line.split(":", 1)[1].strip()
            for line in run("lscpu").splitlines():
                if line.startswith("Model name:"):
                    cpu = re.sub(r"\(R\)|\(TM\)|CPU @.*", "", line.split(":", 1)[1]).replace("  ", " ").strip()
                    break
            mt = re.search(r"MemTotal:\s+(\d+)", L.read("/proc/meminfo"))
            if mt:
                gb = int(mt.group(1)) / 1024 / 1024
                mem = f"{gb:.0f} GB"
            df = run("df", "-B1", "/").splitlines()
            used = total = avail = 0
            if len(df) > 1:
                parts = df[1].split()
                if len(parts) >= 4:
                    total, used, avail = int(parts[1]), int(parts[2]), int(parts[3])
            return {"host": host, "model": model, "cpu": cpu, "mem": mem, "kernel": kernel, "total": total, "used": used, "avail": avail}

        def done(d):
            self.name_lbl.set_text(d["host"])
            self.model_lbl.set_text(d["model"] or "Linux PC")
            self.cpu_lbl.set_text(d["cpu"])
            self.mem_lbl.set_text(f"{d['mem']} Memory" if d["mem"] else "")
            self.kernel_lbl.set_text(f"Kernel {d['kernel']}")
            total, used, avail = d["total"], d["used"], d["avail"]
            if total > 0:
                self.storage_sub.set_text(f"{L.human_size(total)} ({L.human_size(avail)} Available)")
                self.storage_segs = [(used / total, (0.39, 0.62, 0.98, 0.95)), (avail / total, (0.65, 0.65, 0.70, 0.35))]
                self.storage_bar.queue_draw()
            self.soft_lbl.set_text(f"Arch Linux · Kernel {d['kernel']}")

        bg(work, done)


class WifiPane(MacPane):
    def build(self):
        self.search_terms = ["wifi", "wireless", "network", "hotspot", "qr", "ssid"]
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        head.append(_mac_label("Wi-Fi", "mac-title", hexpand=True))
        self.sw = _mac_switch(False, self._toggle)
        head.append(self.sw)
        self.box.append(head)
        self.cur = _mac_label("", "mac-sub", xalign=0.0)
        self.box.append(self.cur)
        # Hotspot section sits directly under the "Connected" line so the QR is
        # visible immediately, instead of below a long list of networks.
        self.box.append(Gtk.Separator())
        self.box.append(_mac_label("Hotspot", "mac-heading"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(_mac_label("Personal Hotspot (ALLISEEISLIGHT)", "mac-body", hexpand=True, xalign=0.0))
        self.hot_sw = _mac_switch(False, self._toggle_hotspot)
        row.append(self.hot_sw)
        self.box.append(row)
        # Gtk.Image clamps to the icon size (~16px) in GTK4, which made the QR
        # tiny no matter how large the pixbuf was. Gtk.Picture honours an
        # explicit request and renders the texture crisply.
        self.hot_qr = Gtk.Picture()
        self.hot_qr.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.hot_qr.set_can_shrink(True)
        self.hot_qr.set_size_request(520, 520)
        self.hot_qr.set_halign(Gtk.Align.CENTER)
        self.hot_qr.set_margin_top(8)
        self.hot_qr.set_margin_bottom(8)
        self.box.append(self.hot_qr)
        self.status = _mac_label("", "mac-sub", xalign=0.0)
        self.status.set_wrap(True)
        self.box.append(self.status)
        self.box.append(Gtk.Separator())
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.box.append(self.list)

    def on_show(self):
        bg(lambda: run("nmcli", "radio", "wifi").strip() == "enabled", self._set_power)
        self._refresh_hotspot()

    def _set_power(self, on):
        self.sw.set_active(on)
        self._refresh()

    def _toggle(self, _sw, state):
        bg(lambda: run("nmcli", "radio", "wifi", "on" if state else "off"), lambda _r: GLib.timeout_add(1200, self._refresh))
        return False

    def _refresh(self):
        if not self.sw.get_active():
            clear(self.list)
            self.list.append(_mac_label("Wi-Fi is off", "mac-sub"))
            self.cur.set_text("Wi-Fi is off")
            return False
        bg(self._scan, self._render)
        return False

    def _scan(self):
        run("nmcli", "dev", "wifi", "rescan")
        time.sleep(1)
        out = run("nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "dev", "wifi", "list")
        nets = {}
        for line in out.splitlines():
            parts = line.split(":", 3)
            if len(parts) < 4:
                continue
            use, sig, sec, ssid = parts
            ssid = ssid.replace("\\:", ":")
            if not ssid:
                continue
            cur = use.strip() == "*"
            sig = int(sig) if sig.isdigit() else 0
            old = nets.get(ssid)
            if not old or cur or sig > old["sig"]:
                nets[ssid] = {"ssid": ssid, "sig": sig, "sec": sec.strip() not in ("", "--"), "cur": cur}
        return sorted(nets.values(), key=lambda n: (not n["cur"], -n["sig"]))

    def _render(self, nets):
        clear(self.list)
        cur = next((n for n in nets if n["cur"]), None)
        self.cur.set_text(f"Connected: {cur['ssid']}" if cur else "Not connected")
        for n in nets[:12]:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("mac-list-row")
            row.append(_mac_label(("✓ " if n["cur"] else "") + n["ssid"], "mac-body", hexpand=True, xalign=0.0))
            row.append(_mac_label(f"{n['sig']}%", "mac-sub"))
            btn = Gtk.Button(label="Disconnect" if n["cur"] else "Connect")
            btn.add_css_class("mac-action")
            btn.connect("clicked", lambda _b, nn=n: self._connect(nn))
            row.append(btn)
            self.list.append(row)
        if not nets:
            self.list.append(_mac_label("No networks found", "mac-sub"))

    def _connect(self, n):
        ssid = n["ssid"]
        if n["cur"]:
            bg(lambda: run("nmcli", "dev", "disconnect", "wlp2s0"), lambda _r: self._refresh())
        else:
            bg(lambda: run("nmcli", "dev", "wifi", "connect", ssid), lambda _r: self._refresh())

    def _refresh_hotspot(self):
        bg(lambda: run("nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"), self._render_hotspot)

    def _render_hotspot(self, out):
        active = any(line.startswith("Hotspot:") for line in out.splitlines())
        self.hot_sw.set_active(active)
        self._set_qr(active)

    def _toggle_hotspot(self, _sw, state):
        def work():
            if state:
                run("nmcli", "connection", "up", "Hotspot")
            else:
                run("nmcli", "connection", "down", "Hotspot")
            return run("nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active")
        bg(work, self._render_hotspot)
        return False

    def _set_qr(self, active):
        if not active:
            self.hot_qr.set_paintable(None)
            self.status.set_text("Hotspot off. Sharing may require net.ipv4.ip_forward=1; this UI only shows state.")
            return
        # The hotspot is WPA-PSK, so the QR must carry the password or phones
        # cannot join. Read it from NetworkManager (never shown as text).
        psk = run("nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", "Hotspot").strip()
        if psk:
            payload = f"WIFI:T:WPA;S:ALLISEEISLIGHT;P:{psk};;"
        else:
            payload = "WIFI:T:WPA;S:ALLISEEISLIGHT;;"
        if shutil.which("qrencode"):
            try:
                import tempfile
                tmp = os.path.join(tempfile.gettempdir(), "glass-hotspot-qr.png")
                subprocess.run(["qrencode", "-o", tmp, "-s", "15", "-m", "3", payload], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if os.path.isfile(tmp):
                    # Display at native resolution: scaling the pixbuf blurs the
                    # modules ("low res"). qrencode already renders it large.
                    texture = Gdk.Texture.new_from_filename(tmp)
                    self.hot_qr.set_paintable(texture)
                    self.status.set_text("Scan to join ALLISEEISLIGHT (password is encoded in the code).")
                    return
            except Exception:
                pass
        self.hot_qr.set_paintable(None)
        self.status.set_text("Hotspot active: ALLISEEISLIGHT (install qrencode for QR).")


class BluetoothPane(MacPane):
    def build(self):
        self.search_terms = ["bluetooth", "devices", "pair", "connect"]
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        head.append(_mac_label("Bluetooth", "mac-title", hexpand=True))
        self.sw = _mac_switch(False, self._toggle)
        head.append(self.sw)
        self.box.append(head)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.box.append(self.list)
        self.status = _mac_label("", "mac-sub", xalign=0.0)
        self.box.append(self.status)
        self.box.append(self._status)

    def on_show(self):
        bg(lambda: "Powered: yes" in run("bluetoothctl", "show"), self._set_power)

    def _set_power(self, on):
        self.sw.set_active(on)
        self._refresh()

    def _toggle(self, _sw, state):
        bg(lambda: run("bluetoothctl", "power", "on" if state else "off"), lambda _r: GLib.timeout_add(1200, self._refresh))
        return False

    def _refresh(self):
        if not self.sw.get_active():
            clear(self.list)
            self.list.append(_mac_label("Bluetooth is off", "mac-sub"))
            return False

        def work():
            out = run("bluetoothctl", "devices")
            devs = []
            for line in out.splitlines():
                p = line.split(" ", 2)
                if len(p) < 3:
                    continue
                mac, name = p[1], p[2]
                info = run("bluetoothctl", "info", mac)
                batt = ""
                m = re.search(r"Battery Percentage:.*\((\d+)\)", info)
                if m:
                    batt = f"{m.group(1)}%"
                devs.append({"mac": mac, "name": name, "on": "Connected: yes" in info, "batt": batt})
            return devs

        bg(work, self._render)
        return False

    def _render(self, devs):
        clear(self.list)
        for d in devs:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("mac-list-row")
            txt = d["name"] + (f" · {d['batt']}" if d.get("batt") else "")
            row.append(_mac_label(txt, "mac-body", hexpand=True, xalign=0.0))
            row.append(_mac_label("Connected" if d["on"] else "", "mac-sub"))
            b = Gtk.Button(label="Disconnect" if d["on"] else "Connect")
            b.add_css_class("mac-action")
            b.connect("clicked", lambda _b, dd=d: self._conn(dd))
            row.append(b)
            self.list.append(row)
        if not devs:
            self.list.append(_mac_label("No devices found", "mac-sub"))

    def _conn(self, d):
        verb = "disconnect" if d["on"] else "connect"
        bg(lambda: run("bluetoothctl", verb, d["mac"]), lambda _r: self._refresh())


class NetworkPane(MacPane):
    def build(self):
        self.search_terms = ["network", "ethernet", "tailscale", "ip", "exit node", "vpn"]
        self.box.append(_mac_label("Network", "mac-title"))
        self.eth = _mac_label("Loading...", "mac-body", xalign=0.0)
        card = mac_card(); card.append(_mac_label("Ethernet", "mac-heading", xalign=0.0)); card.append(self.eth); self.box.append(card)

        self.ts_card = mac_card()
        self.ts_card.append(_mac_label("Tailscale", "mac-heading", xalign=0.0))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(_mac_label("Tailscale", "mac-body", hexpand=True, xalign=0.0))
        self.ts_sw = _mac_switch(False, self._toggle_ts); row.append(self.ts_sw)
        self.ts_card.append(row)
        self.ts_status = _mac_label("", "mac-sub", xalign=0.0); self.ts_status.set_wrap(True); self.ts_card.append(self.ts_status)
        self.ts_ip = _mac_label("", "mac-sub", xalign=0.0); self.ts_card.append(self.ts_ip)
        dd_row, self.ts_exit = mac_dropdown_row("Exit node", ["None"], "None", self._set_exit, "Route traffic through an exit node")
        self.ts_card.append(dd_row)
        self.box.append(self.ts_card)
        if not shutil.which("tailscale"):
            self.ts_card.set_sensitive(False)
            self.box.append(_mac_label("Missing: tailscale", "mac-sub", xalign=0.0))
        self.box.append(self._status)

    def on_show(self): self.refresh()
    def refresh(self):
        bg(self._work, self._render)

    def _work(self):
        eth = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION,IP4.ADDRESS", "device", "show")
        eth_lines = []
        cur_dev=None; info={}
        for line in eth.splitlines()+[""]:
            if not line.strip():
                if info.get("GENERAL.TYPE")=="ethernet":
                    state = info.get("GENERAL.STATE","")
                    ip = info.get("IP4.ADDRESS[1]","") or info.get("IP4.ADDRESS[1]","")
                    conn = info.get("GENERAL.CONNECTION","")
                    eth_lines.append(f"{info.get('GENERAL.DEVICE','eth')}: {state} {conn} {ip}".strip())
                info={}; continue
            if ":" in line:
                k,v=line.split(":",1); info[k]=v
        ts = {"installed": bool(shutil.which("tailscale")), "status":"not installed", "ip":"", "exit":"None", "exits":["None"], "on":False}
        if ts["installed"]:
            st = run("tailscale", "status", "--json")
            try:
                j = json.loads(st) if st.strip() else {}
                backend = j.get("BackendState","")
                ts["status"] = backend or "unknown"
                ts["on"] = backend == "Running"
                ts["ip"] = (j.get("TailscaleIPs") or [""])[0]
                peers = j.get("Peer", {}) or {}
                exits=["None"]
                cur="None"
                for p in peers.values():
                    if p.get("ExitNodeOption"):
                        n=p.get("DNSName","").rstrip(".") or p.get("HostName","") or p.get("ID","")
                        exits.append(n)
                        if p.get("ExitNode"):
                            cur=n
                ts["exits"]=exits; ts["exit"]=cur
            except Exception as e:
                ts["status"] = f"error: {e}"
        return "\n".join(eth_lines) or "No Ethernet device connected", ts

    def _render(self, *args):
        if not args or isinstance(args[0], Exception):
            self.set_status(f"Network error: {args[0] if args else 'unknown'}"); return
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        eth_text,ts = args[0], (args[1] if len(args)>1 else {})
        self.eth.set_text(eth_text)
        if not ts["installed"]:
            return
        self.ts_sw.set_active(ts["on"])
        self.ts_status.set_text(f"Status: {ts['status']}")
        self.ts_ip.set_text(f"Tailscale IP: {ts['ip']}" if ts.get('ip') else "Tailscale IP: unavailable")
        # rebuild dropdown options simply
        self.ts_exit.get_model().splice(0, self.ts_exit.get_model().get_n_items(), ts["exits"])
        if ts["exit"] in ts["exits"]:
            self.ts_exit.set_selected(ts["exits"].index(ts["exit"]))

    def _toggle_ts(self, _sw, state):
        if not shutil.which("tailscale"): return False
        cmd = ["tailscale", "up"] if state else ["tailscale", "down"]
        bg(lambda: run(*cmd), lambda _r: self.refresh())
        return False

    def _set_exit(self, value):
        if not shutil.which("tailscale") or value is None: return
        if value == "None":
            bg(lambda: run("tailscale", "set", "--exit-node="), lambda _r: self.refresh())
        else:
            bg(lambda v=value: run("tailscale", "set", "--exit-node="+v), lambda _r: self.refresh())


class SoundPane(MacPane):
    def build(self):
        self.search_terms = ["sound", "audio", "volume", "mute", "microphone", "input", "output", "pipewire", "wpctl"]
        self.box.append(_mac_label("Sound", "mac-title"))
        self.missing = mac_missing(self.box, ["wpctl"])
        card = mac_card()
        self.out_dd_row, self.out_dd = mac_dropdown_row("Output device", ["Default"], "Default", self._set_output)
        self.in_dd_row, self.in_dd = mac_dropdown_row("Input device", ["Default"], "Default", self._set_input)
        card.append(self.out_dd_row); card.append(self.in_dd_row)
        self.vol = mac_slider_row("Output volume", 0, 150, 50, 1, 0, self._set_vol)
        mute_row, self.mute_sw = mac_toggle_row("Mute output", "Mute/unmute default output", False, self._toggle_mute)
        self.mic = mac_slider_row("Microphone volume", 0, 150, 50, 1, 0, self._set_mic)
        mic_row, self.mic_sw = mac_toggle_row("Mute microphone", "Mute/unmute default input", False, self._toggle_mic_mute)
        for w in [self.vol, mute_row, self.mic, mic_row]: card.append(w)
        self.box.append(card)
        for w in [self.out_dd, self.in_dd, self.mute_sw, self.mic_sw]:
            w.set_sensitive(bool(shutil.which("wpctl")))
        test=Gtk.Button(label="Test sound"); test.add_css_class("mac-action"); test.set_halign(Gtk.Align.START)
        test.connect("clicked", lambda _b: fire("sh","-c","command -v pw-play >/dev/null && pw-play /usr/share/sounds/freedesktop/stereo/bell.oga || paplay /usr/share/sounds/freedesktop/stereo/bell.oga || notify-send 'No test sound found'"))
        self.box.append(test)
        self.box.append(self._status)

    def on_show(self): self.refresh()
    def refresh(self):
        if not shutil.which("wpctl"): return
        bg(self._work, self._render)
    def _work(self):
        out = run("wpctl", "status")
        sinks=[]; sources=[]; def_id=None; def_src=None
        section=None
        for line in out.splitlines():
            if "Sinks:" in line: section="sink"; continue
            if "Sources:" in line: section="source"; continue
            if section and line.strip().startswith("├") or line.strip().startswith("└") or line.strip().startswith("│"):
                pass
            m=re.match(r"\s*([*│\s]*?)\s*(\d+)\.\s+(.*?)\s+\[vol:", line)
            if not m: 
                m=re.match(r"\s*([*\s│├└─]*)?(\d+)\.\s+(.*)", line)
            if m and section in ("sink","source"):
                star = '*' in (m.group(1) or '')
                sid = m.group(2); name = m.group(3).split('[')[0].strip()
                item={"id":sid, "name":name}
                if section=="sink": sinks.append(item); 
                else: sources.append(item)
                if star and section=='sink': def_id=sid
                if star and section=='source': def_src=sid
        vol=run("wpctl","get-volume","@DEFAULT_AUDIO_SINK@").strip()
        mic=run("wpctl","get-volume","@DEFAULT_AUDIO_SOURCE@").strip()
        def parse(v):
            m=re.search(r"Volume:\s*([0-9.]+)",v); muted='MUTED' in v
            return int(float(m.group(1))*100) if m else 0, muted
        v,vm=parse(vol); mv,mm=parse(mic)
        return sinks,sources,def_id,def_src,v,vm,mv,mm
    def _render(self, *args):
        if not args or isinstance(args[0], Exception):
            self.set_status(f"Sound error: {args[0] if args else 'unknown'}"); return
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        sinks,sources,def_id,def_src,v,vm,mv,mm = (list(args)+[[],[],None,None,0,False,0,False])[:8]
        self._sinks=sinks; self._sources=sources
        self.out_dd.get_model().splice(0,self.out_dd.get_model().get_n_items(),[s['name'] for s in sinks] or ["Default"])
        self.in_dd.get_model().splice(0,self.in_dd.get_model().get_n_items(),[s['name'] for s in sources] or ["Default"])
        for i,s in enumerate(sinks):
            if s['id']==def_id: self.out_dd.set_selected(i)
        for i,s in enumerate(sources):
            if s['id']==def_src: self.in_dd.set_selected(i)
        for row,val in [(self.vol,v),(self.mic,mv)]:
            row._guard['g']=True; row._adj.set_value(val); row._val_lbl.set_text(row._fmt(val)); row._guard['g']=False
        self.mute_sw.set_active(vm); self.mic_sw.set_active(mm)
    def _set_output(self, name):
        for s in getattr(self,'_sinks',[]):
            if s['name']==name: bg(lambda: run('wpctl','set-default',s['id']), lambda _r:self.refresh()); break
    def _set_input(self, name):
        for s in getattr(self,'_sources',[]):
            if s['name']==name: bg(lambda: run('wpctl','set-default',s['id']), lambda _r:self.refresh()); break
    def _set_vol(self,v): shutil.which('wpctl') and bg(lambda: run('wpctl','set-volume','@DEFAULT_AUDIO_SINK@',f'{int(v)}%'))
    def _set_mic(self,v): shutil.which('wpctl') and bg(lambda: run('wpctl','set-volume','@DEFAULT_AUDIO_SOURCE@',f'{int(v)}%'))
    def _toggle_mute(self,_s,state): bg(lambda: run('wpctl','set-mute','@DEFAULT_AUDIO_SINK@','1' if state else '0')); return False
    def _toggle_mic_mute(self,_s,state): bg(lambda: run('wpctl','set-mute','@DEFAULT_AUDIO_SOURCE@','1' if state else '0')); return False


class DisplayPane(MacPane):
    def build(self):
        self.search_terms=["display","brightness","night light","hyprsunset","scale","refresh rate","monitor"]
        self.box.append(_mac_label("Display","mac-title"))
        card=mac_card()
        self.bri=mac_slider_row("Brightness",1,100,50,1,0,self._set_bri, "brightnessctl")
        card.append(self.bri)
        nl_row,self.nl_sw=mac_toggle_row("Night light","Use hyprsunset", False, self._toggle_nl)
        card.append(nl_row)
        self.temp=mac_slider_row("Night light temperature",2500,6500,4500,100,0,self._set_temp,"Kelvin")
        card.append(self.temp)
        self.box.append(card)
        sc_card=mac_card(); sc_card.append(_mac_label("Monitor","mac-heading",xalign=0.0))
        self.scale_row,self.scale_dd=mac_dropdown_row("Scale",["1","1.25","1.5","1.75","2"],"1",self._apply_monitor)
        self.rate_row,self.rate_dd=mac_dropdown_row("Refresh rate",["60"],"60",self._apply_monitor)
        sc_card.append(self.scale_row); sc_card.append(self.rate_row)
        self.mon_status=_mac_label("","mac-sub",xalign=0.0); sc_card.append(self.mon_status)
        self.box.append(sc_card)
        if not shutil.which('brightnessctl'): self.bri.set_sensitive(False); self.box.append(_mac_label('Missing: brightnessctl','mac-sub',xalign=0.0))
        if not shutil.which('hyprsunset'): self.nl_sw.set_sensitive(False); self.temp.set_sensitive(False); self.box.append(_mac_label('Missing: hyprsunset','mac-sub',xalign=0.0))
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        bri=50
        if shutil.which('brightnessctl'):
            out=run('brightnessctl','-m')
            m=re.search(r',(\d+)%',out)
            if m: bri=int(m.group(1))
        mons=[]
        try: mons=json.loads(run('hyprctl','monitors','-j'))
        except Exception: pass
        mon=mons[0] if mons else {}
        return bri,mon
    def _render(self, *args):
        if not args or isinstance(args[0], Exception):
            self.set_status(f"Display error: {args[0] if args else 'unknown'}"); return
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        bri,mon = args[0], (args[1] if len(args)>1 else {})
        self.bri._guard['g']=True; self.bri._adj.set_value(bri); self.bri._val_lbl.set_text(str(bri)); self.bri._guard['g']=False
        self.mon=mon
        rates=[]
        for m in mon.get('availableModes',[]):
            rm=re.search(r'@([0-9.]+)Hz',m)
            if rm: rates.append(str(round(float(rm.group(1)),3)).rstrip('0').rstrip('.'))
        if not rates: rates=[str(round(float(mon.get('refreshRate',60)),3)).rstrip('0').rstrip('.')]
        rates=sorted(set(rates), key=float)
        self.rate_dd.get_model().splice(0,self.rate_dd.get_model().get_n_items(),rates)
        cur=str(round(float(mon.get('refreshRate',60)),3)).rstrip('0').rstrip('.')
        if cur in rates: self.rate_dd.set_selected(rates.index(cur))
        scale=str(mon.get('scale',1))
        scales=["1","1.25","1.5","1.75","2"]
        if scale not in scales: scales.append(scale)
        self.scale_dd.get_model().splice(0,self.scale_dd.get_model().get_n_items(),scales)
        self.scale_dd.set_selected(scales.index(scale))
        ms=mac_settings_load(); self.nl_sw.set_active(bool(ms.get('display',{}).get('night_light',False)))
        self.temp._guard['g']=True; self.temp._adj.set_value(float(ms.get('display',{}).get('night_temp',4500))); self.temp._val_lbl.set_text(str(int(self.temp._adj.get_value()))); self.temp._guard['g']=False
        self.mon_status.set_text(f"{mon.get('name','Display')} {mon.get('width','?')}x{mon.get('height','?')}")
    def _set_bri(self,v):
        if shutil.which('brightnessctl'): bg(lambda: run('brightnessctl','set',f'{int(v)}%'))
    def _toggle_nl(self,_s,state):
        ms=mac_settings_load(); ms.setdefault('display',{})['night_light']=bool(state); mac_settings_save(ms)
        if shutil.which('hyprsunset'):
            if state:
                t=int(ms['display'].get('night_temp',4500)); fire('sh','-c','pkill hyprsunset; setsid -f hyprsunset -t '+str(t))
            else:
                fire('pkill','hyprsunset')
        return False
    def _set_temp(self,v):
        ms=mac_settings_load(); ms.setdefault('display',{})['night_temp']=int(v); mac_settings_save(ms)
        if shutil.which('hyprsunset') and ms['display'].get('night_light'):
            fire('sh','-c','pkill hyprsunset; setsid -f hyprsunset -t '+str(int(v)))
    def _apply_monitor(self,_v=None):
        mon=getattr(self,'mon',{}); name=mon.get('name')
        if not name: return
        model=self.scale_dd.get_model(); s=model.get_string(self.scale_dd.get_selected()) if model else '1'
        model2=self.rate_dd.get_model(); r=model2.get_string(self.rate_dd.get_selected()) if model2 else '60'
        res=f"{mon.get('width',1920)}x{mon.get('height',1080)}@{r}"
        bg(lambda: run('hyprctl','keyword','monitor',f'{name},{res},auto,{s}'), lambda _r:self.refresh())


class BatteryPane(MacPane):
    def build(self):
        self.search_terms=["battery","power","profile","charge limit","charging"]
        self.box.append(_mac_label("Battery & Power","mac-title"))
        self.info=_mac_label("Loading...","mac-body",xalign=0.0); self.info.set_wrap(True)
        card=mac_card(); card.append(self.info); self.box.append(card)
        prof=mac_card(); prof.append(_mac_label("Power profile","mac-heading",xalign=0.0))
        box=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.prof_btns={}
        for p in ['power-saver','balanced','performance']:
            b=Gtk.ToggleButton(label=p.replace('-', ' ').title()); b.add_css_class('chip')
            b.connect('toggled', lambda btn,pp=p: self._set_profile(pp) if btn.get_active() else None)
            self.prof_btns[p]=b; box.append(b)
        prof.append(box); self.box.append(prof)
        self.limit_card=mac_card()
        lim_row,self.lim_sw=mac_toggle_row("Charge limit","Limit charging if hardware supports it", False, self._toggle_limit)
        self.limit_card.append(lim_row); self.box.append(self.limit_card)
        self.limit_path=self._find_limit_path()
        if not self.limit_path: self.limit_card.set_visible(False)
        if not shutil.which('powerprofilesctl'): prof.set_sensitive(False); self.box.append(_mac_label('Missing: powerprofilesctl (install: power-profiles-daemon)','mac-sub',xalign=0.0))
        self.box.append(self._status)
    def _find_limit_path(self):
        for p in glob.glob('/sys/class/power_supply/BAT*/charge_control_end_threshold'):
            return p
        return None
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        bat={}
        for p in glob.glob('/sys/class/power_supply/BAT*'):
            bat['cap']=L.read(os.path.join(p,'capacity')).strip()
            bat['status']=L.read(os.path.join(p,'status')).strip()
            bat['now']=L.read(os.path.join(p,'energy_now')).strip() or L.read(os.path.join(p,'charge_now')).strip()
            bat['full']=L.read(os.path.join(p,'energy_full')).strip() or L.read(os.path.join(p,'charge_full')).strip()
            bat['power']=L.read(os.path.join(p,'power_now')).strip() or L.read(os.path.join(p,'current_now')).strip()
            break
        prof=run('powerprofilesctl','get').strip() if shutil.which('powerprofilesctl') else ''
        lim=''
        if self.limit_path: lim=L.read(self.limit_path).strip()
        return bat,prof,lim
    def _render(self, *args):
        if not args or isinstance(args[0], Exception):
            self.set_status(f"Battery error: {args[0] if args else 'unknown'}"); return
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        bat,prof,lim = (args[0] if len(args)>0 else {}),(args[1] if len(args)>1 else ""),(args[2] if len(args)>2 else "")
        cap=bat.get('cap','?'); status=bat.get('status','Unknown')
        extra=''
        try:
            if bat.get('power') and float(bat['power'])>0 and bat.get('now') and status.lower()!='full':
                now=float(bat['now']); full=float(bat.get('full') or now); pwr=float(bat['power'])
                hrs = ((full-now)/pwr) if 'discharg' in status.lower() else ((full-now)/pwr)
                if hrs>0 and hrs<100: extra=f" · {int(hrs)}h {int((hrs%1)*60)}m remaining"
        except Exception: pass
        self.info.set_text(f"Battery: {cap}% · {status}{extra}")
        for k,b in self.prof_btns.items():
            b.set_active(k==prof)
        if self.limit_path:
            self.lim_sw.set_active(lim in ('80','1','true','yes'))
    def _set_profile(self,p):
        if shutil.which('powerprofilesctl'): bg(lambda: run('powerprofilesctl','set',p), lambda _r:self.refresh())
    def _toggle_limit(self,_s,state):
        if not self.limit_path: return False
        val='80' if state else '100'
        # sysfs may need sudo
        cmd=f"echo {val} | sudo tee {shlex.quote(self.limit_path)}"
        if shutil.which('kitty'): fire('kitty','--','sh','-c',cmd+"; echo; read -rp 'Press enter to close'")
        return False


class AppearancePane(MacPane):
    def build(self):
        self.search_terms=["appearance","dark mode","light mode","accent","transparency","blur","gtk","qt"]
        self.box.append(_mac_label("Appearance","mac-title"))
        card=mac_card()
        # Dark-mode switch and preset accent swatches were removed; the style
        # buttons and custom accent controls below replace them.
        self.trans=mac_slider_row("Transparency",0.2,1.0,1.0,0.05,2,self._set_trans,"Controls glass effect strength")
        self.blur=mac_slider_row("Blur strength",0.0,1.0,1.0,0.05,2,self._set_blur,"Controls glass blur strength")
        card.append(self.trans); card.append(self.blur)
        grow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        gl = _mac_label("Glass style", "mac-body", xalign=0.0)
        gl.set_hexpand(True)
        grow.append(gl)
        for key, name in (("dark", "Dark"), ("light", "Light"), ("clear", "Clear")):
            b = Gtk.Button.new_with_label(name)
            b.add_css_class("chip")
            b.connect("clicked", lambda _b, k=key: self._set_glass(k))
            grow.append(b)
        card.append(grow)
        card.append(_mac_label("Widget toggle", "mac-heading", xalign=0.0))
        self._wsw = {}
        for wid, wname in (("clock", "Analog clock"), ("calendar", "Calendar"),
                           ("reminders", "Today / reminders"), ("sysmon", "CPU & RAM"),
                           ("quote", "Quote note"), ("weather", "Weather"),
                           ("music", "Music player"), ("digital", "City clock"),
                           ("battery", "Battery ring"), ("picture", "Picture frame")):
            wrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            wl = _mac_label(wname, "mac-body", xalign=0.0)
            wl.set_hexpand(True)
            wrow.append(wl)
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.connect("notify::active", lambda s_, _p, i=wid: self._set_widget(i, s_.get_active()))
            wrow.append(sw)
            card.append(wrow)
            self._wsw[wid] = sw
        self._load_widget_states()
        self.status=_mac_label("","mac-sub",xalign=0.0); card.append(self.status)
        self.box.append(card)
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self):
        self._load_widget_states()
        ms=mac_settings_load(); ap=ms.get('appearance',{})
        for row,key in [(self.trans,'transparency'),(self.blur,'blur')]:
            v=float(ap.get(key,1.0)); row._guard['g']=True; row._adj.set_value(v); row._val_lbl.set_text(row._fmt(v)); row._guard['g']=False
    def _toggle_dark(self,_s,state):
        ms=mac_settings_load(); ms.setdefault('appearance',{})['dark_mode']=bool(state); mac_settings_save(ms)
        scheme='prefer-dark' if state else 'prefer-light'
        theme_name='Adwaita-dark' if state else 'Adwaita'
        bg(lambda: (run('gsettings','set','org.gnome.desktop.interface','color-scheme',scheme), run('gsettings','set','org.gnome.desktop.interface','gtk-theme',theme_name), self._write_qt(state)))
        self.status.set_text('Dark mode ' + ('on' if state else 'off'))
        return False
    def _write_qt(self,dark):
        for p in [os.path.expanduser('~/.config/qt5ct/qt5ct.conf'), os.path.expanduser('~/.config/qt6ct/qt6ct.conf')]:
            if not os.path.exists(p): continue
            try:
                txt=L.read(p)
                # best effort
                if 'color_scheme_path=' in txt:
                    pass
                if dark:
                    txt=re.sub(r'style=.*', 'style=Fusion', txt) if 'style=' in txt else txt
                L.write(p,txt)
            except Exception: pass
    def _set_accent(self,c):
        ms=mac_settings_load(); ms.setdefault('appearance',{})['accent']=c; mac_settings_save(ms)
        # write to glass settings and accent cache for quick feedback
        s=L.load_settings(); s['accent']=c; L.save_settings(s)
        self.refresh(); self.status.set_text(f'Accent {c} saved (applies on next accent refresh)')
    def _set_glass(self, k):
        import subprocess
        subprocess.Popen(['bash', '-c', 'setsid -f "$HOME/.local/bin/glass-theme" ' + k + ' >/dev/null 2>&1'])
        _glass_load(os.path.expanduser('~/.config/glass/themes/' + k + '.css'))
        self.status.set_text('Glass style: ' + k)
    def _load_widget_states(self):
        import json
        try:
            items = json.load(open(os.path.expanduser('~/.config/glass/shell.json'))).get('widgets', {}).get('items', {})
        except Exception:
            items = {}
        self._wguard = True
        for wid, sw in getattr(self, '_wsw', {}).items():
            sw.set_active(bool(items.get(wid, {}).get('enabled', True)))
        self._wguard = False
    def _set_widget(self, wid, on):
        if getattr(self, '_wguard', False):
            return
        import json, subprocess
        path = os.path.expanduser('~/.config/glass/shell.json')
        try:
            cfg = json.load(open(path))
            cfg.setdefault('widgets', {}).setdefault('items', {}).setdefault(wid, {})['enabled'] = bool(on)
            tmp = path + '.tmp'
            json.dump(cfg, open(tmp, 'w'), indent=1)
            os.replace(tmp, path)
        except Exception as e:
            self.status.set_text('Widget save failed: ' + str(e))
            return
        subprocess.Popen(['bash', '-c', 'pkill -x glass-widgets; sleep 0.4; setsid -f "$HOME/.local/bin/glass-widgets" >/dev/null 2>&1'])
        self.status.set_text(wid + (' on' if on else ' off'))
    def _set_trans(self,v): ms=mac_settings_load(); ms.setdefault('appearance',{})['transparency']=float(v); mac_settings_save(ms)
    def _set_blur(self,v): ms=mac_settings_load(); ms.setdefault('appearance',{})['blur']=float(v); mac_settings_save(ms)


class WallpaperPane(MacPane):
    def build(self):
        self.search_terms=["wallpaper","desktop background","pictures","choose folder"]
        self.box.append(_mac_label("Wallpaper","mac-title"))
        self.dir=os.path.expanduser('~/Pictures')
        top=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        choose=Gtk.Button(label='Choose folder'); choose.add_css_class('mac-action'); choose.connect('clicked',self._choose)
        top.append(choose); self.box.append(top)
        self.flow=Gtk.FlowBox(); self.flow.set_selection_mode(Gtk.SelectionMode.NONE); self.flow.set_max_children_per_line(3); self.flow.set_min_children_per_line(2)
        self.flow.set_column_spacing(8); self.flow.set_row_spacing(8); self.flow.set_homogeneous(True)
        self.buttons={}; self.cur=''
        self.box.append(self.flow)
        self.box.append(self._status)
    def on_show(self):
        self.cur=L.current_wallpaper(); clear(self.flow); self.buttons={}
        walls=[]
        for root,dirs,files in os.walk(self.dir):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for f in files:
                if f.lower().endswith(L.IMG_EXT+L.VID_EXT): walls.append(os.path.join(root,f))
            break
        walls=sorted(walls)[:24]
        if not walls:
            self.flow.append(_mac_label(f'No wallpapers found in {self.dir}','mac-sub')); return
        for path in walls:
            btn=Gtk.Button(); btn.add_css_class('thumbbtn')
            pic=Gtk.Picture(); pic.set_size_request(180,110); pic.set_content_fit(Gtk.ContentFit.COVER); pic.add_css_class('thumb'); pic.set_overflow(Gtk.Overflow.HIDDEN)
            btn.set_child(pic); btn.connect('clicked', lambda _b,p=path:self._apply(p))
            self.flow.append(btn); self.buttons[path]=btn
            if not path.lower().endswith(L.VID_EXT):
                bg(lambda p=path: self._thumb(p), lambda pix,pc=pic: pc.set_paintable(Gdk.Texture.new_for_pixbuf(pix)) if pix else None)
        self._mark()
    def _mark(self):
        for p,b in self.buttons.items(): (b.add_css_class if p==self.cur else b.remove_css_class)('on')
    def _thumb(self,path):
        try: return GdkPixbuf.Pixbuf.new_from_file_at_scale(path,360,220,False)
        except Exception: return None
    def _apply(self,path):
        script=os.path.join(L.HYPR,'scripts','cycle_wall.sh')
        if os.path.exists(script): fire(script,path); self.cur=path; self._mark()
    def _choose(self,_b):
        dlg=Gtk.FileDialog(); dlg.set_title('Choose wallpaper folder')
        def done(d,res):
            try:
                f=d.select_folder_finish(res)
                if f: self.dir=f.get_path(); self.on_show()
            except Exception: pass
        dlg.select_folder(self.owner.win, None, done)


class DockMenuPane(MacPane):
    def build(self):
        self.search_terms=["dock","menu bar","widgets","top bar","icon size","dock position","left","right","autohide","delay","modules","clock","workspaces","tray","battery","wifi"]
        self.box.append(_mac_label("Dock & Menu Bar","mac-title"))
        self.syncing=False
        cfg=SC.load(); ms=mac_settings_load()
        card=mac_card(); self.sw={}
        for key,title,sub in [("dock","Enable Dock","Show the Glass Arch dock."),("widgets","Enable Widgets","Show desktop widgets."),("bar","Show Top Bar","Show the top Waybar/menu bar.")]:
            row,sw=mac_toggle_row(title,sub,bool(cfg.get(key,{}).get('enabled',True)), lambda _s,st,k=key:self._toggle(k,st))
            self.sw[key]=sw; card.append(row); card.append(Gtk.Separator())
        self.size_row=mac_slider_row("Dock icon size",24,96,int(cfg.get('dock',{}).get('icon_size',42)),1,0,self._set_icon_size)
        self.pos_options=["bottom","left","right"]
        pos_row,self.pos_dd=mac_dropdown_row("Dock position",self.pos_options,cfg.get('dock',{}).get('position','bottom'),self._set_position,"Place the dock on an edge")
        self.delay_row=mac_slider_row("Dock auto-hide delay",1,15,int(ms.get('dock',{}).get('autohide_delay',5)),1,0,self._set_hide_delay,"Seconds before dock hides")
        card.append(self.size_row); card.append(pos_row); card.append(self.delay_row)
        self.box.append(card)
        self.box.append(_mac_label("Top bar modules","mac-heading",xalign=0.0))
        self.mods_card=mac_card(); self.mod_sws={}
        self.box.append(self.mods_card)
        self.status=_mac_label("Changes apply right away and are remembered.","mac-sub",xalign=0.0); self.box.append(self.status)
    def on_show(self):
        cfg=SC.load(); ms=mac_settings_load(); self.syncing=True
        for k,sw in self.sw.items(): sw.set_active(bool(cfg.get(k,{}).get('enabled',True)))
        self.size_row._adj.set_value(int(cfg.get('dock',{}).get('icon_size',42)))
        pos=cfg.get('dock',{}).get('position','bottom')
        self.pos_dd.set_selected(self.pos_options.index(pos) if pos in self.pos_options else 0)
        self.delay_row._adj.set_value(int(ms.get('dock',{}).get('autohide_delay',5)))
        self.syncing=False
        self._load_modules()
    def _load_modules(self):
        clear(self.mods_card); self.mod_sws={}
        # best effort: look for waybar config
        cfgp=None
        for p in [os.path.expanduser('~/.config/waybar/config.jsonc'), os.path.expanduser('~/.config/waybar/config')]:
            if os.path.exists(p): cfgp=p; break
        modules=[]
        if cfgp:
            txt=L.read(cfgp)
            # crude parse: look for module names in modules-left/center/right arrays
            for m in re.findall(r'"(hyprland/workspaces|clock|tray|battery|network|pulseaudio|backlight|cpu|memory|mpris|custom/[^"]+)"',txt):
                modules.append(m)
        if not modules:
            modules=['clock','workspaces','tray','battery','wifi']
            self.mods_card.append(_mac_label('Waybar config not found; showing common module names. Toggles persist but may not affect bar.','mac-sub',xalign=0.0))
        ms=mac_settings_load(); saved=ms.get('bar_modules',{})
        for m in modules:
            row,sw=mac_toggle_row(m, None, bool(saved.get(m,True)), lambda _s,st,mm=m:self._set_mod(mm,st))
            self.mod_sws[m]=sw; self.mods_card.append(row)
    def _toggle(self,key,state):
        if self.syncing: return False
        cfg=SC.load(); cfg.setdefault(key,{})['enabled']=bool(state); SC.save(cfg)
        self.owner.app.set_shell(key,bool(state)); self.status.set_text(f'{key} {"enabled" if state else "disabled"}'); return False
    def _set_icon_size(self,v):
        cfg=SC.load(); cfg.setdefault('dock',{})['icon_size']=int(v); SC.save(cfg)
        dock=getattr(self.owner.app,'dock',None)
        if dock: dock.size=int(v); dock.refresh(); dock.dock_height=dock.get_height()
    def _set_position(self,position):
        if getattr(self,'syncing',False) or position not in ('bottom','left','right'): return False
        cfg=SC.load(); cfg.setdefault('dock',{})['position']=position; SC.save(cfg)
        dock=getattr(self.owner.app,'dock',None)
        if dock and getattr(dock,'win',None): dock.set_position(position)
        self.status.set_text(f'Dock position: {position}')
        return False
    def _set_hide_delay(self,v):
        ms=mac_settings_load(); ms.setdefault('dock',{})['autohide_delay']=int(v); mac_settings_save(ms)
        dock=getattr(self.owner.app,'dock',None)
        if dock: dock.hide_delay=float(v)
    def _set_mod(self,m,state):
        ms=mac_settings_load(); ms.setdefault('bar_modules',{})[m]=bool(state); mac_settings_save(ms)
        self.status.set_text(f'Module {m} {"enabled" if state else "disabled"} (saved)')


class AnimationsPane(MacPane):
    def build(self):
        self.search_terms=["animations","blur","performance","hyprland"]
        self.box.append(_mac_label("Animations","mac-title"))
        card=mac_card()
        anim_row,self.anim_sw=mac_toggle_row("Hyprland animations","Enable window animations",True,self._set_anim)
        blur_row,self.blur_sw=mac_toggle_row("Blur","Enable Hyprland blur",True,self._set_blur)
        perf_row,self.perf_sw=mac_toggle_row("Performance mode","Turns off animations and blur",False,self._set_perf)
        card.append(anim_row); card.append(blur_row); card.append(perf_row)
        self.box.append(card)
        self.status=_mac_label("", "mac-sub", xalign=0.0); self.box.append(self.status)
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self):
        ms=mac_settings_load(); a=ms.get('animations',{})
        self.anim_sw.set_active(bool(a.get('enabled',True)))
        self.blur_sw.set_active(bool(a.get('blur',True)))
        self.perf_sw.set_active(bool(a.get('performance',False)))
    def _apply(self):
        ms=mac_settings_load(); a=ms.setdefault('animations',{})
        perf=bool(a.get('performance'))
        anim = False if perf else bool(a.get('enabled',True))
        blur = False if perf else bool(a.get('blur',True))
        bg(lambda: (run('hyprctl','keyword','animations:enabled', '1' if anim else '0'), run('hyprctl','keyword','decoration:blur:enabled','1' if blur else '0')))
        self.status.set_text(f"Animations {'on' if anim else 'off'} · Blur {'on' if blur else 'off'}")
    def _set_anim(self,_s,state): ms=mac_settings_load(); ms.setdefault('animations',{})['enabled']=bool(state); mac_settings_save(ms); self._apply(); return False
    def _set_blur(self,_s,state): ms=mac_settings_load(); ms.setdefault('animations',{})['blur']=bool(state); mac_settings_save(ms); self._apply(); return False
    def _set_perf(self,_s,state): ms=mac_settings_load(); ms.setdefault('animations',{})['performance']=bool(state); mac_settings_save(ms); self.refresh(); self._apply(); return False


class NotificationsPane(MacPane):
    def build(self):
        self.search_terms=["notifications","focus","do not disturb","dnd","position","swaync"]
        self.box.append(_mac_label("Notifications & Focus", "mac-title"))
        card = mac_card()
        row, self.dnd = mac_toggle_row("Do Not Disturb", "Silence notifications using swaync.", False, self._toggle_dnd)
        card.append(row)
        pos_row,self.pos_dd = mac_dropdown_row("Notification position", ["right","left","top-right","top-left"], "right", self._set_pos, "Matches swaync config position")
        card.append(pos_row)
        self.box.append(card)
        self.status = _mac_label("", "mac-sub", xalign=0.0)
        self.box.append(self.status)

    def on_show(self):
        bg(lambda: run("swaync-client", "-D").strip(), self._set)
        ms=mac_settings_load(); pos=ms.get('notifications',{}).get('position','right')
        opts=["right","left","top-right","top-left"]
        if pos in opts: self.pos_dd.set_selected(opts.index(pos))

    def _set(self, out):
        on = out.lower().strip() in ("true", "1", "yes")
        self.dnd.set_active(on)

    def _toggle_dnd(self, _sw, state):
        bg(lambda: run("swaync-client", "-dn" if state else "-df"), lambda _r: self.status.set_text("Do Not Disturb " + ("on" if state else "off")))
        ms=mac_settings_load(); ms.setdefault('notifications',{})['dnd']=bool(state); mac_settings_save(ms)
        return False
    def _set_pos(self, pos):
        ms=mac_settings_load(); ms.setdefault('notifications',{})['position']=pos; mac_settings_save(ms)
        # best effort: update swaync config position-control-center or positionX
        cfg=os.path.expanduser('~/.config/swaync/config.json')
        try:
            j=_json.loads(L.read(cfg))
            if pos=='left': j['positionX']='left'; j['positionY']='top'
            elif pos=='right': j['positionX']='right'; j['positionY']='top'
            elif pos=='top-right': j['positionX']='right'; j['positionY']='top'
            elif pos=='top-left': j['positionX']='left'; j['positionY']='top'
            L.write(cfg, _json.dumps(j, indent=2))
            run('swaync-client','-R'); run('swaync-client','-rs')
            self.status.set_text(f'Position set to {pos}')
        except Exception as e:
            self.status.set_text(f'Could not update swaync config: {e}')


class KeyboardPane(MacPane):
    def build(self):
        self.search_terms=["keyboard","layout","repeat","delay","keybinds","shortcuts"]
        self.box.append(_mac_label("Keyboard","mac-title"))
        card=mac_card()
        self.layout_row,self.layout_dd=mac_dropdown_row("Layout", ["us"], "us", self._set_layout)
        card.append(self.layout_row)
        self.repeat=mac_slider_row("Key repeat rate",1,100,25,1,0,self._set_repeat,"Repeats per second")
        self.delay=mac_slider_row("Key repeat delay",100,1000,600,10,0,self._set_delay,"Milliseconds")
        card.append(self.repeat); card.append(self.delay)
        self.box.append(card)
        self.box.append(_mac_label("Keybind cheat sheet","mac-heading",xalign=0.0))
        self.binds=_mac_label("Loading...","mac-sub",xalign=0.0); self.binds.set_wrap(True); self.binds.set_selectable(True)
        box=mac_card(); box.append(self.binds); self.box.append(box)
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        layouts=['us','gb','de','fr','es','se','no','fi','dk']
        # read from hypr config
        cur='us'; rep=25; delay=600
        try:
            txt=L.read(os.path.expanduser('~/.config/hypr/components/keyboard.lua'))
            m=re.search(r'kb_layout\s*=\s*"([^"]+)"',txt)
            if m: cur=m.group(1).split(',')[0]
            m=re.search(r'repeat_rate\s*=\s*(\d+)',txt)
            if m: rep=int(m.group(1))
            m=re.search(r'repeat_delay\s*=\s*(\d+)',txt)
            if m: delay=int(m.group(1))
        except Exception: pass
        if cur not in layouts: layouts.insert(0,cur)
        binds=[]
        try:
            btxt=L.read(os.path.expanduser('~/.config/hypr/components/binds.lua'))
            for line in btxt.splitlines():
                line=line.strip()
                m=re.match(r'hl\.bind\("([^"]+)".*exec_cmd\((.*)\)\)',line)
                if m:
                    key=m.group(1); cmd=m.group(2)
                    cmd=cmd.replace('os.getenv("HOME") .. "','~/').replace('".. "', '').replace('"','')
                    binds.append(f"{key}  →  {cmd}")
                elif line.startswith('hl.bind('):
                    binds.append(line[:140])
        except Exception: pass
        return layouts,cur,rep,delay,binds[:40]
    def _render(self, *args):
        if not args or isinstance(args[0], Exception):
            self.set_status(f"Keyboard error: {args[0] if args else 'unknown'}"); return
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        layouts,cur,rep,delay,binds = (list(args)+[[],"us",25,600,[]])[:5]
        self.layout_dd.get_model().splice(0,self.layout_dd.get_model().get_n_items(),layouts)
        if cur in layouts: self.layout_dd.set_selected(layouts.index(cur))
        for row,val in [(self.repeat,rep),(self.delay,delay)]:
            row._guard['g']=True; row._adj.set_value(val); row._val_lbl.set_text(str(int(val))); row._guard['g']=False
        self.binds.set_text('\n'.join(binds) if binds else 'No binds found')
    def _set_layout(self,v): bg(lambda: run('hyprctl','keyword','input:kb_layout',v))
    def _set_repeat(self,v): bg(lambda: run('hyprctl','keyword','input:repeat_rate',str(int(v))))
    def _set_delay(self,v): bg(lambda: run('hyprctl','keyword','input:repeat_delay',str(int(v))))


class DefaultAppsPane(MacPane):
    def build(self):
        self.search_terms=["default apps","browser","terminal","file manager","editor","xdg"]
        self.box.append(_mac_label("Default Apps","mac-title"))
        self.card=mac_card(); self.box.append(self.card)
        self.rows={}
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        cats={
            'browser': ('x-scheme-handler/http', ['firefox','zen-browser','google-chrome','chromium','brave-browser']),
            'terminal': ('', ['kitty','foot','alacritty','gnome-terminal']),
            'file_manager': ('inode/directory', ['org.kde.dolphin','dolphin','nautilus','thunar','pcmanfm']),
            'editor': ('text/plain', ['code','nvim','gedit','kate','nano']),
        }
        res={}
        for k,(mime,cands) in cats.items():
            installed=[]
            for c in cands:
                if shutil.which(c) or os.path.exists(f'/usr/share/applications/{c}.desktop') or os.path.exists(os.path.expanduser(f'~/.local/share/applications/{c}.desktop')):
                    installed.append(c)
            cur=''
            if mime:
                cur=run('xdg-mime','query','default',mime).strip().replace('.desktop','')
            res[k]={'installed':installed or cands[:1],'current':cur,'mime':mime}
        return res
    def _render(self,res):
        clear(self.card); self.rows={}
        labels={'browser':'Browser','terminal':'Terminal','file_manager':'File manager','editor':'Text editor'}
        for k,label_txt in labels.items():
            d=res.get(k,{})
            opts=d.get('installed',[])
            cur=d.get('current','')
            if cur and cur not in opts: opts=[cur]+opts
            row,dd=mac_dropdown_row(label_txt, opts or ['none'], cur if cur in opts else (opts[0] if opts else 'none'), lambda v,kk=k,m=d.get('mime'): self._set(kk,m,v))
            self.card.append(row); self.rows[k]=dd
    def _set(self,key,mime,value):
        if not value or value=='none': return
        desk=value if value.endswith('.desktop') else value+'.desktop'
        if mime: bg(lambda: run('xdg-mime','default',desk,mime))
        ms=mac_settings_load(); ms.setdefault('defaults',{})[key]=value; mac_settings_save(ms)


class StartupAppsPane(MacPane):
    def build(self):
        self.search_terms=["startup","autostart","exec-once","login apps"]
        self.box.append(_mac_label("Startup Apps","mac-title"))
        self.box.append(_mac_label("Disabling is reversible and does not delete original entries.","mac-sub",xalign=0.0))
        self.list=Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box.append(self.list)
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        ms=mac_settings_load(); disabled=set(ms.get('startup_disabled',[]))
        entries=[]
        # XDG autostart
        for d in [os.path.expanduser('~/.config/autostart'), '/etc/xdg/autostart']:
            if not os.path.isdir(d): continue
            for f in sorted(os.listdir(d)):
                if not f.endswith('.desktop'): continue
                p=os.path.join(d,f)
                name=f; execmd=''
                for line in L.read(p).splitlines():
                    if line.startswith('Name=') and name==f: name=line.split('=',1)[1]
                    if line.startswith('Exec=') and not execmd: execmd=line.split('=',1)[1]
                eid=f'xdg:{f}'
                entries.append({'id':eid,'name':name,'exec':execmd,'enabled':eid not in disabled,'source':p})
        # exec-once from hypr autostart
        ap=os.path.expanduser('~/.config/hypr/components/autostart.lua')
        try:
            for i,line in enumerate(L.read(ap).splitlines()):
                line=line.strip()
                m=re.search(r'exec_cmd\((.*)\)',line)
                if m and 'exec-once' not in line.lower() and 'hl.exec_cmd' in line:
                    cmd=m.group(1).strip()
                    eid=f'hypr:{i}:{cmd[:40]}'
                    entries.append({'id':eid,'name':cmd[:50],'exec':cmd,'enabled':eid not in disabled,'source':ap})
        except Exception: pass
        return entries
    def _render(self,entries):
        clear(self.list)
        for e in entries:
            row=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10); row.add_css_class('mac-list-row')
            labels=Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2); labels.set_hexpand(True)
            labels.append(_mac_label(e['name'],'mac-body',xalign=0.0))
            labels.append(_mac_label(e.get('exec','')[:80],'mac-sub',xalign=0.0))
            row.append(labels)
            sw=_mac_switch(e['enabled'], lambda _s,st,ee=e: self._toggle(ee,st))
            row.append(sw); self.list.append(row)
        if not entries: self.list.append(_mac_label('No startup entries found','mac-sub'))
    def _toggle(self,e,state):
        ms=mac_settings_load(); dis=set(ms.get('startup_disabled',[]))
        if state: dis.discard(e['id'])
        else: dis.add(e['id'])
        ms['startup_disabled']=sorted(dis); mac_settings_save(ms)
        # for xdg entries, create override in ~/.config/autostart with Hidden=true
        if e['id'].startswith('xdg:'):
            name=e['id'].split(':',1)[1]
            dst=os.path.expanduser(f'~/.config/autostart/{name}')
            src=e['source']
            try:
                if not state:
                    base=L.read(src) if os.path.exists(src) else '[Desktop Entry]\nType=Application\n'
                    if 'Hidden=' in base: base=re.sub(r'Hidden=.*','Hidden=true',base)
                    else: base += '\nHidden=true\n'
                    L.write(dst,base)
                else:
                    # if override exists and original is in /etc, remove override; if local, unhide
                    if os.path.exists(dst) and src.startswith('/etc'):
                        os.remove(dst)
                    elif os.path.exists(dst):
                        base=L.read(dst); base=re.sub(r'Hidden=.*','Hidden=false',base); L.write(dst,base)
            except Exception: pass
        return False


class StoragePane(MacPane):
    def build(self):
        self.search_terms=["storage","disk","cache","orphans","package cache","paru","pacman"]
        self.box.append(_mac_label("Storage","mac-title"))
        self.sub=_mac_label("","mac-sub",xalign=0.0); self.box.append(self.sub)
        self.bar=Gtk.DrawingArea(); self.bar.set_size_request(-1,22); self.bar.add_css_class('mac-storage-bar')
        self.segs=[]; self.bar.set_draw_func(self._draw); self.box.append(self.bar)
        card=mac_card()
        clear_row,clear_btn=mac_button_row("Clear package cache","Run paru -Sc in Kitty so you can confirm","Clear cache", self._clear_cache)
        orph_row,orph_btn=mac_button_row("Remove orphans","Show orphan count, then confirm in Kitty","Check & remove", self._remove_orphans)
        card.append(clear_row); card.append(orph_row)
        self.orph_status=_mac_label("",'mac-sub',xalign=0.0); card.append(self.orph_status)
        self.box.append(card)
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        df=run('df','-B1','/').splitlines(); total=used=avail=0
        if len(df)>1:
            parts=df[1].split()
            if len(parts)>=4: total,used,avail=int(parts[1]),int(parts[2]),int(parts[3])
        orphans=run('pacman','-Qdtq').strip().splitlines(); orphans=[o for o in orphans if o.strip()]
        return total,used,avail,orphans
    def _render(self, *args):
        if not args or isinstance(args[0], Exception):
            self.set_status(f"Storage error: {args[0] if args else 'unknown'}"); return
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        total,used,avail,orphans = (list(args)+[0,0,0,[]])[:4]
        if total>0:
            self.sub.set_text(f"{L.human_size(total)} ({L.human_size(avail)} Available)")
            self.segs=[(used/total,(0.39,0.62,0.98,0.95)),(avail/total,(0.65,0.65,0.70,0.35))]
            self.bar.queue_draw()
        self.orphans=orphans
        self.orph_status.set_text(f"Orphans: {len(orphans)}" + (": "+', '.join(orphans[:8])+('…' if len(orphans)>8 else '') if orphans else ''))
    def _draw(self,_a,cr,w,h):
        if w<=0 or h<=0: return
        radius=4; cr.new_sub_path(); cr.arc(w-radius,radius,radius,-math.pi/2,0); cr.arc(w-radius,h-radius,radius,0,math.pi/2); cr.arc(radius,h-radius,radius,math.pi/2,math.pi); cr.arc(radius,radius,radius,math.pi,3*math.pi/2); cr.close_path(); cr.clip()
        x=0
        for frac,color in self.segs:
            sw=max(0,frac*w); cr.set_source_rgba(*color); cr.rectangle(x,0,sw,h); cr.fill(); x+=sw
        if x<w: cr.set_source_rgba(0.5,0.5,0.55,0.25); cr.rectangle(x,0,w-x,h); cr.fill()
    def _clear_cache(self,_b):
        if shutil.which('kitty'): fire('kitty','--','sh','-c','paru -Sc; echo; read -rp "Press enter to close"')
    def _remove_orphans(self,_b):
        orphans=getattr(self,'orphans',[])
        if not orphans:
            self.orph_status.set_text('No orphans found.'); return
        cmd='echo "Orphans: {}"; echo; sudo pacman -Rns $(pacman -Qdtq); echo; read -rp "Press enter to close"'.format(len(orphans))
        if shutil.which('kitty'): fire('kitty','--','sh','-c',cmd)


class SoftwareUpdatePane(MacPane):
    def build(self):
        self.search_terms=["software update","updates","checkupdates","paru","pacman"]
        self.box.append(_mac_label("Software Update","mac-title"))
        self.count=_mac_label("Pending updates: checking...", "mac-body", xalign=0.0)
        self.last=_mac_label("Last checked: never", "mac-sub", xalign=0.0)
        self.box.append(self.count); self.box.append(self.last)
        row=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for txt,cb in [("Check for updates", lambda _b:self.refresh()), ("Update system (pacman)", self._upd_pacman), ("Update system + AUR (paru)", self._upd_paru)]:
            b=Gtk.Button(label=txt); b.add_css_class('mac-action'); b.connect('clicked', cb); row.append(b)
        self.box.append(row)
        self.box.append(self._status)
        if not shutil.which('checkupdates'):
            self._status.set_text('not available: install pacman-contrib for checkupdates')
    def on_show(self): self.refresh()
    def refresh(self):
        self.count.set_text('Pending updates: checking...')
        def work():
            if not shutil.which('checkupdates'): return None
            rc,out = run_rc('checkupdates', timeout=60)
            lines=[l for l in out.splitlines() if l.strip() and not l.lower().startswith('==>')]
            return len(lines)
        bg(work, self._render)
    def _render(self,n):
        if isinstance(n, Exception): self.count.set_text('Pending updates: error'); self._status.set_text(str(n)); return
        if n is None: self.count.set_text('Pending updates: unavailable'); return
        self.count.set_text(f'Pending updates: {n}')
        self.last.set_text('Last checked: ' + time.strftime('%Y-%m-%d %H:%M:%S'))
        self.set_status('')
    def _upd_pacman(self,_b):
        if shutil.which('kitty'): fire('kitty','--','sh','-c','sudo pacman -Syu; echo; read -rp "Press enter to close"')
    def _upd_paru(self,_b):
        if shutil.which('kitty'): fire('kitty','--','sh','-c','paru -Syu; echo; read -rp "Press enter to close"')


class ScreenRecordingPane(MacPane):
    def build(self):
        self.search_terms=["screen recording","record","fps","quality","output folder","super r"]
        self.box.append(_mac_label("Screen Recording","mac-title"))
        card=mac_card()
        ms=mac_settings_load(); rec=ms.get('recording',{})
        qrow,self.qdd=mac_dropdown_row("Quality preset", ["Good","High","Max"], rec.get('quality','Good'), self._save)
        frow,self.fdd=mac_dropdown_row("Framerate", ["30","60"], str(rec.get('fps','30')), self._save)
        card.append(qrow); card.append(frow)
        outrow,btn=mac_button_row("Output folder", rec.get('output_dir','~/Videos/Recordings'), "Choose", self._choose)
        self.out_lbl=outrow
        card.append(outrow)
        self.box.append(card)
        hint = _mac_label("Wires into Super+R via ~/.config/glass/mac-settings.json; update rec-toggle to read it.", "mac-sub", xalign=0.0)
        hint.set_wrap(True)
        self.box.append(hint)
    def _save(self,_=None):
        ms=mac_settings_load(); ms.setdefault('recording',{})
        qm=self.qdd.get_model(); fm=self.fdd.get_model()
        ms['recording']['quality']=qm.get_string(self.qdd.get_selected())
        ms['recording']['fps']=fm.get_string(self.fdd.get_selected())
        mac_settings_save(ms)
    def _choose(self,_b):
        dlg=Gtk.FileDialog(); dlg.set_title('Choose recording folder')
        def done(d,res):
            try:
                f=d.select_folder_finish(res)
                if f:
                    ms=mac_settings_load(); ms.setdefault('recording',{})['output_dir']=f.get_path(); mac_settings_save(ms)
            except Exception: pass
        dlg.select_folder(self.owner.win,None,done)


class ServerPane(MacPane):
    def build(self):
        self.search_terms=["server","jellyfin","service","port","web ui"]
        self.box.append(_mac_label("Server (Jellyfin)","mac-title"))
        self.card=mac_card(); self.status=_mac_label("Checking...","mac-body",xalign=0.0); self.status.set_wrap(True)
        self.card.append(self.status)
        row=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.toggle=Gtk.Button(label='Start/Stop'); self.toggle.add_css_class('mac-action'); self.toggle.connect('clicked',self._toggle)
        openb=Gtk.Button(label='Open Web UI'); openb.add_css_class('mac-action'); openb.connect('clicked',lambda _b: fire('xdg-open','http://localhost:8096'))
        row.append(self.toggle); row.append(openb); self.card.append(row)
        self.box.append(self.card)
        self.box.append(self._status)
    def on_show(self): self.refresh()
    def refresh(self): bg(self._work,self._render)
    def _work(self):
        exists = shutil.which('jellyfin') or os.path.exists('/usr/lib/jellyfin/bin/jellyfin') or run('systemctl','list-unit-files','jellyfin.service').strip()
        if 'jellyfin.service' not in exists and not shutil.which('jellyfin'):
            return {'installed':False}
        active=run('systemctl','is-active','jellyfin').strip()
        enabled=run('systemctl','is-enabled','jellyfin').strip()
        return {'installed':True,'active':active,'enabled':enabled}
    def _render(self,d):
        if not d.get('installed'):
            self.status.set_text('Jellyfin service not installed.'); self.toggle.set_sensitive(False); return
        self.status.set_text(f"Jellyfin: {d.get('active','unknown')} · enabled: {d.get('enabled','unknown')} · port 8096")
        self.toggle.set_label('Stop' if d.get('active')=='active' else 'Start')
        self._active=d.get('active')=='active'
    def _toggle(self,_b):
        action='stop' if getattr(self,'_active',False) else 'start'
        if shutil.which('kitty'): fire('kitty','--','sh','-c',f'sudo systemctl {action} jellyfin; echo; read -rp "Press enter to close"')
        GLib.timeout_add(2000,self.refresh)


for _f in ("pane_overrides.py", "pane_overrides2.py", "pane_overrides3.py", "pane_overrides4.py", "pane_overrides5.py"):
    try:
        exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), _f)).read())
    except Exception as _e:
        print("pane override failed:", _f, _e, flush=True)
class SettingsPopup(Popup):
    name = "settings"
    width = 980
    height = 720
    centered = True
    top = 44
    autohide = True
    always_on = False

    NAV = [
        ("item", "About This PC", "󰌢", "#8e8e93", AboutPane),
        ("sep",),
        ("item", "Wi-Fi", "󰖩", "#007aff", WifiPane),
        ("item", "Bluetooth", "󰂯", "#007aff", BluetoothPane),
        ("item", "Network", "󰛳", "#34c759", NetworkPane),
        ("sep",),
        ("item", "Sound", "󰕾", "#ff375f", SoundPane),
        ("item", "Display", "󰍹", "#5856d6", DisplayPane),
        ("item", "Battery & Power", "󰁹", "#34c759", BatteryPane),
        ("sep",),
        ("item", "Appearance", "󰏘", "#af52de", AppearancePane),
        ("item", "Wallpaper", "󰸉", "#5ac8fa", WallpaperPane),
        ("item", "Dock & Menu Bar", "󰀻", "#007aff", DockMenuPane),
        ("item", "Animations", "󰾍", "#ff9500", AnimationsPane),
        ("sep",),
        ("item", "Notifications & Focus", "󰂚", "#ff3b30", NotificationsPane),
        ("sep",),
        ("item", "Keyboard", "󰌌", "#8e8e93", KeyboardPane),
        ("item", "Default Apps", "󰏗", "#ff9500", DefaultAppsPane),
        ("item", "Startup Apps", "󰀻", "#34c759", StartupAppsPane),
        ("sep",),
        ("item", "Storage", "󰋊", "#8e8e93", StoragePane),
        ("item", "Software Update", "󰚰", "#007aff", SoftwareUpdatePane),
        ("item", "Screen Recording", "󰑋", "#ff3b30", ScreenRecordingPane),
        ("item", "Server", "󰒋", "#5856d6", ServerPane),
    ]

    def __init__(self, app):
        try:
            self.always_on = bool(L.load_settings().get("settings_always_on", False))
        except Exception:
            self.always_on = False
        self.apply_lock_state(self.always_on)
        super().__init__(app)
        self.win.add_css_class("mac-settings")
        self.win.add_css_class("glass")

    @staticmethod
    def apply_lock_state(on):
        if on:
            fire("pkill", "-x", "hypridle")
        else:
            fire("sh", "-c", "pgrep -x hypridle >/dev/null || setsid -f hypridle")

    def set_always_on(self, on):
        self.always_on = bool(on)
        self.apply_lock_state(self.always_on)

    def toggle(self, x):
        # Always-on prevents focus-loss/autohide closing, but an explicit toggle
        # (e.g. Super+I) should still close the window.
        if self.visible():
            self.hide()
            return
        super().toggle(x)

    def place(self, x):
        super().place(x)
        GLib.timeout_add(60, self.recenter)

    def recenter(self):
        usable = 1054
        margin = int(max(0, (usable - self.height) / 2))
        LS.set_margin(self.win, LS.Edge.TOP, margin)
        return False

    def build(self, root):
        self.root.set_spacing(0)
        self.root.set_size_request(self.width, self.height)
        try: self.root.remove_css_class("pad")
        except Exception: pass
        for m in ("top","bottom","start","end"):
            getattr(self.root, f"set_margin_{m}")(0)

        shell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        shell.set_vexpand(True); shell.set_hexpand(True)

        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sidebar.add_css_class("mac-sidebar")
        sidebar.set_size_request(230, -1)

        dots = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dots.set_margin_start(8); dots.set_margin_top(8); dots.set_margin_bottom(10)
        for cls, tip, cb in [("mac-close","Close", self.hide), ("mac-min","", lambda: None), ("mac-max","", lambda: None)]:
            b = Gtk.Button(); b.add_css_class("mac-traffic"); b.add_css_class(cls)
            b.set_tooltip_text(tip); b.connect("clicked", lambda _b, f=cb: f()); dots.append(b)
        sidebar.append(dots)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search")
        self.search.add_css_class("mac-search")
        self.search.set_margin_start(6); self.search.set_margin_end(6); self.search.set_margin_bottom(8)
        self.search.connect("search-changed", lambda e: self._filter(e.get_text()))
        sidebar.append(self.search)

        self.nav_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        nav_sc = Gtk.ScrolledWindow()
        nav_sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        nav_sc.set_vexpand(True); nav_sc.set_child(self.nav_box)
        sidebar.append(nav_sc)

        content_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content_wrap.add_css_class("mac-content")
        content_wrap.set_hexpand(True); content_wrap.set_vexpand(True)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        self.stack.set_vexpand(True)
        # Each pane gets its own scroller (added in _build_nav). One shared
        # scroller around the Stack made every pane scroll to the height of
        # the tallest pane and kept the old position when switching panes.
        content_wrap.append(self.stack)

        shell.append(sidebar); shell.append(content_wrap)
        root.append(shell)

        self.pages = {}; self.nav_btns = {}; self.nav_meta = []
        self._build_nav()
        self.go("About This PC", show=False)

    def _build_nav(self):
        clear(self.nav_box)
        self.nav_btns = {}; self.nav_meta = []
        for entry in self.NAV:
            kind = entry[0]
            if kind == "sep":
                sep = Gtk.Separator(); sep.add_css_class("mac-divider")
                self.nav_box.append(sep); self.nav_meta.append((sep, "sep", "", [])); continue
            _, title, icon, _color, cls = entry
            btn = Gtk.Button(); btn.add_css_class("mac-nav")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            ic = Gtk.Label(label=icon); ic.add_css_class("mac-nav-icon")
            row.append(ic)
            row.append(_mac_label(title, "mac-body", xalign=0.0, hexpand=True))
            btn.set_child(row)
            btn.connect("clicked", lambda _b, t=title: self.go(t))
            self.nav_box.append(btn)
            self.nav_btns[title] = btn

            if title == "Server":
                # hide if jellyfin not installed
                exists = shutil.which('jellyfin') or os.path.exists('/usr/lib/jellyfin/bin/jellyfin') or ('jellyfin.service' in run('systemctl','list-unit-files','jellyfin.service'))
                if not exists:
                    btn.set_visible(False)
                    self.nav_meta.append((btn, "item", title.lower(), [title.lower(),"server","jellyfin"]))
                    continue
            if title not in self.pages:
                page = cls(self)
                self.pages[title] = page
                sc = Gtk.ScrolledWindow()
                sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
                sc.set_kinetic_scrolling(False)
                sc.set_vexpand(True)
                sc.set_child(page.box)
                self.stack.add_named(sc, title)
            terms = [title.lower()] + [s.lower() for s in getattr(self.pages[title], 'search_terms', [])]
            self.nav_meta.append((btn, "item", title.lower(), terms))

    def _filter(self, text):
        q = (text or "").strip().lower()
        first = None
        for widget, kind, key, terms in self.nav_meta:
            if kind == "item":
                match = (not q) or any(q in t for t in terms)
                widget.set_visible(match)
                if match and first is None:
                    # recover title from nav_btns
                    for t,b in self.nav_btns.items():
                        if b is widget: first=t; break
            elif kind == "sep":
                widget.set_visible(not q)
        if q and first:
            self.go(first, show=True)

    def go(self, title, show=True):
        if title not in self.pages:
            return
        self.stack.set_visible_child_name(title)
        # Every pane starts at the top when opened (Bluetooth included).
        try:
            child = self.stack.get_visible_child()
            if isinstance(child, Gtk.ScrolledWindow):
                child.get_vadjustment().set_value(0.0)
        except Exception:
            pass
        for t, b in self.nav_btns.items():
            (b.add_css_class if t == title else b.remove_css_class)("selected")
        if show:
            p = self.pages[title]
            if hasattr(p, "on_show"):
                p.on_show()

    def on_show(self):
        self._filter("")
        self.search.set_text("")
        name = self.stack.get_visible_child_name() or "About This PC"
        self.go(name, show=True)

try:
    exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pane_post.py")).read())
except Exception as _e:
    print("pane_post failed:", _e, flush=True)
