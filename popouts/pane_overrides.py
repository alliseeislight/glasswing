# Pane overrides: executed inside pop_settings.py (shares its globals).
import hashlib
import threading
from gi.repository import GLib, GdkPixbuf
_IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
_VID_EXT = (".mp4", ".mkv", ".webm", ".mov")


def _rd(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return ""


def _num(text):
    try:
        return float(text)
    except Exception:
        return None


def _rounded(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class BatteryPane(MacPane):
    def build(self):
        self.search_terms = ["battery", "power", "profile", "charge limit", "charging", "health"]
        self.pct = 0
        self.charging = False
        self._guard = False
        self._timer = 0
        self.box.append(_mac_label("Battery & Power", "mac-title"))

        card = mac_card()
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        top.set_halign(Gtk.Align.CENTER)
        self.gauge = Gtk.DrawingArea()
        self.gauge.set_size_request(170, 84)
        self.gauge.set_draw_func(self._draw)
        top.append(self.gauge)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        side.set_valign(Gtk.Align.CENTER)
        self.big = _mac_label("--%", "big", xalign=0.0)
        self.state = _mac_label("Loading...", "mac-body", xalign=0.0)
        self.eta = _mac_label("", "mac-sub", xalign=0.0)
        side.append(self.big)
        side.append(self.state)
        side.append(self.eta)
        top.append(side)
        card.append(top)
        self.box.append(card)

        stats = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        stats.set_homogeneous(True)
        self.stat = {}
        for key, title in (("health", "Health"), ("draw", "Power draw"), ("cycles", "Cycles")):
            c = mac_card()
            c.append(_mac_label(title, "mac-sub", xalign=0.0))
            v = _mac_label("--", "mac-heading", xalign=0.0)
            c.append(v)
            self.stat[key] = v
            stats.append(c)
        self.box.append(stats)

        prof = mac_card()
        prof.append(_mac_label("Power profile", "mac-heading", xalign=0.0))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_homogeneous(True)
        self.prof_btns = {}
        first = None
        for p, text in (("power-saver", "Power Saver"), ("balanced", "Balanced"), ("performance", "Performance")):
            b = Gtk.ToggleButton(label=text)
            b.add_css_class("chip")
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", self._on_profile, p)
            self.prof_btns[p] = b
            row.append(b)
        prof.append(row)
        self.box.append(prof)

        self.limit_path = self._find_limit_path()
        self.limit_card = mac_card()
        lim_row, self.lim_sw = mac_toggle_row("Charge limit", "Stop charging at 80% to reduce battery wear", False, self._toggle_limit)
        self.limit_card.append(lim_row)
        self.box.append(self.limit_card)
        if not self.limit_path:
            self.limit_card.set_visible(False)
        if not shutil.which("powerprofilesctl"):
            prof.set_sensitive(False)
            self.box.append(_mac_label("Missing: powerprofilesctl (pacman -S power-profiles-daemon)", "mac-sub", xalign=0.0))
        self.box.append(self._status)

    def _find_limit_path(self):
        for p in glob.glob("/sys/class/power_supply/BAT*/charge_control_end_threshold"):
            return p
        return None

    def _draw(self, _a, cr, w, h):
        pad = 6
        bx, by = 2, 4
        bw, bh = w - 14, h - 8
        _rounded(cr, bx, by, bw, bh, 16)
        cr.set_source_rgba(0.5, 0.55, 0.65, 0.18)
        cr.fill_preserve()
        cr.set_source_rgba(0.55, 0.6, 0.7, 0.9)
        cr.set_line_width(3)
        cr.stroke()
        _rounded(cr, bx + bw + 2, h / 2.0 - 12, 8, 24, 4)
        cr.set_source_rgba(0.55, 0.6, 0.7, 0.9)
        cr.fill()
        frac = max(0.0, min(1.0, self.pct / 100.0))
        fw = (bw - 2 * pad) * frac
        if fw > 2:
            if self.charging:
                col = (0.20, 0.78, 0.35)
            elif self.pct <= 20:
                col = (1.0, 0.37, 0.34)
            else:
                col = (0.39, 0.62, 0.98)
            _rounded(cr, bx + pad, by + pad, fw, bh - 2 * pad, 12)
            cr.set_source_rgb(*col)
            cr.fill()
        if self.charging:
            cx, cy = bx + bw / 2.0, by + bh / 2.0
            cr.move_to(cx + 3, cy - 16)
            cr.line_to(cx - 9, cy + 3)
            cr.line_to(cx - 1, cy + 3)
            cr.line_to(cx - 4, cy + 16)
            cr.line_to(cx + 9, cy - 4)
            cr.line_to(cx + 1, cy - 4)
            cr.close_path()
            cr.set_source_rgba(1, 1, 1, 0.95)
            cr.fill()

    def on_show(self):
        self.refresh()
        if not self._timer:
            self._timer = GLib.timeout_add_seconds(5, self._tick)

    def _tick(self):
        if not self.box.get_mapped():
            self._timer = 0
            return False
        self.refresh()
        return True

    def refresh(self):
        bg(self._work, self._render)

    def _work(self):
        d = {"bat": False}
        for p in sorted(glob.glob("/sys/class/power_supply/BAT*")):
            def g(n, p=p):
                return _rd(os.path.join(p, n))
            d["bat"] = True
            d["cap"] = _num(g("capacity"))
            d["status"] = g("status") or "Unknown"
            d["now"] = _num(g("energy_now")) or _num(g("charge_now"))
            d["full"] = _num(g("energy_full")) or _num(g("charge_full"))
            d["design"] = _num(g("energy_full_design")) or _num(g("charge_full_design"))
            d["watts"] = _num(g("power_now"))
            d["rate"] = d["watts"] or _num(g("current_now"))
            d["cycles"] = g("cycle_count")
            break
        if shutil.which("powerprofilesctl"):
            d["prof"] = run("powerprofilesctl", "get").strip()
            names = []
            for line in run("powerprofilesctl", "list").splitlines():
                s = line.strip().lstrip("*").strip()
                if s.endswith(":") and s[:-1] in ("power-saver", "balanced", "performance"):
                    names.append(s[:-1])
            d["profiles"] = names
        if self.limit_path:
            d["lim"] = _rd(self.limit_path)
        return d

    def _render(self, d=None, *rest):
        if not isinstance(d, dict):
            self.set_status("Battery error: " + str(d))
            return
        self.set_status("")
        self._guard = True
        try:
            if not d.get("bat"):
                self.big.set_text("AC")
                self.state.set_text("No battery detected")
                self.eta.set_text("")
                self.pct = 0
                self.charging = False
                self.gauge.queue_draw()
            else:
                cap = d.get("cap") or 0
                status = d.get("status", "Unknown")
                low = status.lower()
                self.pct = cap
                self.charging = (low == "charging")
                self.big.set_text(f"{cap:.0f}%")
                if "discharg" in low:
                    self.state.set_text("On battery")
                elif low == "charging":
                    self.state.set_text("Charging")
                elif low == "full":
                    self.state.set_text("Fully charged")
                else:
                    self.state.set_text("Plugged in, not charging")
                now, full, rate = d.get("now"), d.get("full"), d.get("rate")
                eta = ""
                if rate and rate > 0 and now is not None and full:
                    hrs = 0.0
                    if "discharg" in low:
                        hrs = now / rate
                    elif low == "charging":
                        hrs = (full - now) / rate
                    if 0 < hrs < 48:
                        mins = int(hrs * 60)
                        eta = f"{mins // 60}h {mins % 60:02d}m " + ("remaining" if "discharg" in low else "until full")
                self.eta.set_text(eta)
                design, full2 = d.get("design"), d.get("full")
                self.stat["health"].set_text(f"{full2 / design * 100:.0f}%" if design and full2 else "n/a")
                watts = d.get("watts")
                self.stat["draw"].set_text(f"{watts / 1e6:.1f} W" if watts else "n/a")
                self.stat["cycles"].set_text(d.get("cycles") or "n/a")
                self.gauge.queue_draw()
            avail = d.get("profiles") or []
            for k, b in self.prof_btns.items():
                b.set_visible((k in avail) if avail else True)
            cur = self.prof_btns.get(d.get("prof"))
            if cur is not None:
                cur.set_active(True)
            if self.limit_path:
                self.lim_sw.set_active(d.get("lim", "") in ("80", "1", "true", "yes"))
        finally:
            self._guard = False

    def _on_profile(self, btn, p):
        if self._guard or not btn.get_active():
            return
        bg(lambda: run("powerprofilesctl", "set", p), lambda *_a: self.refresh())

    def _toggle_limit(self, _s, state):
        if self._guard or not self.limit_path:
            return False
        val = "80" if state else "100"
        cmd = f"echo {val} | sudo tee {shlex.quote(self.limit_path)}"
        if shutil.which("kitty"):
            fire("kitty", "--", "sh", "-c", cmd + "; echo; read -rp 'Press enter to close'")
        return False


class WallpaperPane(MacPane):
    def build(self):
        self.search_terms = ["wallpaper", "desktop background", "pictures", "background"]
        self._gen = 0
        self.cur = ""
        self.buttons = {}
        self.box.append(_mac_label("Wallpaper", "mac-title"))
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.sub = _mac_label("", "mac-sub", xalign=0.0)
        self.sub.set_hexpand(True)
        top.append(self.sub)
        refresh = Gtk.Button(label="Refresh")
        refresh.add_css_class("mac-action")
        refresh.connect("clicked", lambda _b: self.on_show())
        top.append(refresh)
        self.box.append(top)
        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(3)
        self.flow.set_min_children_per_line(2)
        self.flow.set_column_spacing(8)
        self.flow.set_row_spacing(8)
        self.flow.set_homogeneous(True)
        self.box.append(self.flow)
        self.box.append(self._status)

    def on_show(self):
        self.sub.set_text("Scanning ~/Pictures/Wallpapers ...")
        bg(self._scan, self._populate)

    def _wall_dirs(self):
        pics = os.path.expanduser("~/Pictures")
        found = []
        for root, dirs, _files in os.walk(pics):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for d in list(dirs):
                if d.lower() in ("wallpapers", "wallpaper"):
                    found.append(os.path.join(root, d))
                    dirs.remove(d)
            if root != pics:
                dirs[:] = []
        return found

    def _scan(self):
        exts = _IMG_EXT + _VID_EXT
        walls = []
        for d in self._wall_dirs():
            for root, dirs, files in os.walk(d):
                dirs[:] = [x for x in dirs if not x.startswith(".")]
                for f in files:
                    if f.lower().endswith(exts):
                        walls.append(os.path.join(root, f))
        return sorted(set(walls))[:150]

    def _populate(self, walls=None, *rest):
        clear(self.flow)
        self.buttons = {}
        self.cur = L.current_wallpaper()
        if not isinstance(walls, list) or not walls:
            self.sub.set_text("No wallpapers found in ~/Pictures/Wallpapers")
            return
        self.sub.set_text(f"{len(walls)} wallpapers")
        jobs = []
        for path in walls:
            btn = Gtk.Button()
            btn.add_css_class("thumbbtn"); btn.set_halign(Gtk.Align.CENTER)
            if path.lower().endswith(_VID_EXT):
                btn.set_child(_video_tile(path))
            else:
                pic = Gtk.Picture()
                pic.set_size_request(210, 130)
                pic.set_halign(Gtk.Align.CENTER)
                pic.set_can_shrink(False)
                pic.add_css_class("thumb")
                pic.set_overflow(Gtk.Overflow.HIDDEN)
                btn.set_child(pic)
                jobs.append((path, pic))
            btn.connect("clicked", lambda _b, p=path: self._apply(p))
            self.flow.append(btn)
            self.buttons[path] = btn
        self._mark()
        self._gen += 1
        threading.Thread(target=self._thumb_worker, args=(jobs, self._gen), daemon=True).start()

    def _thumb_worker(self, jobs, gen):
        cache = os.path.expanduser("~/.cache/glass-wall-thumbs")
        try:
            os.makedirs(cache, exist_ok=True)
        except Exception:
            pass
        for path, pic in jobs:
            if gen != self._gen:
                return
            try:
                st = os.stat(path)
                key = hashlib.sha1(f"v2{path}{st.st_mtime_ns}{st.st_size}".encode()).hexdigest()
                cp = os.path.join(cache, key + ".png")
                if os.path.exists(cp):
                    pix = GdkPixbuf.Pixbuf.new_from_file(cp)
                else:
                    pix = _cover_thumb(path)
                    pix.savev(cp, "png", [], [])
            except Exception as e:
                print(f"thumb error {path}: {e}", flush=True)
                continue
            GLib.idle_add(self._set_thumb, pic, pix, gen)

    def _set_thumb(self, pic, pix, gen):
        if gen == self._gen:
            try:
                pic.set_paintable(Gdk.Texture.new_for_pixbuf(pix))
            except Exception as e:
                print(f"thumb set error: {e}", flush=True)
        return False

    def _mark(self):
        for p, b in self.buttons.items():
            (b.add_css_class if p == self.cur else b.remove_css_class)("on")

    def _apply(self, path):
        script = os.path.join(L.HYPR, "scripts", "cycle_wall.sh")
        if os.path.exists(script):
            fire(script, path)
            self.cur = path
            self._mark()
            self.set_status("")
        else:
            self.set_status("cycle_wall.sh not found at " + script)


class StoragePane(MacPane):
    def build(self):
        self.search_terms = ["storage", "disk", "partition", "home", "cpu", "ram", "memory", "swap", "cache", "orphans", "paru", "pacman"]
        self.orphans = []
        self._timer = 0
        self._cpu_prev = None
        self.box.append(_mac_label("Storage", "mac-title"))
        self.disks = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.box.append(self.disks)

        mac_section(self.box, "System usage")
        card = mac_card()
        self.meters = {}
        for key, title in (("cpu", "CPU"), ("ram", "Memory"), ("swap", "Swap / zram")):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            name = _mac_label(title, "mac-body", xalign=0.0)
            name.set_hexpand(True)
            val = _mac_label("...", "mac-sub", xalign=1.0)
            row.append(name)
            row.append(val)
            bar = Gtk.ProgressBar()
            card.append(row)
            card.append(bar)
            self.meters[key] = (val, bar)
        self.temp = _mac_label("", "mac-sub", xalign=0.0)
        card.append(self.temp)
        self.box.append(card)

        mac_section(self.box, "Maintenance")
        acts = mac_card()
        clear_row, _b1 = mac_button_row("Clear package cache", "Runs paru -Sc in Kitty so you can confirm", "Clear cache", self._clear_cache)
        orph_row, _b2 = mac_button_row("Remove orphans", "Shows the orphan count, then confirms in Kitty", "Check & remove", self._remove_orphans)
        acts.append(clear_row)
        acts.append(orph_row)
        self.orph_status = _mac_label("", "mac-sub", xalign=0.0)
        acts.append(self.orph_status)
        self.box.append(acts)
        self.box.append(self._status)

    def on_show(self):
        self._cpu_prev = None
        self.refresh()
        self._live()
        if not self._timer:
            self._timer = GLib.timeout_add_seconds(2, self._tick)

    def _tick(self):
        if not self.box.get_mapped():
            self._timer = 0
            return False
        self._live()
        return True

    def refresh(self):
        bg(self._work, self._render)

    def _work(self):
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
        orphans = [o for o in run("pacman", "-Qdtq").splitlines() if o.strip()]
        return disks, orphans

    def _render(self, disks=None, orphans=None, *rest):
        if not isinstance(disks, list):
            self.set_status("Storage error: " + str(disks))
            return
        self.set_status("")
        clear(self.disks)
        names = {"/": "System", "/home": "Home", "/boot": "Boot"}
        for src, mnt, size, used, avail in disks:
            frac = used / size if size else 0.0
            card = mac_card()
            head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            nm = _mac_label(f"{names.get(mnt, mnt)}  ({mnt})", "mac-heading", xalign=0.0)
            nm.set_hexpand(True)
            free = _mac_label(f"{L.human_size(avail)} free", "mac-body", xalign=1.0)
            head.append(nm)
            head.append(free)
            bar = Gtk.ProgressBar()
            bar.set_fraction(min(1.0, frac))
            if frac >= 0.9:
                bar.add_css_class("low")
            note = f"{L.human_size(used)} used of {L.human_size(size)}  -  {src}"
            card.append(head)
            card.append(bar)
            card.append(_mac_label(note, "mac-sub", xalign=0.0))
            self.disks.append(card)
        self.orphans = orphans if isinstance(orphans, list) else []
        txt = f"Orphans: {len(self.orphans)}"
        if self.orphans:
            txt += ": " + ", ".join(self.orphans[:8]) + ("..." if len(self.orphans) > 8 else "")
        self.orph_status.set_text(txt)

    def _cpu_pct(self):
        try:
            with open("/proc/stat") as f:
                vals = [int(x) for x in f.readline().split()[1:]]
            idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
            total = sum(vals[:8])
        except Exception:
            return None
        prev = self._cpu_prev
        self._cpu_prev = (idle, total)
        if not prev:
            return None
        di, dt = idle - prev[0], total - prev[1]
        if dt <= 0:
            return 0.0
        return max(0.0, min(100.0, 100.0 * (1 - di / dt)))

    def _meminfo(self):
        info = {}
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    info[k] = int(v.split()[0]) * 1024
        except Exception:
            return None
        return info

    def _cpu_temp(self):
        best = None
        for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
            t = _num(_rd(os.path.join(z, "temp")))
            if t is None:
                continue
            kind = _rd(os.path.join(z, "type")).lower()
            if "pkg" in kind or "cpu" in kind:
                return t / 1000.0
            if best is None:
                best = t
        return best / 1000.0 if best else None

    def _live(self):
        cpu = self._cpu_pct()
        v, b = self.meters["cpu"]
        if cpu is None:
            v.set_text("measuring...")
        else:
            v.set_text(f"{cpu:.0f}%")
            b.set_fraction(cpu / 100.0)
        mem = self._meminfo()
        if mem:
            tot = mem.get("MemTotal", 0)
            used = tot - mem.get("MemAvailable", 0)
            v, b = self.meters["ram"]
            if tot:
                v.set_text(f"{L.human_size(used)} / {L.human_size(tot)}")
                b.set_fraction(min(1.0, used / tot))
            st = mem.get("SwapTotal", 0)
            su = st - mem.get("SwapFree", 0)
            v, b = self.meters["swap"]
            if st:
                v.set_text(f"{L.human_size(su)} / {L.human_size(st)}")
                b.set_fraction(min(1.0, su / st))
            else:
                v.set_text("none")
                b.set_fraction(0.0)
        t = self._cpu_temp()
        self.temp.set_text(f"CPU temperature: {t:.0f} C" if t else "")

    def _clear_cache(self, _b):
        if shutil.which("kitty"):
            fire("kitty", "--", "sh", "-c", "paru -Sc; echo; read -rp 'Press enter to close'")

    def _remove_orphans(self, _b):
        if not self.orphans:
            self.orph_status.set_text("No orphans found.")
            return
        cmd = f"echo 'Orphans: {len(self.orphans)}'; echo; sudo pacman -Rns $(pacman -Qdtq); echo; read -rp 'Press enter to close'"
        if shutil.which("kitty"):
            fire("kitty", "--", "sh", "-c", cmd)


def _cover_thumb(path, tw=210, th=130):
    fmt, iw, ih = GdkPixbuf.Pixbuf.get_file_info(path)
    if not iw or not ih:
        raise ValueError("unsupported image")
    s = max(tw / iw, th / ih)
    nw = max(tw, int(iw * s + 0.5))
    nh = max(th, int(ih * s + 0.5))
    pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, nw, nh, False)
    x = max(0, (pix.get_width() - tw) // 2)
    y = max(0, (pix.get_height() - th) // 2)
    w = min(tw, pix.get_width())
    h = min(th, pix.get_height())
    return pix.new_subpixbuf(x, y, w, h).copy()


def _video_tile(path):
    from gi.repository import Pango
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.set_size_request(210, 130)
    box.set_halign(Gtk.Align.CENTER)
    box.set_valign(Gtk.Align.CENTER)
    tag = _mac_label("VIDEO", "mac-heading", xalign=0.5)
    tag.set_vexpand(True)
    tag.set_valign(Gtk.Align.END)
    name = Gtk.Label(label=os.path.basename(path))
    name.add_css_class("mac-sub")
    name.set_ellipsize(Pango.EllipsizeMode.END)
    name.set_max_width_chars(22)
    name.set_width_chars(22)
    name.set_vexpand(True)
    name.set_valign(Gtk.Align.START)
    box.append(tag)
    box.append(name)
    return box


def _video_frame_thumb(path, tw=210, th=130):
    import subprocess
    import tempfile
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg is not installed")
    env = dict(os.environ)
    env.pop("LD_PRELOAD", None)
    fd, tmp = tempfile.mkstemp(suffix=".png", prefix="glassvid-")
    os.close(fd)
    try:
        for ss in ("1", "0"):
            subprocess.run([ff, "-y", "-loglevel", "error", "-ss", ss, "-i", path, "-frames:v", "1", "-vf", "scale=640:-2", tmp], env=env, timeout=30, capture_output=True)
            if os.path.getsize(tmp) > 0:
                break
        return _cover_thumb(tmp, tw, th)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _wp_populate(self, walls=None, *rest):
    clear(self.flow)
    self.buttons = {}
    self.cur = L.current_wallpaper()
    if not isinstance(walls, list) or not walls:
        self.sub.set_text("No wallpapers found in ~/Pictures/wallpapers")
        return
    self.sub.set_text(f"{len(walls)} wallpapers")
    jobs = []
    for path in walls:
        is_vid = path.lower().endswith(_VID_EXT)
        btn = Gtk.Button()
        btn.add_css_class("thumbbtn")
        btn.set_halign(Gtk.Align.CENTER)
        pic = Gtk.Picture()
        pic.set_size_request(210, 130)
        pic.set_halign(Gtk.Align.CENTER)
        pic.set_can_shrink(False)
        pic.add_css_class("thumb")
        pic.set_overflow(Gtk.Overflow.HIDDEN)
        if is_vid:
            ov = Gtk.Overlay()
            ov.set_child(pic)
            badge = label("▶", "videobadge")
            badge.set_halign(Gtk.Align.START)
            badge.set_valign(Gtk.Align.END)
            badge.set_margin_start(6)
            badge.set_margin_bottom(6)
            ov.add_overlay(badge)
            btn.set_child(ov)
        else:
            btn.set_child(pic)
        jobs.append((path, pic))
        btn.connect("clicked", lambda _b, p=path: self._apply(p))
        self.flow.append(btn)
        self.buttons[path] = btn
    jobs.sort(key=lambda j: j[0].lower().endswith(_VID_EXT))
    self._mark()
    self._gen += 1
    threading.Thread(target=self._thumb_worker, args=(jobs, self._gen), daemon=True).start()


def _wp_thumb_worker(self, jobs, gen):
    cache = os.path.expanduser("~/.cache/glass-wall-thumbs")
    try:
        os.makedirs(cache, exist_ok=True)
    except Exception:
        pass
    for path, pic in jobs:
        if gen != self._gen:
            return
        try:
            st = os.stat(path)
            key = hashlib.sha1(f"v3{path}{st.st_mtime_ns}{st.st_size}".encode()).hexdigest()
            cp = os.path.join(cache, key + ".png")
            if os.path.exists(cp):
                pix = GdkPixbuf.Pixbuf.new_from_file(cp)
            else:
                if path.lower().endswith(_VID_EXT):
                    pix = _video_frame_thumb(path)
                else:
                    pix = _cover_thumb(path)
                pix.savev(cp, "png", [], [])
        except Exception as e:
            print(f"thumb error {path}: {e}", flush=True)
            continue
        GLib.idle_add(self._set_thumb, pic, pix, gen)


WallpaperPane._populate = _wp_populate
WallpaperPane._thumb_worker = _wp_thumb_worker
