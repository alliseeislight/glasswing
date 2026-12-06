# Overrides batch 4: Login Screen tab (login manager avatar + password).
import getpass
import os
import subprocess
import tempfile
import threading

import glass as _glass
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from glass import clear

FACES_DIR = "/usr/share/sddm/faces"
LOGIN_USER = getpass.getuser()
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def _sq_pixbuf(path, size):
    fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
    if not w or not h:
        raise ValueError("unsupported image")
    s = max(size / w, size / h)
    nw = max(size, int(w * s + 0.5))
    nh = max(size, int(h * s + 0.5))
    pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, nw, nh, False)
    x = max(0, (pix.get_width() - size) // 2)
    y = max(0, (pix.get_height() - size) // 2)
    return pix.new_subpixbuf(x, y, min(size, pix.get_width()), min(size, pix.get_height())).copy()


def _sudo_run(pw, args, extra=""):
    try:
        p = subprocess.run(
            ["sudo", "-S", "-p", ""] + list(args),
            input=pw + "\n" + extra, capture_output=True, text=True,
            env=_glass.ENV, timeout=60,
        )
        return p.returncode, (p.stdout + p.stderr)
    except Exception as e:
        return 1, str(e)


def _wrong_pw(out):
    low = out.lower()
    return "incorrect password" in low or "no password was provided" in low or "try again" in low


class LoginScreenPane(MacPane):
    def build(self):
        self.search_terms = ["login", "login screen", "login manager", "sddm", "avatar", "profile picture", "pfp", "password"]
        self._busy = False
        self._sel = None
        self._tiles = {}
        self._gen = 0

        self.box.append(_mac_label("Login Screen", "mac-title"))
        intro = _mac_label("This is your SDDM login manager, the screen you see when the computer starts.", "mac-sub", xalign=0.0)
        intro.set_wrap(True)
        self.box.append(intro)

        mac_section(self.box, "Profile picture")
        card = mac_card()
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.preview = Gtk.Picture()
        self.preview.set_size_request(96, 96)
        self.preview.set_can_shrink(True)
        self.preview.add_css_class("thumb")
        self.preview.set_overflow(Gtk.Overflow.HIDDEN)
        top.append(self.preview)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        info.set_valign(Gtk.Align.CENTER)
        info.append(_mac_label("Shown on the login screen", "mac-body", xalign=0.0))
        self.sel_lbl = _mac_label("Pick a picture below", "mac-sub", xalign=0.0)
        info.append(self.sel_lbl)
        top.append(info)
        card.append(top)

        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(6)
        self.flow.set_min_children_per_line(3)
        self.flow.set_column_spacing(8)
        self.flow.set_row_spacing(8)
        self.flow.set_homogeneous(True)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_min_content_height(300)
        sc.set_max_content_height(300)
        sc.set_child(self.flow)
        card.append(sc)

        self.set_btn = Gtk.Button(label="Set as login picture")
        self.set_btn.add_css_class("mac-action")
        self.set_btn.set_halign(Gtk.Align.START)
        self.set_btn.set_sensitive(False)
        self.set_btn.connect("clicked", self._on_set_click)
        card.append(self.set_btn)
        self.av_rev, self.av_pw = self._make_pw_row("Enter your password to write to the login screen", self._go_avatar)
        card.append(self.av_rev)
        self.av_status = _mac_label("", "mac-sub", xalign=0.0)
        self.av_status.set_wrap(True)
        card.append(self.av_status)
        self.box.append(card)

        mac_section(self.box, "Password")
        pcard = mac_card()
        note = _mac_label("SDDM has no password of its own. It uses your Linux account password, so this also changes your sudo and terminal password.", "mac-sub", xalign=0.0)
        note.set_wrap(True)
        pcard.append(note)
        self.pw_cur = self._entry()
        self.pw_new = self._entry()
        self.pw_new2 = self._entry()
        pcard.append(mac_row("Current password", None, self.pw_cur))
        pcard.append(mac_row("New password", None, self.pw_new))
        pcard.append(mac_row("Confirm new password", None, self.pw_new2))
        self.pw_btn = Gtk.Button(label="Change password")
        self.pw_btn.add_css_class("mac-action")
        self.pw_btn.set_halign(Gtk.Align.START)
        self.pw_btn.connect("clicked", self._change_pw)
        pcard.append(self.pw_btn)
        self.pw_status = _mac_label("", "mac-sub", xalign=0.0)
        self.pw_status.set_wrap(True)
        pcard.append(self.pw_status)
        self.box.append(pcard)
        self.box.append(self._status)

    def _entry(self):
        e = Gtk.PasswordEntry()
        e.set_show_peek_icon(True)
        e.set_size_request(240, -1)
        return e

    def _make_pw_row(self, hint, on_go):
        rev = Gtk.Revealer()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(_mac_label(hint, "mac-sub", xalign=0.0))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_hexpand(True)
        entry.connect("activate", lambda _e: on_go())
        go = Gtk.Button(label="Apply")
        go.add_css_class("mac-action")
        go.connect("clicked", lambda _b: on_go())
        row.append(entry)
        row.append(go)
        box.append(row)
        rev.set_child(box)
        return rev, entry

    # ------------------------------------------------------------- avatar
    def on_show(self):
        self._refresh_preview()
        self._gen += 1
        gen = self._gen
        clear(self.flow)
        self._tiles = {}
        jobs = []
        for p in self._candidates():
            btn = Gtk.Button()
            btn.add_css_class("thumbbtn")
            pic = Gtk.Picture()
            pic.set_size_request(80, 80)
            pic.set_can_shrink(True)
            pic.add_css_class("thumb")
            pic.set_overflow(Gtk.Overflow.HIDDEN)
            btn.set_child(pic)
            btn.connect("clicked", lambda _b, pp=p: self._pick(pp))
            self.flow.append(btn)
            self._tiles[p] = btn
            jobs.append((p, pic))
        threading.Thread(target=self._thumb_worker, args=(jobs, gen), daemon=True).start()

    def _candidates(self):
        home = os.path.expanduser("~")
        folder = os.path.join(home, "Pictures", "pics", "pfp's")
        found = []
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for f in sorted(files):
                low = f.lower()
                if low.endswith(IMG_EXTS) or low.endswith(".gif"):
                    found.append(os.path.join(root, f))
        if not found:
            face = os.path.join(home, ".face")
            if os.path.isfile(face):
                found.append(face)
        return found

    def _thumb_worker(self, jobs, gen):
        for path, pic in jobs:
            if gen != self._gen:
                return
            try:
                pix = _sq_pixbuf(path, 80)
            except Exception:
                continue
            GLib.idle_add(self._set_thumb, pic, pix, gen)

    def _set_thumb(self, pic, pix, gen):
        if gen == self._gen:
            pic.set_paintable(Gdk.Texture.new_for_pixbuf(pix))
        return False

    def _refresh_preview(self):
        for p in (FACES_DIR + "/" + LOGIN_USER + ".face.icon", FACES_DIR + "/.face.icon"):
            if os.path.exists(p):
                try:
                    self.preview.set_paintable(Gdk.Texture.new_for_pixbuf(_sq_pixbuf(p, 96)))
                    return
                except Exception:
                    continue

    def _pick(self, path):
        self._sel = path
        for p, b in self._tiles.items():
            (b.add_css_class if p == path else b.remove_css_class)("on")
        self.sel_lbl.set_text("Selected: " + os.path.basename(path))
        self.set_btn.set_sensitive(True)

    def _on_set_click(self, _b):
        if not self._sel:
            return
        show = not self.av_rev.get_reveal_child()
        self.av_rev.set_reveal_child(show)
        if show:
            self.av_pw.grab_focus()

    def _go_avatar(self):
        pw = self.av_pw.get_text()
        if not pw or self._busy or not self._sel:
            return
        self.av_pw.set_text("")
        self._busy = True
        self.av_rev.set_reveal_child(False)
        self.set_btn.set_sensitive(False)
        self.av_status.set_text("Applying...")
        threading.Thread(target=self._avatar_worker, args=(pw, self._sel), daemon=True).start()

    def _avatar_worker(self, pw, path):
        tmp = None
        try:
            pix = _sq_pixbuf(path, 256)
            fd, tmp = tempfile.mkstemp(suffix=".png", prefix="glass-avatar-")
            os.close(fd)
            pix.savev(tmp, "png", [], [])
            dest = FACES_DIR + "/" + LOGIN_USER + ".face.icon"
            rc, out = _sudo_run(pw, ["install", "-m", "644", tmp, dest])
        except Exception as e:
            rc, out = 1, str(e)
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        GLib.idle_add(self._avatar_done, rc, out)

    def _avatar_done(self, rc, out):
        self._busy = False
        self.set_btn.set_sensitive(self._sel is not None)
        if rc == 0:
            self.av_status.set_text("Done. Your new picture will show on the login screen.")
            self._refresh_preview()
        elif _wrong_pw(out):
            self.av_status.set_text("Wrong password. Try again.")
        else:
            lines = [l for l in out.strip().splitlines() if l.strip()]
            self.av_status.set_text("Failed: " + (lines[-1] if lines else "unknown error"))
        return False

    # ----------------------------------------------------------- password
    def _change_pw(self, _b):
        if self._busy:
            return
        cur = self.pw_cur.get_text()
        n1 = self.pw_new.get_text()
        n2 = self.pw_new2.get_text()
        if not cur or not n1 or not n2:
            self.pw_status.set_text("Fill in all three fields.")
            return
        if n1 != n2:
            self.pw_status.set_text("The new passwords do not match.")
            return
        if n1 == cur:
            self.pw_status.set_text("The new password is the same as the current one.")
            return
        if "\n" in n1 or "\r" in n1:
            self.pw_status.set_text("The new password cannot contain a line break.")
            return
        self._busy = True
        self.pw_btn.set_sensitive(False)
        self.pw_status.set_text("Changing...")
        threading.Thread(target=self._pw_worker, args=(cur, n1), daemon=True).start()

    def _pw_worker(self, cur, new):
        rc, out = _sudo_run(cur, ["chpasswd"], LOGIN_USER + ":" + new + "\n")
        GLib.idle_add(self._pw_done, rc, out)

    def _pw_done(self, rc, out):
        self._busy = False
        self.pw_btn.set_sensitive(True)
        if rc == 0:
            self.pw_cur.set_text("")
            self.pw_new.set_text("")
            self.pw_new2.set_text("")
            self.pw_status.set_text("Password changed. Use the new one at the login screen.")
        elif _wrong_pw(out):
            self.pw_status.set_text("The current password is wrong.")
        else:
            lines = [l for l in out.strip().splitlines() if l.strip()]
            self.pw_status.set_text("Failed: " + (lines[-1] if lines else "unknown error"))
        return False


# ------------------------------------------------ Wallpaper: Desktop / Lock screen
import time

_LOCK_VID = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v")
_LOGIN_CACHE = "/var/cache/macos-lock"


class WallpaperPane(WallpaperPane):
    def build(self):
        super().build()
        self.mode = "desktop"
        self._pending = None
        self._lock_busy = False

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_desktop = Gtk.ToggleButton(label="Desktop")
        self.btn_lock = Gtk.ToggleButton(label="Lock screen")
        for b in (self.btn_desktop, self.btn_lock):
            b.add_css_class("chip")
            row.append(b)
        self.btn_lock.set_group(self.btn_desktop)
        self.btn_desktop.set_active(True)
        self.btn_desktop.connect("toggled", self._on_mode, "desktop")
        self.btn_lock.connect("toggled", self._on_mode, "lock")

        self.mode_note = _mac_label("Sets your desktop wallpaper.", "mac-sub", xalign=0.0)
        self.mode_note.set_wrap(True)

        self.lock_rev = Gtk.Revealer()
        lbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.lock_hint = _mac_label("", "mac-sub", xalign=0.0)
        self.lock_hint.set_wrap(True)
        lbox.append(self.lock_hint)
        lrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.lock_pw = Gtk.PasswordEntry()
        self.lock_pw.set_show_peek_icon(True)
        self.lock_pw.set_hexpand(True)
        self.lock_pw.connect("activate", lambda _e: self._lock_go())
        go = Gtk.Button(label="Apply")
        go.add_css_class("mac-action")
        go.connect("clicked", lambda _b: self._lock_go())
        lrow.append(self.lock_pw)
        lrow.append(go)
        lbox.append(lrow)
        self.lock_rev.set_child(lbox)

        title = self.box.get_first_child()
        self.box.insert_child_after(row, title)
        self.box.insert_child_after(self.mode_note, row)
        self.box.insert_child_after(self.lock_rev, self.mode_note)

    def _on_mode(self, btn, mode):
        if not btn.get_active():
            return
        self.mode = mode
        self.lock_rev.set_reveal_child(False)
        self._pending = None
        if mode == "lock":
            self.mode_note.set_text("Sets the login screen wallpaper (SDDM). It shows the next time you reach the login screen. Your session lock screen uses the same file.")
        else:
            self.mode_note.set_text("Sets your desktop wallpaper.")
        self._mark()

    def _login_current(self):
        try:
            with open(_LOGIN_CACHE + "/login-background.stamp") as f:
                parts = f.read().strip().split("|")
            return parts[1] if len(parts) > 1 else ""
        except Exception:
            return ""

    def _mark(self):
        cur = self._login_current() if getattr(self, "mode", "desktop") == "lock" else self.cur
        for p, b in self.buttons.items():
            (b.add_css_class if p == cur else b.remove_css_class)("on")

    def _apply(self, path):
        if self.mode != "lock":
            return super()._apply(path)
        self._pending = path
        self.lock_hint.set_text("Set " + os.path.basename(path) + " as the login screen wallpaper. Enter your password to continue.")
        self.lock_rev.set_reveal_child(True)
        self.lock_pw.grab_focus()

    def _lock_go(self):
        pw = self.lock_pw.get_text()
        if not pw or self._lock_busy or not self._pending:
            return
        src = self._pending
        self.lock_pw.set_text("")
        self._lock_busy = True
        self.lock_rev.set_reveal_child(False)
        self.set_status("Applying to the login screen...")
        threading.Thread(target=self._lock_worker, args=(pw, src), daemon=True).start()

    def _lock_worker(self, pw, src):
        kind = "video" if src.lower().endswith(_LOCK_VID) else "image"
        try:
            st = os.stat(src)
            stamp = "%d|%s|%d:%d" % (time.time_ns(), os.path.realpath(src), int(st.st_mtime), st.st_size)
        except Exception as e:
            GLib.idle_add(self._lock_done, 1, str(e), src)
            return
        script = (
            'mkdir -p "$1" && cp -f -- "$2" "$1/login-background" '
            '&& printf "%s\\n" "$3" > "$1/login-background.kind" '
            '&& printf "%s\\n" "$4" > "$1/login-background.stamp" '
            '&& chmod 644 "$1/login-background" "$1/login-background.kind" "$1/login-background.stamp"'
        )
        rc, out = _sudo_run(pw, ["sh", "-c", script, "sh", _LOGIN_CACHE, src, kind, stamp])
        GLib.idle_add(self._lock_done, rc, out, src)


    def _lock_done(self, rc, out, src):
        self._lock_busy = False
        if rc == 0:
            self.set_status("Login screen wallpaper updated.")
            self._mark()
        elif _wrong_pw(out):
            self._pending = src
            self.lock_hint.set_text("Wrong password. Try again.")
            self.lock_rev.set_reveal_child(True)
            self.set_status("")
        else:
            lines = [l for l in out.strip().splitlines() if l.strip()]
            self.set_status("Failed: " + (lines[-1] if lines else "unknown error"))
        return False
