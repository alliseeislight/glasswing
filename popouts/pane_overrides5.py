# Overrides batch 5: dock auto-hide switch, engine dropdown, hide delay in both configs.
import os

import shell_cfg as _SC
from gi.repository import Gtk

from glass import fire

_GLASS_DOCK = os.path.expanduser("~/.local/bin/glasswing-dock")
_POPUP_SH = os.path.expanduser("~/.config/hypr/scripts/popouts/popup.sh")


class DockMenuPane(DockMenuPane):
    def build(self):
        super().build()
        self._beh_guard = False
        d = _SC.load().get("dock", {})
        beh = mac_card()
        row, self.auto_sw = mac_toggle_row("Auto-hide dock", "Hide the dock when the mouse leaves it", bool(d.get("autohide", True)), self._set_autohide)
        beh.append(row)
        eng = "Rust" if d.get("engine", "python") == "rust" else "Python"
        erow, self.eng_dd = mac_dropdown_row("Dock engine", ["Python", "Rust"], eng, self._set_engine, "Switching restarts the dock")
        beh.append(erow)
        self.beh_status = _mac_label("", "mac-sub", xalign=0.0)
        beh.append(self.beh_status)
        title = self.box.get_first_child()
        card = title.get_next_sibling()
        self.box.insert_child_after(beh, card)

    def on_show(self):
        super().on_show()
        d = _SC.load().get("dock", {})
        self._beh_guard = True
        try:
            self.auto_sw.set_active(bool(d.get("autohide", True)))
            self.eng_dd.set_selected(1 if d.get("engine", "python") == "rust" else 0)
        finally:
            self._beh_guard = False

    def _set_autohide(self, _s, state):
        if self._beh_guard:
            return False
        cfg = _SC.load()
        cfg.setdefault("dock", {})["autohide"] = bool(state)
        _SC.save(cfg)
        dock = getattr(self.owner.app, "dock", None)
        if dock is not None:
            dock.autohide = bool(state)
            if not state:
                show = getattr(dock, "show_dock", None)
                if callable(show):
                    try:
                        show()
                    except Exception:
                        pass
        self.beh_status.set_text("Auto-hide " + ("on" if state else "off"))
        return False

    def _set_hide_delay(self, v):
        super()._set_hide_delay(v)
        cfg = _SC.load()
        cfg.setdefault("dock", {})["hide_delay"] = float(v)
        _SC.save(cfg)

    def _set_engine(self, name):
        if self._beh_guard or name not in ("Python", "Rust"):
            return
        want = name.lower()
        cfg = _SC.load()
        if cfg.get("dock", {}).get("engine", "python") == want:
            return
        if want == "rust" and not os.path.exists(_GLASS_DOCK):
            self.beh_status.set_text("The Rust dock is not installed at ~/.local/bin/glasswing-dock")
            self._beh_guard = True
            self.eng_dd.set_selected(0)
            self._beh_guard = False
            return
        if not os.path.exists(_POPUP_SH):
            self.beh_status.set_text("popup.sh was not found, cannot restart the dock")
            return
        cfg.setdefault("dock", {})["engine"] = want
        _SC.save(cfg)
        self.beh_status.set_text("Restarting the dock...")
        start = ("sleep 1; setsid -f " + _GLASS_DOCK) if want == "rust" else ""
        cmd = "pkill -x glasswing-dock; pkill -f '[g]lassd.py'; sleep 0.5; " + _POPUP_SH + " daemon; " + start
        fire("setsid", "-f", "sh", "-c", cmd)
