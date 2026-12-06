//! Glasswing dock: auto-hiding glass dock for Hyprland (Rust port of dock.py).
mod layer;

use layer::Pos;

use glasswing_core::{accent, config, hypr, GLASS_CSS};
use gtk4::prelude::*;
use gtk4::{gdk, gio, glib, Align, Application, ApplicationWindow, Box as GBox, Button, CssProvider,
           EventControllerMotion, GestureClick, Image, Orientation, Separator};
use serde_json::Value;
use std::{
    cell::{Cell, RefCell},
    collections::HashMap,
    rc::Rc,
    time::{Duration, Instant},
};

const TRIGGER_PX: i32 = 5; // cursor this close to the dock's screen edge reveals it
const ZONE_PAD: i32 = 16; // extra px beside the dock that still counts as being on it
const EDGE: i32 = 8; // gap between a visible dock and the screen edge

struct Item {
    id: String,
    info: Option<gio::DesktopAppInfo>,
    wins: Vec<hypr::Client>,
    name: String,
    class: String,
}

/// The dock settings the Settings window controls (all live-applied).
struct Prefs {
    pos: Pos,
    size: i32,
    autohide: bool,
    delay: f64,
}

fn read_prefs(full: &Value) -> Prefs {
    let d = &full["dock"];
    Prefs {
        pos: Pos::parse(d["position"].as_str().unwrap_or("bottom")),
        size: d["icon_size"].as_i64().unwrap_or(44).clamp(24, 96) as i32,
        autohide: d["autohide"].as_bool().unwrap_or(true),
        delay: d["hide_delay"].as_f64().unwrap_or(5.0).clamp(1.0, 60.0),
    }
}

struct Dock {
    win: ApplicationWindow,
    row: GBox,
    full: RefCell<Value>,
    index: HashMap<String, String>,
    pos: Cell<Pos>,
    size: Cell<i32>,
    thick: Cell<i32>,
    autohide: Cell<bool>,
    delay: Cell<f64>,
    cfg_monitor: RefCell<Option<gio::FileMonitor>>,
    sig: RefCell<Option<Vec<(String, usize)>>>,
    target_visible: Cell<bool>,
    visible: Cell<bool>,
    animating: Cell<bool>,
    last_activity: Cell<Instant>,
}

/// window class (lower-case) -> desktop id
fn build_index() -> HashMap<String, String> {
    let mut idx = HashMap::new();
    for info in gio::AppInfo::all() {
        if !info.should_show() {
            continue;
        }
        let did = info.id().map(|s| s.to_string()).unwrap_or_default();
        let mut keys = vec![did.to_lowercase().trim_end_matches(".desktop").to_string()];
        if let Some(d) = info.downcast_ref::<gio::DesktopAppInfo>() {
            if let Some(wm) = d.startup_wm_class() {
                keys.push(wm.to_lowercase());
            }
        }
        if let Some(exe) = info.executable().file_name() {
            keys.push(exe.to_string_lossy().to_lowercase());
        }
        for k in keys {
            idx.entry(k).or_insert_with(|| did.clone());
        }
    }
    idx
}

fn load_css(provider: &CssProvider) {
    let rgb = accent::compute(&accent::kitty_path());
    #[allow(deprecated)]
    provider.load_from_data(&(accent::defines(rgb) + GLASS_CSS));
}

