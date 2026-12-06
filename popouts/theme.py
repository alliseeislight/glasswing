"""One set of values per background mode, used by the launcher and widgets.

The CSS here is appended to glass.CSS by glass.apply_css(), so it can be
reloaded at runtime simply by calling glass.set_theme(mode).
"""

import json
import os
import re

MODES = ("light", "glass", "dark")
MAC_SETTINGS = os.path.expanduser("~/.config/glass/mac-settings.json")


def _appearance():
    """Live transparency / blur from the Appearance pane (defaults = no change)."""
    try:
        with open(MAC_SETTINGS) as f:
            ap = json.load(f).get("appearance", {})
        trans = max(0.05, min(1.0, float(ap.get("transparency", 1.0))))
        blur = max(0.0, min(1.0, float(ap.get("blur", 1.0))))
        return trans, blur
    except Exception:
        return 1.0, 1.0


def _alpha(color, factor):
    m = re.fullmatch(r"rgba\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\)", color)
    if not m:
        return color
    r, g, b, a = m.groups()
    return "rgba(%s,%s,%s,%.3f)" % (r, g, b, max(0.0, min(1.0, float(a) * factor)))


def _blur_radius(value, factor):
    m = re.match(r"blur\(\s*([\d.]+)px\s*\)", value)
    if not m:
        return value
    return "blur(%.1fpx)" % (float(m.group(1)) * factor) + value[m.end():]

TOKENS = {
    # Frosted white, dark labels.
    "light": {
        "panel_bg": "rgba(255,255,255,0.72)",
        "panel_image": ("linear-gradient(155deg, rgba(255,255,255,0.94), "
                        "rgba(246,248,253,0.58) 55%, rgba(255,255,255,0.84))"),
        "panel_border": "rgba(255,255,255,0.95)",
        "panel_blur": "blur(24px) saturate(1.35)",
        "text": "rgba(22,24,32,0.96)",
        "muted": "rgba(22,24,32,0.54)",
        "field_bg": "rgba(255,255,255,0.66)",
        "field_border": "rgba(0,0,0,0.10)",
        "field_focus": "rgba(0,0,0,0.26)",
        "hover": "rgba(22,24,32,0.12)",
        "selected": "rgba(22,24,32,0.18)",
        "tile_bg": "rgba(22,24,32,0.045)",
        "today_text": "#ffffff",
        "dim": "rgba(22,24,32,0.28)",
    },
    # Exactly the old glass surface.
    "glass": {
        "panel_bg": "rgba(20,22,32,0.42)",
        "panel_image": ("linear-gradient(155deg, rgba(255,255,255,0.20), "
                        "rgba(255,255,255,0.04) 55%, rgba(255,255,255,0.10))"),
        "panel_border": "rgba(255,255,255,0.28)",
        "panel_blur": "blur(18px) saturate(1.2)",
        "text": "rgba(255,255,255,0.96)",
        "muted": "rgba(255,255,255,0.60)",
        "field_bg": "rgba(255,255,255,0.12)",
        "field_border": "rgba(255,255,255,0.22)",
        "field_focus": "rgba(255,255,255,0.42)",
        "hover": "rgba(255,255,255,0.16)",
        "selected": "rgba(255,255,255,0.18)",
        "tile_bg": "rgba(255,255,255,0.08)",
        "today_text": "#101218",
        "dim": "rgba(255,255,255,0.26)",
    },
    # Near-black translucent, white labels.
    "dark": {
        "panel_bg": "rgba(10,12,16,0.82)",
        "panel_image": ("linear-gradient(155deg, rgba(255,255,255,0.09), "
                        "rgba(255,255,255,0.015) 55%, rgba(255,255,255,0.05))"),
        "panel_border": "rgba(255,255,255,0.14)",
        "panel_blur": "blur(20px) saturate(1.15)",
        "text": "rgba(255,255,255,0.95)",
        "muted": "rgba(255,255,255,0.55)",
        "field_bg": "rgba(255,255,255,0.07)",
        "field_border": "rgba(255,255,255,0.14)",
        "field_focus": "rgba(255,255,255,0.32)",
        "hover": "rgba(255,255,255,0.16)",
        "selected": "rgba(255,255,255,0.18)",
        "tile_bg": "rgba(255,255,255,0.05)",
        "today_text": "#101218",
        "dim": "rgba(255,255,255,0.24)",
    },
}


def normalise(mode):
    return mode if mode in TOKENS else "glass"


