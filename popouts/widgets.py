import datetime
import glob
import json
import math
import os
import random
import urllib.parse
import urllib.request

import cairo
import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

import glass as G
from glass import *
import shell_cfg as C

WTTR = os.environ.get("GLASS_WTTR_URL", "")
CACHE = os.path.expanduser("~/.cache/glass/weather.json")
CARD_W = 188
GRID_W = CARD_W * 2 + 12

ICONS = [
    ({113}, "󰖙"), ({116}, "󰖕"), ({119, 122}, "󰖐"), ({143, 248, 260}, "󰖑"),
    ({200, 386, 389, 392, 395}, "󰖓"),
    ({179, 182, 185, 227, 230, 281, 284, 311, 314, 317, 320, 323, 326, 329, 332, 335, 338,
      350, 362, 365, 368, 371, 374, 377}, "󰖘"),
]


def icon_for(code):
    for codes, glyph in ICONS:
        if code in codes:
            return glyph
    return "󰖗"


def parse_wttr(data, units="metric"):
    cur = data["current_condition"][0]
    day = data["weather"][0]
    f = "F" if units == "imperial" else "C"
    area = (data.get("nearest_area") or [{}])[0].get("areaName", [{"value": ""}])[0]["value"]
    # wttr.in names the nearest station "Nairobi Hill"; show the city itself.
    if "Nairobi" in area:
        area = "Nairobi"
    code = int(cur.get("weatherCode", 0))
    return {
        "city": area,
        "temp": int(float(cur["temp_" + f])),
        "desc": cur["weatherDesc"][0]["value"],
        "hi": int(float(day["maxtemp" + f])),
        "lo": int(float(day["mintemp" + f])),
        "icon": icon_for(code),
    }


def fetch_weather(units, location="Nairobi"):
    url = WTTR or "https://wttr.in/%s?format=j1" % urllib.parse.quote(location)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
        data = json.loads(raw)
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "wb") as f:
            f.write(raw)
        return parse_wttr(data, units)
    except Exception:
        try:
            with open(CACHE) as f:
                return parse_wttr(json.load(f), units)
        except Exception:
            return None


def cover(path, w, h):
    info = GdkPixbuf.Pixbuf.get_file_info(path)
    iw, ih = info[1], info[2]
    k = max(w / iw, h / ih)
    sw, sh = max(w, int(iw * k + 0.5)), max(h, int(ih * k + 0.5))
    pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, sw, sh, False)
    return pix.new_subpixbuf((sw - w) // 2, (sh - h) // 2, w, h)


def card(css="wcard"):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    box.add_css_class(css)
    return box


class AnalogClockCard:
    """Compact glass-housed analog clock; replaces the desktop calendar card.

    The housing comes from CSS (.wclock) so it follows the live theme and
    transparency settings. the face, numerals and hands are drawn with Cairo
    using the current theme's own colours and the wallpaper-derived accent.
    """

    def __init__(self):
        self.box = card("wclock")
        self.box.set_size_request(CARD_W, CARD_W)
        self.area = Gtk.DrawingArea()
        self.area.add_css_class("wclock-face")
        self.area.set_halign(Gtk.Align.CENTER)
        self.area.set_valign(Gtk.Align.CENTER)
        self.area.set_size_request(CARD_W - 16, CARD_W - 16)
        self.area.set_draw_func(self._draw, None)
        self.box.append(self.area)
        self.tick()
        GLib.timeout_add(1000, self.tick)

    def tick(self):
        self.area.queue_draw()
        return True

    @staticmethod
    def _rgb(text):
        c = Gdk.RGBA()
        c.parse(text)
        return c.red, c.green, c.blue

    @classmethod
    def _palette(cls):
        t = theme.TOKENS[theme.normalise(G._mode)]
        accent_rgb = getattr(G, "_rgb", None) or accent.DEFAULT
        return (cls._rgb(t["text"]), cls._rgb(t["muted"]),
                tuple(max(0, min(255, int(v))) / 255.0 for v in accent_rgb))

    def _draw(self, _area, cr, w, h, _data):
        text, muted, accent_rgb = self._palette()
        now = datetime.datetime.now()
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) / 2.0 - 3.0
        tau = 2.0 * math.pi

        # Slightly lighter face inside the glass housing, with a fine rim.
        cr.set_source_rgba(*text, 0.055)
        cr.arc(cx, cy, radius, 0, tau)
        cr.fill()
        cr.set_source_rgba(*text, 0.20)
        cr.set_line_width(1.0)
        cr.arc(cx, cy, radius - 0.5, 0, tau)
        cr.stroke()
        # Restrained inner highlight, like light catching the glass edge.
        cr.set_source_rgba(*text, 0.10)
        cr.set_line_width(1.0)
        cr.arc(cx, cy, radius - 4.0, math.pi * 1.08, math.pi * 1.72)
        cr.stroke()

        # Minute ticks; every fifth mark is longer and brighter.
        for i in range(60):
            a = i * tau / 60.0 - math.pi / 2.0
            major = i % 5 == 0
            r1 = radius - (13.0 if major else 6.0)
            r2 = radius - 3.0
            cr.set_source_rgba(*(text if major else muted), 0.78 if major else 0.38)
            cr.set_line_width(1.6 if major else 0.8)
            cr.move_to(cx + math.cos(a) * r1, cy + math.sin(a) * r1)
            cr.line_to(cx + math.cos(a) * r2, cy + math.sin(a) * r2)
            cr.stroke()

        # Numerals 1-12, centered on each hour position.
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(13)
        for n in range(1, 13):
            a = n * tau / 12.0 - math.pi / 2.0
            r = radius - 29.0
            x = cx + math.cos(a) * r
            y = cy + math.sin(a) * r
            s = str(n)
            ext = cr.text_extents(s)
            cr.set_source_rgba(*text, 0.92)
            cr.move_to(x - ext.width / 2.0 - ext.x_bearing, y - ext.height / 2.0 - ext.y_bearing)
            cr.show_text(s)

        def hand(value, maximum, length, width, colour, alpha):
            a = value / maximum * tau - math.pi / 2.0
            dx, dy = math.cos(a), math.sin(a)
            cr.set_source_rgba(*colour, alpha)
            cr.set_line_width(width)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(cx - dx * 3.5, cy - dy * 3.5)
            cr.line_to(cx + dx * length, cy + dy * length)
            cr.stroke()

        hour = (now.hour % 12) + now.minute / 60.0 + now.second / 3600.0
        minute = now.minute + now.second / 60.0
        second = now.second + now.microsecond / 1000000.0
        hand(hour, 12, radius * 0.46, 3.2, text, 0.96)
        hand(minute, 60, radius * 0.66, 2.2, text, 0.90)
        hand(second, 60, radius * 0.78, 1.2, accent_rgb, 0.95)

        cr.set_source_rgba(*accent_rgb, 1.0)
        cr.arc(cx, cy, 3.0, 0, tau)
        cr.fill()
        cr.set_source_rgba(*text, 0.55)
        cr.arc(cx, cy, 1.4, 0, tau)
        cr.fill()