impl Dock {
    fn new(app: &Application) -> Rc<Self> {
        let mut full = config::load();
        let prefs = read_prefs(&full);
        let thick = prefs.size + 36; // icon + padding + dots + borders

        if full["dock"]["pinned"].as_array().map_or(true, |a| a.is_empty()) {
            let ids: Vec<String> = gio::AppInfo::all().iter().filter_map(|i| i.id().map(|s| s.to_string())).collect();
            full["dock"]["pinned"] = config::default_pinned(&ids, 8).into();
            let _ = config::save(&full);
        }

        let win = ApplicationWindow::builder().application(app).build();
        win.add_css_class("dock");
        if prefs.pos.vertical() {
            win.add_css_class("vertical");
        }
        layer::init(&win);
        layer::anchor(&win, prefs.pos);
        // auto-hide: start slid off the edge; otherwise start shown
        layer::set_margin(&win, prefs.pos, if prefs.autohide { -thick } else { EDGE });
        let row = GBox::new(if prefs.pos.vertical() { Orientation::Vertical } else { Orientation::Horizontal }, 4);
        row.add_css_class("dockpad");
        win.set_child(Some(&row));
        win.present();

        let dock = Rc::new(Dock {
            win,
            row,
            full: RefCell::new(full),
            index: build_index(),
            pos: Cell::new(prefs.pos),
            size: Cell::new(prefs.size),
            thick: Cell::new(thick),
            autohide: Cell::new(prefs.autohide),
            delay: Cell::new(prefs.delay),
            cfg_monitor: RefCell::new(None),
            sig: RefCell::new(None),
            target_visible: Cell::new(!prefs.autohide),
            visible: Cell::new(!prefs.autohide),
            animating: Cell::new(false),
            last_activity: Cell::new(Instant::now()),
        });

        let motion = EventControllerMotion::new();
        let d = dock.clone();
        motion.connect_enter(move |_, _, _| d.record_activity());
        dock.win.add_controller(motion);

        let d = dock.clone();
        glib::timeout_add_local(Duration::from_millis(100), move || {
            d.check_cursor();
            glib::ControlFlow::Continue
        });
        let d = dock.clone();
        glib::timeout_add_seconds_local(1, move || {
            d.refresh();
            if d.autohide.get() && d.visible.get() && d.target_visible.get() && d.idle() {
                d.hide();
            }
            glib::ControlFlow::Continue
        });
        dock.watch_config();
        dock.refresh();
        dock
    }

    fn idle(&self) -> bool {
        self.last_activity.get().elapsed() > Duration::from_secs_f64(self.delay.get())
    }

    /// Re-read shell.json whenever Settings (or anything else) changes it, and apply it live.
    fn watch_config(self: &Rc<Self>) {
        let path = config::path();
        let Some(dir) = path.parent() else { return };
        let _ = std::fs::create_dir_all(dir);
        let dir = gio::File::for_path(dir);
        let Ok(m) = dir.monitor_directory(gio::FileMonitorFlags::WATCH_MOVES, gio::Cancellable::NONE) else { return };
        let pending: Rc<Cell<Option<glib::SourceId>>> = Rc::default();
        let d = self.clone();
        m.connect_changed(move |_, file, other, _| {
            let is_cfg = |f: &gio::File| f.basename().map_or(false, |b| b == std::path::Path::new("shell.json"));
            if !(is_cfg(file) || other.map_or(false, is_cfg)) {
                return;
            }
            if let Some(id) = pending.take() {
                id.remove();
            }
            let (d2, p2) = (d.clone(), pending.clone());
            pending.set(Some(glib::timeout_add_local_once(Duration::from_millis(250), move || {
                p2.set(None);
                d2.apply_config();
            })));
        });
        *self.cfg_monitor.borrow_mut() = Some(m);
    }

    fn apply_config(self: &Rc<Self>) {
        let new = config::load();
        let prefs = read_prefs(&new);
        let pinned_changed = new["dock"]["pinned"] != self.full.borrow()["dock"]["pinned"];
        *self.full.borrow_mut() = new;
        self.delay.set(prefs.delay);

        let mut rebuild = pinned_changed;
        if prefs.size != self.size.get() {
            self.size.set(prefs.size);
            self.thick.set(prefs.size + 36);
            rebuild = true;
        }
        if prefs.pos != self.pos.get() {
            self.pos.set(prefs.pos);
            layer::anchor(&self.win, prefs.pos);
            self.row.set_orientation(if prefs.pos.vertical() { Orientation::Vertical } else { Orientation::Horizontal });
            if prefs.pos.vertical() {
                self.win.add_css_class("vertical");
            } else {
                self.win.remove_css_class("vertical");
            }
            rebuild = true;
        }
        if prefs.autohide != self.autohide.get() {
            self.autohide.set(prefs.autohide);
            self.last_activity.set(Instant::now());
        }
        if !self.autohide.get() {
            self.target_visible.set(true);
            self.visible.set(true);
        }
        // put the dock exactly where the settings say (no animation for a settings change)
        let m = if self.target_visible.get() { EDGE } else { -self.thick.get() };
        layer::set_margin(&self.win, self.pos.get(), m);
        if rebuild {
            *self.sig.borrow_mut() = None;
            self.refresh();
        }
    }