def css(mode):
    """Return the GTK CSS for one mode. All values come from TOKENS[mode]."""
    t = TOKENS[normalise(mode)]
    css_text = f"""
/* ---- background mode: {normalise(mode)} ---- */
.launcher-card {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  backdrop-filter: {t['panel_blur']};
  border: 1px solid {t['panel_border']};
  border-radius: 30px;
  box-shadow: inset 0 1px 0 @glass_accent_mid;
  color: {t['text']};
}}
window.launcher-catcher {{ background: transparent; border: none; box-shadow: none; }}
.launcher-root {{ padding: 16px 20px 18px 20px; }}
.launcher-head {{ margin-bottom: 12px; }}
.launcher-title {{ color: {t['text']}; font-size: 14px; font-weight: 600; }}
.launcher-search {{
  background-color: {t['field_bg']};
  color: {t['text']};
  border: 1px solid {t['field_border']};
  border-radius: 999px;
  padding: 7px 16px;
  min-height: 26px;
  box-shadow: none;
  outline: none;
}}
.launcher-search image {{ color: {t['muted']}; }}
.launcher-search:focus,
.launcher-search:focus-within {{
  border: 1px solid {t['field_focus']};
  box-shadow: none;
  outline: none;
}}
.launcher-search placeholder {{ color: {t['muted']}; }}
.launcher-scroll {{
  min-height: 460px;
}}
.launcher-scroll scrollbar {{ opacity: 0; min-width: 0; min-height: 0; }}
.app-flow {{ border-radius: 20px; }}
/* Keep GTK's default blue FlowBox selection from painting past a single app tile.
   The per-tile highlight below is the only selection effect we want. */
.app-flow flowboxchild,
.app-flow flowboxchild:selected,
.app-flow flowboxchild:focus {{
  background: none;
  background-color: transparent;
  border: none;
  box-shadow: none;
  outline: none;
  padding: 0;
  margin: 0;
  min-width: 0;
  min-height: 0;
}}
.app-tile {{
  background-color: transparent;
  background-image: none;
  border: 1px solid transparent;
  border-radius: 16px;
  box-shadow: none;
  color: {t['text']};
  padding: 8px 4px 8px 4px;
  min-width: 104px;
  min-height: 96px;
  transition: transform 120ms ease;
  outline: none;
}}
/* No selection or hover highlight on app tiles — search results stay plain. */
.app-tile:hover {{ background-color: transparent; }}
.app-tile:checked,
.app-tile.selected {{
  background-color: transparent;
  background-image: none;
  border-color: transparent;
  box-shadow: none;
  outline: none;
}}
.app-tile image {{
  min-width: 56px;
  min-height: 56px;
  border-radius: 14px;
  transition: transform 120ms ease;
}}
.app-tile:hover image {{ transform: scale(1.04); }}
.app-name {{
  color: {t['text']};
  font-size: 13px;
  font-weight: 500;
}}
.app-name.dim {{ color: {t['muted']}; }}
.launcher-empty {{ color: {t['muted']}; font-size: 13px; }}

/* ---- desktop widgets follow the same background mode ---- */
window.widgets {{ background: transparent; }}
.wcard, .wphoto {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  backdrop-filter: {t['panel_blur']};
  border: 1px solid {t['panel_border']};
  border-radius: 28px;
  box-shadow: inset 0 1px 0 @glass_accent_mid;
  color: {t['text']};
}}
.wcard {{ padding: 14px 16px; }}
.wphoto {{ padding: 0; }}
.wphotoimg {{ border-radius: 28px; }}
/* Analog clock: same glass housing as the other widgets, with restrained
   depth and a delicate edge highlight so it reads as a floating object. */
.wclock {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  backdrop-filter: {t['panel_blur']};
  border: 1px solid {t['panel_border']};
  border-radius: 28px;
  box-shadow: inset 0 1px 0 @glass_accent_mid, inset 0 -1px 0 rgba(0,0,0,0.18), 0 8px 24px rgba(0,0,0,0.22);
  color: {t['text']};
  padding: 8px;
}}
.wclock-face {{ min-width: 172px; min-height: 172px; }}
label.wmonth {{ color: @glass_accent; font-size: 12px; font-weight: bold; margin-bottom: 4px; }}
label.wk2 {{ color: {t['muted']}; font-size: 10px; font-weight: bold; min-width: 20px; }}
label.wday {{
  color: {t['text']};
  font-size: 11px;
  min-width: 20px;
  min-height: 20px;
  border-radius: 20px;
}}
label.wday.dim {{ color: {t['dim']}; }}
label.wday.today {{
  background-color: @glass_accent;
  color: {t['today_text']};
  font-weight: bold;
}}
label.wcity {{ color: {t['text']}; font-size: 14px; font-weight: bold; }}
label.wtemp {{ color: {t['text']}; font-size: 44px; font-weight: 300; }}
label.wicon {{ color: {t['text']}; font-size: 24px; }}
label.wcond {{ color: {t['muted']}; font-size: 12px; }}

/* ---- dock follows the same background mode ---- */
window.dock {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  backdrop-filter: {t['panel_blur']};
  border: 1px solid {t['panel_border']};
  border-radius: 26px;
  box-shadow: inset 0 1px 0 @glass_accent_mid;
}}
.dockpad {{ padding: 8px 12px 6px 12px; }}
window.dock.vertical .dockpad {{ padding: 12px 8px; }}
button.dockbtn {{
  background: transparent;
  background-image: none;
  border: none;
  box-shadow: none;
  padding: 4px;
  border-radius: 14px;
  min-width: 52px;
  min-height: 52px;
  transition: background-color 120ms ease;
}}
button.dockbtn:hover {{ background-color: {t['hover']}; }}
.dockdot {{
  background-color: {t['text']};
  min-width: 4px;
  min-height: 4px;
  border-radius: 4px;
}}
separator.docksep {{
  min-width: 1px;
  min-height: 34px;
  background-color: {t['muted']};
  margin: 10px 6px;
}}
window.dock.vertical separator.docksep {{
  min-width: 34px;
  min-height: 1px;
  margin: 6px 10px;
}}

/* ---- every glass popup follows the same background mode ---- */
window.glass {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  backdrop-filter: {t['panel_blur']};
  border: 1px solid {t['panel_border']};
  border-radius: 28px;
  box-shadow: inset 0 1px 0 @glass_accent_mid;
  color: {t['text']};
}}
label.title, label.big, label.plain {{ color: {t['text']}; }}
label.sec {{ color: @glass_accent; }}
label.dimtext, label.pct {{ color: {t['muted']}; }}
button.mute, button.dev, button.foot, button.nav {{ color: {t['muted']}; }}
button.dev:hover, button.foot:hover, button.nav:hover {{ background-color: {t['hover']}; }}
button.dev.current {{
  background-color: @glass_accent_soft;
  color: {t['text']};
}}
button.chip {{
  background-color: {t['field_bg']};
  color: {t['text']};
  border-color: {t['field_border']};
}}
button.chip:hover {{ background-color: {t['hover']}; }}
button.chip.current {{
  background-color: @glass_accent_soft;
  color: {t['text']};
  border-color: @glass_accent_mid;
}}
separator {{ background-color: {t['panel_border']}; }}
switch {{
  background-color: {t['field_bg']};
  border-color: {t['field_border']};
}}
switch:checked {{ background-color: @glass_accent; }}
entry {{
  background-color: {t['field_bg']};
  color: {t['text']};
  border-color: {t['field_border']};
}}
entry:focus {{ border-color: {t['field_focus']}; }}
scale trough, progressbar trough {{
  background-color: {t['field_bg']};
  border-color: {t['field_border']};
}}
.notes-scrolled {{
  background-color: {t['field_bg']};
  border-color: {t['field_border']};
}}
.notes-textview {{ color: {t['text']}; }}
.thumbbox {{ background-color: {t['tile_bg']}; }}
button.thumbbtn:hover {{ background-color: {t['hover']}; }}
label.videobadge {{
  color: {t['text']};
  background-color: {t['field_bg']};
  border-color: {t['field_border']};
}}
label.osdicon {{ color: {t['text']}; }}
window.glass.osd {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  backdrop-filter: {t['panel_blur']};
  border: 1px solid {t['panel_border']};
  border-radius: 40px;
  box-shadow: inset 0 1px 0 @glass_accent_mid;
}}
.statgraph {{
  background-color: {t['field_bg']};
  border-color: {t['field_border']};
}}
label.wk {{ color: {t['muted']}; }}
label.day {{ color: {t['text']}; }}
label.day.dim {{ color: {t['dim']}; }}
label.day.today {{
  background-color: @glass_accent;
  color: {t['today_text']};
}}
label.month {{ color: @glass_accent; }}
label.year {{ color: {t['muted']}; }}
button.swatch {{ border-color: {t['field_border']}; }}
button.swatch.on {{ border-color: {t['text']}; }}
.notes-textview:focus {{ background-color: {t['hover']}; }}
.preview {{
  background-color: {t['field_bg']};
  border-color: {t['field_border']};
}}

/* ---- macOS-style Settings window, glass variant ---- */
window.mac-settings {{
  background-color: {t['panel_bg']};
  background-image: {t['panel_image']};
  border: 1px solid {t['panel_border']};
  border-radius: 20px;
  box-shadow: 0 24px 60px rgba(0,0,0,0.30), inset 0 1px 0 @glass_accent_mid;
  color: {t['text']};
}}
window.mac-settings * {{ font-family: Inter, "SF Pro Text", "SF Pro Display", sans-serif; }}
window.mac-settings .mac-sidebar {{
  background-color: rgba(255,255,255,0.03);
  background-image: linear-gradient(180deg, rgba(255,255,255,0.08), rgba(255,255,255,0.02));
  border-right: 1px solid {t['panel_border']};
  padding: 12px 10px 12px 10px;
}}
window.mac-settings .mac-content {{ background: transparent; padding: 24px 28px; }}
window.mac-settings label, window.mac-settings button {{ color: {t['text']}; }}
window.mac-settings label.mac-sec {{ font-size: 11px; font-weight: 700; color: {t['muted']}; margin: 8px 8px 4px 8px; letter-spacing: 0.5px; }}
window.mac-settings label.mac-title {{ font-size: 28px; font-weight: 500; color: {t['text']}; }}
window.mac-settings label.mac-heading {{ font-size: 16px; font-weight: 700; color: {t['text']}; margin-top: 8px; }}
window.mac-settings label.mac-sub {{ font-size: 12px; color: {t['muted']}; }}
window.mac-settings label.mac-body {{ font-size: 13px; color: {t['text']}; }}
window.mac-settings label.mac-big {{ font-size: 30px; font-weight: 500; color: {t['text']}; }}
window.mac-settings .mac-search {{
  background-color: {t['field_bg']};
  border: 1px solid {t['field_border']};
  border-radius: 10px;
  padding: 4px 10px;
  min-height: 30px;
  color: {t['text']};
  box-shadow: none;
}}
window.mac-settings .mac-search:focus {{ border-color: @glass_accent_mid; box-shadow: 0 0 0 3px @glass_accent_soft; }}
window.mac-settings button.mac-nav {{
  background: transparent; background-image:none; border: none; box-shadow: none; border-radius: 10px; padding: 6px 8px; min-height: 36px;
}}
window.mac-settings button.mac-nav:hover {{ background-color: {t['hover']}; }}
window.mac-settings button.mac-nav.selected {{ background-color: @glass_accent_soft; border: 1px solid @glass_accent_mid; }}
window.mac-settings .mac-nav-icon {{
  min-width: 20px; min-height: 20px; color: #ffffff; font-size: 17px; font-weight: 400;
  background: none; background-image: none; border: none; border-radius: 0;
  box-shadow: none; padding: 0; margin: 0;
}}
window.mac-settings .mac-traffic {{ min-width: 12px; min-height: 12px; border-radius: 12px; padding: 0; border: 1px solid rgba(0,0,0,0.12); box-shadow: none; }}
window.mac-settings button.mac-close {{ background-color: #ff5f57; background-image:none; }}
window.mac-settings button.mac-min {{ background-color: #febc2e; background-image:none; }}
window.mac-settings button.mac-max {{ background-color: #28c840; background-image:none; }}
window.mac-settings .mac-card {{ background-color: {t['tile_bg']}; border: 1px solid {t['field_border']}; border-radius: 14px; padding: 14px 16px; }}
window.mac-settings .mac-row {{ padding: 8px 0; }}
window.mac-settings button.mac-action {{
  background-color: {t['field_bg']}; background-image:none; border: 1px solid {t['field_border']}; border-radius: 8px;
  padding: 4px 12px; min-height: 28px; box-shadow: none; color: {t['text']}; font-size: 12px;
}}
window.mac-settings button.mac-action:hover {{ background-color: {t['hover']}; border-color: @glass_accent_mid; }}
window.mac-settings switch {{ background-color: rgba(255,255,255,0.18); background-image:none; border: 1px solid {t['field_border']}; border-radius: 14px; min-width: 44px; min-height: 26px; }}
window.mac-settings switch:checked {{ background-color: @glass_accent; background-image:none; border-color: @glass_accent_mid; }}
window.mac-settings switch slider {{ background-image: none; background-color: #ffffff; min-width: 20px; min-height: 20px; margin: 2px; border-radius: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.35); border:none; }}
window.mac-settings separator {{ background-color: {t['panel_border']}; min-height: 1px; margin: 4px 8px; }}
window.mac-settings .mac-divider {{ margin: 8px 6px; }}
window.mac-settings entry, window.mac-settings .mac-entry {{ background-color: {t['field_bg']}; color: {t['text']}; border: 1px solid {t['field_border']}; border-radius: 8px; box-shadow:none; }}
window.mac-settings entry:focus {{ border-color: @glass_accent_mid; }}
window.mac-settings scrolledwindow {{ background: transparent; }}
window.mac-settings .mac-list-row {{ padding: 8px 10px; border-radius: 10px; }}
window.mac-settings .mac-list-row:hover {{ background-color: {t['hover']}; }}
window.mac-settings .mac-storage-bar {{ background-color: rgba(255,255,255,0.12); border-radius: 6px; }}
"""
    trans, blur = _appearance()
    if trans != 1.0:
        for key in ("panel_bg", "field_bg", "tile_bg"):
            css_text = css_text.replace(t[key], _alpha(t[key], trans))
    if blur != 1.0:
        css_text = css_text.replace(t["panel_blur"], _blur_radius(t["panel_blur"], blur))
    return css_text