class WeatherCard:
    def __init__(self, units, location="Nairobi"):
        self.units = units
        self.location = location
        self.box = card()
        self.box.set_size_request(CARD_W, CARD_W)
        self.city = label("Weather", "wcity")
        self.city.set_ellipsize(Pango.EllipsizeMode.END)
        self.temp = label("--°", "wtemp")
        self.icon = label("󰖐", "wicon")
        self.desc = label("", "wcond")
        self.desc.set_ellipsize(Pango.EllipsizeMode.END)
        self.hl = label("", "wcond")
        for w in (self.city, self.temp):
            self.box.append(w)
        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        self.box.append(spacer)
        self.box.append(self.icon)
        self.box.append(self.desc)
        self.box.append(self.hl)
        self.refresh()
        GLib.timeout_add_seconds(1200, self.tick)

    def tick(self):
        self.refresh()
        return True

    def refresh(self):
        bg(lambda: fetch_weather(self.units, self.location), self.apply)

    def apply(self, w):
        if not w:
            self.desc.set_text("No weather data")
            return
        self.city.set_text(w["city"] or "Weather")
        self.temp.set_text(f"{w['temp']}°")
        self.icon.set_text(w["icon"])
        self.desc.set_text(w["desc"])
        self.hl.set_text(f"H:{w['hi']}°  L:{w['lo']}°")


class PhotoCard:
    def __init__(self, folder):
        self.files = []
        for ext in ("jpg", "jpeg", "png", "webp"):
            self.files += glob.glob(os.path.join(folder, "*." + ext)) + glob.glob(os.path.join(folder, "*." + ext.upper()))
        self.box = None
        if not self.files:
            return
        self.box = card("wphoto")
        self.pic = Gtk.Picture()
        self.pic.set_size_request(GRID_W, 150)
        self.pic.set_can_shrink(False)
        self.pic.set_content_fit(Gtk.ContentFit.COVER)
        self.pic.set_overflow(Gtk.Overflow.HIDDEN)
        self.pic.add_css_class("wphotoimg")
        self.box.append(self.pic)
        self.box.set_overflow(Gtk.Overflow.HIDDEN)
        self.next()
        GLib.timeout_add_seconds(900, self.tick)

    def tick(self):
        self.next()
        return True

    def next(self):
        path = random.choice(self.files)

        def load():
            try:
                return cover(path, GRID_W, 150)
            except Exception:
                return None

        bg(load, lambda pix: self.pic.set_paintable(Gdk.Texture.new_for_pixbuf(pix)) if pix is not None else None)


class Widgets:
    def __init__(self, app):
        self.win = None
        cfg = C.load()["widgets"]
        if not cfg.get("enabled", True):
            return
        win = Gtk.ApplicationWindow(application=app)
        win.add_css_class("widgets")
        LS.init_for_window(win)
        LS.set_namespace(win, "glass-widget")
        LS.set_layer(win, LS.Layer.BOTTOM)
        LS.set_anchor(win, LS.Edge.TOP, True)
        LS.set_anchor(win, LS.Edge.LEFT, True)
        LS.set_margin(win, LS.Edge.TOP, int(cfg.get("margin_top", 8)))
        LS.set_margin(win, LS.Edge.LEFT, int(cfg.get("margin_left", 8)))
        LS.set_keyboard_mode(win, LS.KeyboardMode.NONE)

        grid = Gtk.Grid()
        grid.set_row_spacing(12)
        grid.set_column_spacing(12)
        self.clock = AnalogClockCard()
        self.wx = WeatherCard(cfg.get("units", "metric"), cfg.get("location", "Nairobi"))
        grid.attach(self.clock.box, 0, 0, 1, 1)
        grid.attach(self.wx.box, 1, 0, 1, 1)
        self.photo = PhotoCard(os.path.expanduser(cfg.get("photo_dir", "~/Pictures/widgets")))
        if self.photo.box is not None:
            grid.attach(self.photo.box, 0, 1, 2, 1)
        win.set_child(grid)
        self.win = win
        win.present()

    def set_enabled(self, on):
        if self.win is None:
            return
        if on:
            self.win.present()
        else:
            self.win.set_visible(False)