    // ---------------------------------------------------------------- show / hide
    fn monitor_geom(&self) -> Option<gdk::Rectangle> {
        let surface = self.win.surface()?;
        let mon = gdk::Display::default()?.monitor_at_surface(&surface)?;
        Some(mon.geometry())
    }

    fn check_cursor(self: &Rc<Self>) {
        if !self.autohide.get() {
            return;
        }
        // screen edge reveals, past the middle of the screen hides, idle for the delay hides
        let (Some((x, y)), Some(g)) = (hypr::cursor_pos(), self.monitor_geom()) else { return };
        let on_monitor = g.x() <= x && x < g.x() + g.width() && g.y() <= y && y < g.y() + g.height();
        let (dist, far) = match self.pos.get() {
            Pos::Bottom => (g.y() + g.height() - y, y < g.y() + g.height() / 2),
            Pos::Left => (x - g.x(), x > g.x() + g.width() / 2),
            Pos::Right => (g.x() + g.width() - x, x < g.x() + g.width() / 2),
        };

        if !on_monitor || far {
            self.hide();
            return;
        }
        let zone = self.thick.get() + EDGE + ZONE_PAD;
        let at_edge = dist <= TRIGGER_PX;
        let over_dock = self.target_visible.get() && dist <= zone;
        if at_edge || over_dock {
            self.last_activity.set(Instant::now());
            if !self.target_visible.get() {
                self.show();
            }
        } else if self.target_visible.get() && self.idle() {
            self.hide();
        }
    }

    fn show(self: &Rc<Self>) {
        self.target_visible.set(true);
        self.last_activity.set(Instant::now());
        if !self.visible.get() {
            self.start_animation();
        }
    }

    fn hide(self: &Rc<Self>) {
        self.target_visible.set(false);
        if self.visible.get() {
            self.start_animation();
        }
    }

    fn record_activity(self: &Rc<Self>) {
        self.last_activity.set(Instant::now());
        if !self.target_visible.get() {
            self.show();
        }
    }

    fn start_animation(self: &Rc<Self>) {
        if self.animating.replace(true) {
            return;
        }
        let d = self.clone();
        glib::timeout_add_local(Duration::from_millis(16), move || {
            let pos = d.pos.get();
            let cur = layer::margin(&d.win, pos);
            let target = if d.target_visible.get() { EDGE } else { -d.thick.get() };
            let diff = target - cur;
            if diff.abs() < 2 {
                layer::set_margin(&d.win, pos, target);
                d.visible.set(d.target_visible.get());
                d.animating.set(false);
                return glib::ControlFlow::Break;
            }
            layer::set_margin(&d.win, pos, cur + (diff as f64 * 0.3) as i32); // ease out
            glib::ControlFlow::Continue
        });
    }

    // ---------------------------------------------------------------- state
    fn refresh(self: &Rc<Self>) {
        let d = self.clone();
        glib::spawn_future_local(async move {
            if let Ok(wins) = gio::spawn_blocking(hypr::clients).await {
                d.apply(wins);
            }
        });
    }

    fn lookup(&self, class: &str) -> Option<String> {
        let c = class.to_lowercase();
        self.index
            .get(&c)
            .or_else(|| self.index.get(&c.replace('_', "-")))
            .or_else(|| self.index.get(&c.replace('-', "_")))
            .cloned()
    }

    fn apply(self: &Rc<Self>, wins: Vec<hypr::Client>) {
        let mut running: Vec<(String, Vec<hypr::Client>)> = Vec::new();
        for w in wins {
            let did = self.lookup(&w.class).unwrap_or_else(|| format!("class:{}", w.class.to_lowercase()));
            match running.iter_mut().find(|(k, _)| *k == did) {
                Some((_, v)) => v.push(w),
                None => running.push((did, vec![w])),
            }
        }
        let take = |running: &mut Vec<(String, Vec<hypr::Client>)>, id: &str| {
            running.iter().position(|(k, _)| k == id).map(|i| running.remove(i).1).unwrap_or_default()
        };

        let pinned: Vec<String> = self.full.borrow()["dock"]["pinned"]
            .as_array()
            .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
            .unwrap_or_default();

        let mut items = Vec::new();
        for did in &pinned {
            let Some(info) = gio::DesktopAppInfo::new(did) else { continue };
            items.push(Item {
                id: did.clone(),
                name: info.name().to_string(),
                info: Some(info),
                wins: take(&mut running, did),
                class: String::new(),
            });
        }
        let pinned_count = items.len();
        for (did, ws) in running {
            let info = if did.starts_with("class:") { None } else { gio::DesktopAppInfo::new(&did) };
            let name = info.as_ref().map(|i| i.name().to_string()).unwrap_or_else(|| ws[0].class.clone());
            let class = ws[0].class.clone();
            items.push(Item { id: did, info, wins: ws, name, class });
        }

        let sig: Vec<(String, usize)> =
            items.iter().enumerate().map(|(i, it)| (format!("{}{}", it.id, i < pinned_count), it.wins.len())).collect();
        if self.sig.borrow().as_ref() == Some(&sig) {
            return;
        }
        *self.sig.borrow_mut() = Some(sig);
        self.rebuild(items, pinned_count);
    }

    // ---------------------------------------------------------------- ui
    fn rebuild(self: &Rc<Self>, items: Vec<Item>, pinned_count: usize) {
        while let Some(c) = self.row.first_child() {
            self.row.remove(&c);
        }
        let d = self.clone();
        self.row.append(&self.special("view-app-grid-symbolic", "Apps", move || d.open_launcher()));
        self.row.append(&sep(self.pos.get().vertical()));
        let mut iter = items.into_iter().enumerate().peekable();
        while let Some((i, it)) = iter.next() {
            if i == pinned_count && i > 0 {
                self.row.append(&sep(self.pos.get().vertical()));
            }
            self.row.append(&self.make(it));
            let _ = iter.peek();
        }
        self.row.append(&sep(self.pos.get().vertical()));
        self.row.append(&self.special("preferences-system", "Settings", || {
            let script = glasswing_core::home().join(".config/hypr/scripts/popouts/popup.sh");
            hypr::fire(&[&script.to_string_lossy(), "settings"]);
        }));
    }

    fn icon(&self, it: &Item) -> Image {
        let img = Image::new();
        match it.info.as_ref().and_then(|i| i.icon()) {
            Some(icon) => img.set_from_gicon(&icon),
            None => {
                let name = it.class.to_lowercase();
                img.set_icon_name(Some(if name.is_empty() { "application-x-executable" } else { &name }));
            }
        }
        img.set_pixel_size(self.size.get());
        img
    }

    fn hover(self: &Rc<Self>, btn: &Button) {
        let m = EventControllerMotion::new();
        let d = self.clone();
        m.connect_enter(move |_, _, _| d.record_activity());
        btn.add_controller(m);
    }

    fn make(self: &Rc<Self>, it: Item) -> GBox {
        let col = GBox::new(Orientation::Vertical, 2);
        let btn = Button::new();
        btn.add_css_class("dockbtn");
        btn.set_size_request(self.size.get() + 8, self.size.get() + 8);
        btn.set_child(Some(&self.icon(&it)));
        btn.set_tooltip_text(Some(&it.name));
        self.hover(&btn);

        let it = Rc::new(it);
        let (d, i) = (self.clone(), it.clone());
        btn.connect_clicked(move |_| d.activate(&i));
        let right = GestureClick::new();
        right.set_button(3);
        let (d, i) = (self.clone(), it.clone());
        right.connect_pressed(move |_, _, _, _| d.toggle_pin(&i));
        btn.add_controller(right);
        col.append(&btn);

        let dot = GBox::new(Orientation::Horizontal, 0);
        dot.add_css_class("dockdot");
        dot.set_halign(Align::Center);
        dot.set_opacity(if it.wins.is_empty() { 0.0 } else { 1.0 });
        col.append(&dot);
        col
    }

    fn special(self: &Rc<Self>, icon_name: &str, tip: &str, f: impl Fn() + 'static) -> GBox {
        let col = GBox::new(Orientation::Vertical, 2);
        let btn = Button::new();
        btn.add_css_class("dockbtn");
        btn.set_size_request(self.size.get() + 8, self.size.get() + 8);
        let img = Image::from_icon_name(icon_name);
        img.set_pixel_size(self.size.get());
        btn.set_child(Some(&img));
        btn.set_tooltip_text(Some(tip));
        btn.connect_clicked(move |_| f());
        self.hover(&btn);
        col.append(&btn);
        let dot = GBox::new(Orientation::Horizontal, 0);
        dot.add_css_class("dockdot");
        dot.set_halign(Align::Center);
        dot.set_opacity(0.0);
        col.append(&dot);
        col
    }

    // ---------------------------------------------------------------- actions
    fn open_launcher(&self) {
        let script = glasswing_core::home().join(".config/hypr/scripts/popouts/popup.sh");
        hypr::fire(&[&script.to_string_lossy(), "launcher"]);
    }

    fn activate(self: &Rc<Self>, it: &Item) {
        self.record_activity();
        if let Some(best) = it.wins.iter().min_by_key(|w| w.focus) {
            if hypr::focus(&best.address) {
                let d = self.clone();
                glib::timeout_add_local_once(Duration::from_millis(200), move || d.refresh());
                return;
            }
        }
        if let Some(file) = it.info.as_ref().and_then(|i| i.filename()) {
            hypr::fire(&["gio", "launch", &file.to_string_lossy()]);
        }
        let d = self.clone();
        glib::timeout_add_local_once(Duration::from_millis(1500), move || d.refresh());
    }

    fn toggle_pin(self: &Rc<Self>, it: &Item) {
        if it.info.is_none() {
            return;
        }
        {
            let mut full = self.full.borrow_mut();
            let Some(pinned) = full["dock"]["pinned"].as_array_mut() else { return };
            match pinned.iter().position(|v| v.as_str() == Some(&it.id)) {
                Some(i) => {
                    pinned.remove(i);
                }
                None => pinned.push(Value::String(it.id.clone())),
            }
            let _ = config::save(&full);
        }
        *self.sig.borrow_mut() = None;
        self.refresh();
    }
}

fn sep(vertical_dock: bool) -> Separator {
    // a vertical dock stacks its icons, so the dividers lie flat
    let s = Separator::new(if vertical_dock { Orientation::Horizontal } else { Orientation::Vertical });
    s.add_css_class("docksep");
    s
}

fn main() -> glib::ExitCode {
    let app = Application::builder().application_id("local.glass.dock").build();
    let keep: Rc<RefCell<Option<Rc<Dock>>>> = Rc::default();
    let monitor: Rc<RefCell<Option<gio::FileMonitor>>> = Rc::default();

    app.connect_activate(move |app| {
        if keep.borrow().is_some() {
            return;
        }
        let provider = CssProvider::new();
        load_css(&provider);
        if let Some(display) = gdk::Display::default() {
            gtk4::style_context_add_provider_for_display(&display, &provider, gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION);
{ let __p = gtk4::CssProvider::new(); __p.load_from_path(format!("{}/.config/glass/liquid-glass.css", std::env::var("HOME").unwrap_or_default())); gtk4::style_context_add_provider_for_display(&display, &__p, gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION + 50); }
        }

        // follow the wallpaper: wallust rewrites kitty's colours whenever it changes
        let file = gio::File::for_path(accent::kitty_path());
        if let Ok(m) = file.monitor_file(gio::FileMonitorFlags::NONE, gio::Cancellable::NONE) {
            let pending: Rc<Cell<Option<glib::SourceId>>> = Rc::default();
            let prov = provider.clone();
            m.connect_changed(move |_, _, _, _| {
                if let Some(id) = pending.take() {
                    id.remove();
                }
                let (prov, pending2) = (prov.clone(), pending.clone());
                let id = glib::timeout_add_local_once(Duration::from_millis(600), move || {
                    pending2.set(None);
                    load_css(&prov);
                });
                pending.set(Some(id));
            });
            *monitor.borrow_mut() = Some(m);
        }

        *keep.borrow_mut() = Some(Dock::new(app));
    });
    app.run()
}
