//! Settings window: sidebar + pages (port of pop_settings.py). Pages not ported yet hand over to
//! the classic Python window via `popup.sh legacy <title>`.
use crate::popup::{Opts, Popup};
use crate::settings_logic as sl;
use crate::ui::*;
use glasswing_core::{accent, config, proc};
use gtk4::prelude::*;
use gtk4::{glib, pango, Align, Box as GBox, Button, DrawingArea, Entry, Label, Orientation, Overlay, PolicyType,
           Scale, ScrolledWindow, SearchEntry, Separator, Stack, Switch};
use std::{cell::{Cell, RefCell}, path::PathBuf, rc::Rc, time::Duration};

mod pictures;
mod glass;

trait Page {
    fn root(&self) -> &GBox;
    fn on_show(&self) {}
}

fn sec(text: &str) -> Label {
    label(&text.to_uppercase(), Some("sec"), 0.0, false)
}

fn dim(text: &str) -> Label {
    label(text, Some("dimtext"), 0.0, false)
}

fn chip(text: &str, f: impl Fn() + 'static) -> Button {
    let b = Button::with_label(text);
    b.add_css_class("chip");
    b.connect_clicked(move |_| f());
    b
}

/// A rounded glass card; rows go in with add_row.
fn group() -> GBox {
    let g = GBox::new(Orientation::Vertical, 0);
    g.add_css_class("sgroup");
    g
}

fn add_row(g: &GBox, w: &impl IsA<gtk4::Widget>) {
    if g.first_child().is_some() {
        let sep = Separator::new(Orientation::Horizontal);
        sep.add_css_class("srowsep");
        g.append(&sep);
    }
    g.append(w);
}

fn switch_row(title: &str, sw: &Switch) -> GBox {
    let row = GBox::new(Orientation::Horizontal, 10);
    row.add_css_class("srow");
    row.append(&label(title, Some("plain"), 0.0, true));
    sw.set_valign(Align::Center);
    row.append(sw);
    row
}

fn new_page() -> (GBox, Label) {
    (GBox::new(Orientation::Vertical, 8), dim(""))
}

// ---------------------------------------------------------------- not ported yet
struct Legacy {
    root: GBox,
}

impl Legacy {
    fn new(owner: &Rc<Popup>, title: &'static str) -> Rc<Legacy> {
        let (root, _) = new_page();
        let card = group();
        let inner = GBox::new(Orientation::Vertical, 8);
        inner.add_css_class("spad");
        let note = dim("This page still runs on the classic settings engine.");
        note.set_wrap(true);
        inner.append(&note);
        let owner = owner.clone();
        let b = chip("Open in classic settings", move || {
            owner.hide();
            proc::fire(&[&sl::home().join(".config/hypr/scripts/popouts/popup.sh").to_string_lossy(), "legacy", title]);
        });
        b.set_halign(Align::Start);
        inner.append(&b);
        card.append(&inner);
        root.append(&card);
        Rc::new(Legacy { root })
    }
}

impl Page for Legacy {
    fn root(&self) -> &GBox {
        &self.root
    }
}

// ---------------------------------------------------------------- quick links
struct Links {
    root: GBox,
    mon: Label,
}

const LINKS: [(&str, &str, &str, &str); 6] = [
    ("󰖩", "Wi-Fi & networks", "nm-connection-editor", "networkmanager"),
    ("󰂯", "Bluetooth devices", "blueman-manager", "blueman"),
    ("󰕾", "Sound & audio", "pavucontrol", "pavucontrol"),
    ("󰍹", "Display & monitors", "hyprmod", "hyprmod"),
    ("󰃟", "GTK theme & cursor", "nwg-look", "nwg-look"),
    ("󰒓", "Hyprland (advanced)", "hyprmod", "hyprmod"),
];

impl Links {
    fn new(owner: &Rc<Popup>) -> Rc<Links> {
        let (root, status) = new_page();
        root.append(&sec("Open settings for"));
        let grp = group();
        for (icon, title, cmd, pkg) in LINKS {
            let have = proc::which(cmd);
            let hint = if have { "󰅂".to_string() } else { format!("yay -S {pkg}") };
            let o = owner.clone();
            let btn = item(icon, title, &hint, false, move || {
                if have {
                    proc::fire(&[cmd]);
                    o.hide();
                }
            });
            btn.set_sensitive(have);
            add_row(&grp, &btn);
        }
        root.append(&grp);
        root.append(&sec("Displays"));
        let mon = dim("Loading…");
        mon.add_css_class("srow");
        let mgrp = group();
        mgrp.append(&mon);
        root.append(&mgrp);
        root.append(&status);
        Rc::new(Links { root, mon })
    }
}

impl Page for Links {
    fn root(&self) -> &GBox {
        &self.root
    }
    fn on_show(&self) {
        let mon = self.mon.clone();
        bg(
            || serde_json::from_str(&proc::run(&["hyprctl", "monitors", "-j"])).map(|v| sl::monitors_summary(&v)).unwrap_or_default(),
            move |m| mon.set_text(&if m.is_empty() { "No display info".to_string() } else { m.join("\n") }),
        );
    }
}

// ---------------------------------------------------------------- keybinds
struct Keybinds {
    root: GBox,
    rows: RefCell<Vec<(String, String)>>,
    entry: Entry,
    list: GBox,
}

impl Keybinds {
    fn path() -> PathBuf {
        sl::hypr_dir().join("components/binds.lua")
    }

    fn new(owner: &Rc<Popup>) -> Rc<Keybinds> {
        let (root, status) = new_page();
        let entry = Entry::new();
        entry.set_placeholder_text(Some("Search keys or actions"));
        root.append(&entry);
        let list = group();
        root.append(&list);
        let row = GBox::new(Orientation::Horizontal, 8);
        let o = owner.clone();
        row.append(&chip("Edit binds.lua", move || {
            proc::fire(&["kitty", "-e", "micro", &Keybinds::path().to_string_lossy()]);
            o.hide();
        }));
        let st = status.clone();
        row.append(&chip("Reload Hyprland", move || {
            proc::fire(&["hyprctl", "reload"]);
            st.set_text("Reloaded");
        }));
        root.append(&row);
        root.append(&status);
        let page = Rc::new(Keybinds { root, rows: RefCell::default(), entry, list });
        let p = page.clone();
        page.entry.connect_changed(move |_| p.render());
        page
    }

    fn render(&self) {
        clear(&self.list);
        let q = self.entry.text().trim().to_lowercase();
        let rows = self.rows.borrow();
        let shown: Vec<_> = rows.iter().filter(|(k, a)| format!("{k} {a}").to_lowercase().contains(&q)).take(60).collect();
        if shown.is_empty() {
            let none = dim("No keybinds found");
            none.add_css_class("srow");
            self.list.append(&none);
            return;
        }
        for (keys, act) in shown {
            let row = GBox::new(Orientation::Horizontal, 12);
            row.add_css_class("srow");
            let k = label(keys, Some("plain"), 0.0, false);
            k.set_size_request(190, -1);
            let a = label(act, Some("dimtext"), 0.0, true);
            a.set_ellipsize(pango::EllipsizeMode::End);
            row.append(&k);
            row.append(&a);
            add_row(&self.list, &row);
        }
    }
}

impl Page for Keybinds {
    fn root(&self) -> &GBox {
        &self.root
    }
    fn on_show(&self) {
        self.entry.set_text("");
        *self.rows.borrow_mut() = sl::parse_binds(&sl::read(&Keybinds::path()));
        self.render();
    }
}

// ---------------------------------------------------------------- startup
struct Startup {
    root: GBox,
    list: GBox,
    status: Label,
}

impl Startup {
    fn path() -> PathBuf {
        sl::hypr_dir().join("components/autostart.lua")
    }

    fn new() -> Rc<Startup> {
        let (root, status) = new_page();
        root.append(&sec("Runs at login"));
        let list = group();
        root.append(&list);
        root.append(&dim("Changes apply the next time you log in."));
        root.append(&status);
        Rc::new(Startup { root, list, status })
    }

    fn render(self: &Rc<Self>) {
        clear(&self.list);
        let items = sl::parse_autostart(&sl::read(&Startup::path()));
        if items.is_empty() {
            let none = dim("No simple autostart entries found");
            none.add_css_class("srow");
            self.list.append(&none);
            return;
        }
        for it in items {
            let row = GBox::new(Orientation::Horizontal, 10);
            row.add_css_class("srow");
            let name = label(&it.text, Some("plain"), 0.0, true);
            name.set_ellipsize(pango::EllipsizeMode::Middle);
            let sw = Switch::new();
            sw.set_valign(Align::Center);
            sw.set_active(it.enabled);
            if it.protected {
                sw.set_sensitive(false);
                name.set_text(&format!("{}  (needed by the popups)", it.text));
            }
            let (page, idx) = (self.clone(), it.idx);
            sw.connect_state_set(move |_, state| {
                let p = Startup::path();
                sl::backup_once(&p);
                let _ = sl::write_atomic(&p, &sl::set_autostart(&sl::read(&p), idx, state));
                page.status.set_text("Saved — takes effect next login");
                glib::Propagation::Proceed
            });
            row.append(&name);
            row.append(&sw);
            add_row(&self.list, &row);
        }
    }
}

struct StartupPage(Rc<Startup>);
impl Page for StartupPage {
    fn root(&self) -> &GBox {
        &self.0.root
    }
    fn on_show(&self) {
        self.0.render();
    }
}

// ---------------------------------------------------------------- shell on/off
fn set_shell(key: &str, on: bool) {
    let home = sl::home();
    let bin = |name: &str| home.join(".local/bin").join(name);
    let toggle_proc = |name: &str| {
        if on {
            proc::fire(&[&bin(name).to_string_lossy()]);
        } else {
            proc::fire(&["pkill", "-x", name]);
        }
    };
    match key {
        "dock" => toggle_proc("glasswing-dock"),
        "widgets" => toggle_proc("glass-widgets"),
        "bar" => {
            if on {
                // wait for a still-exiting waybar to finish, then start a fresh one
                proc::fire(&["sh", "-c", "i=0; while pgrep -x waybar >/dev/null && [ $i -lt 20 ]; do sleep 0.25; i=$((i+1)); done; pgrep -x waybar >/dev/null || exec waybar"]);
            } else {
                proc::fire(&["pkill", "-x", "waybar"]);
            }
        }
        _ => {}
    }
}

struct ShellPage {
    root: GBox,
    syncing: Cell<bool>,
    switches: Vec<(&'static str, Switch)>,
    items: Vec<(&'static str, Switch)>,
}

const WIDGET_ROWS: [(&str, &str); 11] = [
    ("digital", "Digital clock"), ("music", "Music"), ("photo2", "Photos 2"),
    ("clock", "Clock"), ("weather", "Weather"), ("photo", "Photos"), ("calendar", "Calendar"),
    ("battery", "Battery"), ("reminders", "Reminders"), ("quote", "Quote"), ("sysmon", "System monitor"),
];

impl ShellPage {
    fn new() -> Rc<ShellPage> {
        let (root, status) = new_page();
        let cfg = config::load();
        let grp = group();
        let mut switches = Vec::new();
        for (key, title) in [("dock", "Dock"), ("widgets", "Desktop widgets"), ("bar", "Top bar")] {
            let sw = Switch::new();
            sw.set_active(cfg[key]["enabled"].as_bool().unwrap_or(true));
            add_row(&grp, &switch_row(title, &sw));
            switches.push((key, sw));
        }
        root.append(&grp);
        let wgrp = group();
        let mut items = Vec::new();
        for (id, title) in WIDGET_ROWS {
            let sw = Switch::new();
            sw.set_active(cfg["widgets"]["items"][id]["enabled"].as_bool().unwrap_or(true));
            add_row(&wgrp, &switch_row(title, &sw));
            items.push((id, sw));
        }
        root.append(&wgrp);
        root.append(&dim("Changes apply right away and are remembered."));
        root.append(&status);
        let page = Rc::new(ShellPage { root, syncing: Cell::new(false), switches, items });
        for (id, sw) in &page.items {
            let (p, id) = (page.clone(), *id);
            sw.connect_state_set(move |_, state| {
                if !p.syncing.get() {
                    let mut cfg = config::load();
                    cfg["widgets"]["items"][id]["enabled"] = state.into();
                    let _ = config::save(&cfg); // glass-widgets watches shell.json
                }
                glib::Propagation::Proceed
            });
        }
        for (key, sw) in &page.switches {
            let (p, key, st) = (page.clone(), *key, status.clone());
            sw.connect_state_set(move |_, state| {
                if !p.syncing.get() {
                    let mut cfg = config::load();
                    cfg[key]["enabled"] = state.into();
                    let _ = config::save(&cfg);
                    set_shell(key, state);
                    let name = match key { "dock" => "Dock", "widgets" => "Widgets", _ => "Top bar" };
                    st.set_text(&format!("{name}{}", if state { " on" } else { " off" }));
                }
                glib::Propagation::Proceed
            });
        }
        page
    }
}

impl Page for ShellPage {
    fn root(&self) -> &GBox {
        &self.root
    }
    fn on_show(&self) {
        let cfg = config::load();
        self.syncing.set(true);
        for (key, sw) in &self.switches {
            sw.set_active(cfg[*key]["enabled"].as_bool().unwrap_or(true));
        }
        for (id, sw) in &self.items {
            sw.set_active(cfg["widgets"]["items"][*id]["enabled"].as_bool().unwrap_or(true));
        }
        for (id, sw) in &self.items {
            sw.set_active(cfg["widgets"]["items"][*id]["enabled"].as_bool().unwrap_or(true));
        }
        self.syncing.set(false);
    }
}

// ---------------------------------------------------------------- dock
/// Position, icon size and auto-hide. Saved to shell.json; the running dock applies it live.
struct DockPage {
    root: GBox,
    syncing: Cell<bool>,
    pos: RefCell<String>,
    pos_btns: Vec<(&'static str, Button)>,
    size: Scale,
    size_val: Label,
    autohide: Switch,
    delay: Scale,
    delay_val: Label,
    save_timer: Cell<Option<glib::SourceId>>,
    status: Label,
}

const POSITIONS: [(&str, &str); 3] = [("bottom", "Bottom"), ("left", "Left"), ("right", "Right")];

fn slider_row(title: &str, min: f64, max: f64, step: f64) -> (GBox, Scale, Label) {
    let row = GBox::new(Orientation::Horizontal, 12);
    row.add_css_class("srow");
    row.append(&label(title, Some("plain"), 0.0, true));
    let scale = Scale::with_range(Orientation::Horizontal, min, max, step);
    scale.set_draw_value(false);
    scale.set_size_request(210, -1);
    scale.set_valign(Align::Center);
    let val = label("", Some("pct"), 1.0, false);
    val.set_size_request(54, -1);
    row.append(&scale);
    row.append(&val);
    (row, scale, val)
}

impl DockPage {
    fn new() -> Rc<DockPage> {
        let (root, status) = new_page();
        let grp = group();

        // position: Bottom | Left | Right
        let prow = GBox::new(Orientation::Horizontal, 8);
        prow.add_css_class("srow");
        prow.append(&label("Position", Some("plain"), 0.0, true));
        let mut pos_btns = Vec::new();
        for (key, name) in POSITIONS {
            let b = Button::with_label(name);
            b.add_css_class("chip");
            prow.append(&b);
            pos_btns.push((key, b));
        }
        add_row(&grp, &prow);

        let (srow, size, size_val) = slider_row("Icon size", 32.0, 72.0, 2.0);
        add_row(&grp, &srow);
        let autohide = Switch::new();
        add_row(&grp, &switch_row("Auto-hide", &autohide));
        let (drow, delay, delay_val) = slider_row("Hide delay", 1.0, 15.0, 1.0);
        add_row(&grp, &drow);
        root.append(&grp);
        let hint = dim("Changes apply to the dock instantly.");
        root.append(&hint);
        root.append(&status);

        let page = Rc::new(DockPage {
            root,
            syncing: Cell::new(false),
            pos: RefCell::new("bottom".into()),
            pos_btns,
            size,
            size_val,
            autohide,
            delay,
            delay_val,
            save_timer: Cell::new(None),
            status,
        });
        for (key, b) in &page.pos_btns {
            let (p, key) = (page.clone(), *key);
            b.connect_clicked(move |_| {
                *p.pos.borrow_mut() = key.to_string();
                p.mark_pos();
                p.changed();
            });
        }
        let p = page.clone();
        page.size.connect_value_changed(move |_| p.changed());
        let p = page.clone();
        page.delay.connect_value_changed(move |_| p.changed());
        let p = page.clone();
        page.autohide.connect_active_notify(move |_| {
            p.delay.set_sensitive(p.autohide.is_active());
            p.changed();
        });
        page
    }

    fn mark_pos(&self) {
        let cur = self.pos.borrow().clone();
        for (k, b) in &self.pos_btns {
            if *k == cur {
                b.add_css_class("current");
            } else {
                b.remove_css_class("current");
            }
        }
    }

    fn update_labels(&self) {
        self.size_val.set_text(&format!("{} px", self.size.value() as i32));
        self.delay_val.set_text(&format!("{} s", self.delay.value() as i32));
    }

    /// Any control changed: refresh labels and save shortly after (so dragging a slider doesn't spam the disk).
    fn changed(self: &Rc<Self>) {
        self.update_labels();
        if self.syncing.get() {
            return;
        }
        if let Some(id) = self.save_timer.take() {
            id.remove();
        }
        let p = self.clone();
        self.save_timer.set(Some(glib::timeout_add_local_once(Duration::from_millis(150), move || {
            p.save_timer.set(None);
            p.save();
        })));
    }

    fn save(&self) {
        let mut cfg = config::load();
        cfg["dock"]["position"] = self.pos.borrow().clone().into();
        cfg["dock"]["icon_size"] = (self.size.value() as i64).into();
        cfg["dock"]["autohide"] = self.autohide.is_active().into();
        cfg["dock"]["hide_delay"] = (self.delay.value() as i64).into();
        match config::save(&cfg) {
            Ok(()) => self.status.set_text("Saved"),
            Err(e) => self.status.set_text(&e.to_string()),
        }
    }
}

impl Page for DockPage {
    fn root(&self) -> &GBox {
        &self.root
    }
    fn on_show(&self) {
        let cfg = config::load();
        let d = &cfg["dock"];
        self.syncing.set(true);
        *self.pos.borrow_mut() = d["position"].as_str().unwrap_or("bottom").to_string();
        self.mark_pos();
        self.size.set_value(d["icon_size"].as_f64().unwrap_or(44.0).clamp(32.0, 72.0));
        self.autohide.set_active(d["autohide"].as_bool().unwrap_or(true));
        self.delay.set_value(d["hide_delay"].as_f64().unwrap_or(5.0).clamp(1.0, 15.0));
        self.delay.set_sensitive(self.autohide.is_active());
        self.update_labels();
        self.status.set_text("");
        self.syncing.set(false);
    }
}

// ---------------------------------------------------------------- system
struct StatGraph {
    root: GBox,
    area: DrawingArea,
    fraction: Rc<Cell<f64>>,
    pct: Label,
    detail: Label,
}

impl StatGraph {
    fn new(title: &str, color: (u8, u8, u8)) -> StatGraph {
        let root = GBox::new(Orientation::Vertical, 6);
        root.append(&sec(title));
        let fraction = Rc::new(Cell::new(0.0f64));
        let area = DrawingArea::new();
        area.set_size_request(148, 148);
        area.set_halign(Align::Center);
        area.add_css_class("statgraph");
        let (f, c) = (fraction.clone(), (color.0 as f64 / 255.0, color.1 as f64 / 255.0, color.2 as f64 / 255.0));
        area.set_draw_func(move |_, cr, w, h| {
            if w <= 8 || h <= 8 {
                return;
            }
            let (cx, cy) = (w as f64 / 2.0, h as f64 / 2.0);
            let radius = (w.min(h) as f64) / 2.0 - 10.0;
            let thick = (radius * 0.30).max(12.0);
            let ring = radius - thick / 2.0;
            let start = -std::f64::consts::FRAC_PI_2;
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.085);
            cr.set_line_width(thick);
            cr.set_line_cap(gtk4::cairo::LineCap::Butt);
            cr.arc(cx, cy, ring, 0.0, 2.0 * std::f64::consts::PI);
            let _ = cr.stroke();
            let frac = f.get();
            if frac > 0.0 {
                cr.set_source_rgba(c.0, c.1, c.2, 0.96);
                cr.set_line_width(thick);
                cr.set_line_cap(if frac < 0.98 { gtk4::cairo::LineCap::Round } else { gtk4::cairo::LineCap::Butt });
                if frac >= 0.999 {
                    cr.arc(cx, cy, ring, 0.0, 2.0 * std::f64::consts::PI);
                } else {
                    cr.arc(cx, cy, ring, start, start + 2.0 * std::f64::consts::PI * frac);
                }
                let _ = cr.stroke();
            }
        });
        let overlay = Overlay::new();
        overlay.set_halign(Align::Center);
        overlay.set_child(Some(&area));
        let mid = GBox::new(Orientation::Vertical, 0);
        mid.set_halign(Align::Center);
        mid.set_valign(Align::Center);
        mid.set_can_target(false);
        let pct = Label::new(None);
        let used = Label::new(Some("USED"));
        used.add_css_class("dimtext");
        mid.append(&pct);
        mid.append(&used);
        overlay.add_overlay(&mid);
        root.append(&overlay);
        let detail = dim("");
        detail.set_wrap(true);
        detail.set_justify(gtk4::Justification::Center);
        root.append(&detail);
        StatGraph { root, area, fraction, pct, detail }
    }

    fn update(&self, fraction: f64, detail: &str) {
        let f = fraction.clamp(0.0, 1.0);
        self.fraction.set(f);
        self.pct.set_markup(&format!("<span size='xx-large' weight='bold' foreground='white'>{:.0}%</span>", f * 100.0));
        self.detail.set_text(detail);
        self.area.queue_draw();
    }
}

struct System {
    owner: Rc<Popup>,
    root: GBox,
    status: Label,
    always: Switch,
    hint: Label,
    ram: StatGraph,
    swap: Label,
    disk: StatGraph,
    disk_extra: Label,
    glance: Label,
    syncing: Cell<bool>,
    busy: Cell<bool>,
    timer: Cell<bool>,
}

const HINT_OFF: &str = "Keeps Settings open and blocks the lock screen while enabled.";
const HINT_ON: &str = "Settings stays open; automatic and manual locking are blocked.";

pub fn apply_lock_state(on: bool) {
    if on {
        proc::fire(&["pkill", "-x", "hypridle"]);
    } else {
        proc::fire(&["sh", "-c", "pgrep -x hypridle >/dev/null || setsid -f hypridle"]);
    }
}

impl System {
    fn new(owner: &Rc<Popup>) -> Rc<System> {
        let (root, status) = new_page();
        root.append(&sec("Settings window"));
        let always = Switch::new();
        let agrp = group();
        agrp.append(&switch_row("Always on", &always));
        root.append(&agrp);
        let hint = dim(HINT_OFF);
        hint.set_wrap(true);
        root.append(&hint);
        let ram = StatGraph::new("RAM", accent::compute(&accent::kitty_path()));
        let rgrp = group();
        ram.root.add_css_class("spad");
        rgrp.append(&ram.root);
        root.append(&rgrp);
        let swap = dim("");
        root.append(&swap);
        let home_name = sl::home().file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        let disk = StatGraph::new(&format!("Disk · {home_name}"), (159, 216, 192));
        let dgrp = group();
        disk.root.add_css_class("spad");
        dgrp.append(&disk.root);
        root.append(&dgrp);
        let disk_extra = dim("");
        root.append(&disk_extra);
        root.append(&sec("At a glance"));
        let glance = dim("");
        glance.set_wrap(true);
        glance.add_css_class("srow");
        let ggrp = group();
        ggrp.append(&glance);
        root.append(&ggrp);
        let page = Rc::new(System {
            owner: owner.clone(),
            root,
            status: status.clone(),
            always,
            hint,
            ram,
            swap,
            disk,
            disk_extra,
            glance,
            syncing: Cell::new(false),
            busy: Cell::new(false),
            timer: Cell::new(false),
        });
        let p = page.clone();
        let refresh = chip("Refresh now", move || p.refresh());
        refresh.set_halign(Align::Start);
        page.root.append(&refresh);
        page.root.append(&status);

        let p = page.clone();
        page.always.connect_state_set(move |_, on| {
            if !p.syncing.get() {
                let mut s = sl::load_settings();
                s["settings_always_on"] = on.into();
                match sl::save_settings(&s) {
                    Ok(()) => {
                        p.owner.set_always_on(on);
                        apply_lock_state(on);
                        p.hint.set_text(if on { HINT_ON } else { HINT_OFF });
                        p.status.set_text(if on { "Always on" } else { "Always on off" });
                    }
                    Err(e) => p.status.set_text(&e.to_string()),
                }
            }
            glib::Propagation::Proceed
        });
        page
    }

    fn refresh(self: &Rc<Self>) {
        if self.busy.replace(true) {
            return;
        }
        let p = self.clone();
        bg(sl::system_snapshot, move |s| {
            p.busy.set(false);
            let sz = sl::human_size;
            p.ram.update(
                s.ram.fraction,
                &format!("{} of {} used · {} available", sz(s.ram.used), sz(s.ram.total), sz(s.ram.extra)),
            );
            p.swap.set_text(&if s.swap.total > 0.0 {
                format!("Swap: {} of {} used", sz(s.swap.used), sz(s.swap.total))
            } else {
                "Swap: disabled".to_string()
            });
            p.disk.update(s.disk.fraction, &format!("{} of {} used · {} free", sz(s.disk.used), sz(s.disk.total), sz(s.disk.extra)));
            p.disk_extra.set_text(&format!("Mount: {}", sl::home().display()));
            let temp = s.temp.filter(|t| *t > 0.0).map(|t| format!(" · {t:.0}°C")).unwrap_or_default();
            p.glance.set_text(&format!(
                "Load {:.2} / {} cores · Uptime {} · {} processes{}",
                s.load, s.cores, sl::human_duration(s.uptime), s.processes, temp
            ));
        });
    }
}

struct SystemPage(Rc<System>);
impl Page for SystemPage {
    fn root(&self) -> &GBox {
        &self.0.root
    }
    fn on_show(&self) {
        let s = &self.0;
        s.syncing.set(true);
        s.always.set_active(s.owner.always_on());
        s.hint.set_text(if s.owner.always_on() { HINT_ON } else { HINT_OFF });
        s.syncing.set(false);
        s.refresh();
        if !s.timer.replace(true) {
            let s = s.clone();
            glib::timeout_add_seconds_local(2, move || {
                if !s.owner.visible() {
                    s.timer.set(false);
                    return glib::ControlFlow::Break;
                }
                s.refresh();
                glib::ControlFlow::Continue
            });
        }
    }
}

// ---------------------------------------------------------------- window
struct Settings {
    stack: Stack,
    title: Label,
    nav: Vec<(&'static str, Button)>,
    pages: Vec<(&'static str, Rc<dyn Page>)>,
}

impl Settings {
    fn go(&self, title: &str, show: bool) {
        self.stack.set_visible_child_name(title);
        self.title.set_text(title);
        for (t, b) in &self.nav {
            if *t == title {
                b.add_css_class("current");
            } else {
                b.remove_css_class("current");
            }
        }
        if show {
            if let Some((_, p)) = self.pages.iter().find(|(t, _)| *t == title) {
                p.on_show();
            }
        }
    }

    fn on_show(&self) {
        let name = self.stack.visible_child_name().map(|s| s.to_string());
        if let Some((_, p)) = self.pages.iter().find(|(t, _)| Some(*t) == name.as_deref()).or(self.pages.first()) {
            p.on_show();
        }
    }
}

fn tile_for(title: &str) -> usize {
    match title {
        "Look & feel" => 0,
        "Wallpaper & theme" => 1,
        "Login screen" => 2,
        "Screen lock" => 3,
        "System" => 4,
        "Launcher" => 5,
        "Quick links" => 6,
        "Keybinds" => 7,
        "Startup" => 8,
        "App Uninstaller" => 9,
        "Shell" => 10,
        "Dock" => 11,
        _ => 4,
    }
}

/// Sidebar row: coloured icon tile + title.
fn nav_button(icon: &str, title: &str) -> Button {
    let btn = Button::new();
    btn.add_css_class("snav");
    let row = GBox::new(Orientation::Horizontal, 10);
    let tile = Label::new(Some(icon));
    tile.add_css_class("stile");
    tile.add_css_class(&format!("tile{}", tile_for(title)));
    tile.set_halign(Align::Center);
    tile.set_valign(Align::Center);
    row.append(&tile);
    row.append(&label(title, Some("plain"), 0.0, true));
    btn.set_child(Some(&row));
    btn
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let always = sl::load_settings()["settings_always_on"].as_bool().unwrap_or(false);
    apply_lock_state(always);
    let p = Popup::new(app, Opts { width: 880, centered: true, autohide: false, top: 70 });
    p.set_always_on(always);

    let body = GBox::new(Orientation::Horizontal, 16);

    // ---- sidebar: search + grouped pages (no window dots; Esc closes)
    let side = GBox::new(Orientation::Vertical, 2);
    side.add_css_class("sside");
    side.set_size_request(232, -1);
    side.set_hexpand(false);
    let search = SearchEntry::new();
    search.add_css_class("ssearch");
    search.set_placeholder_text(Some("Search"));
    side.append(&search);

    // ---- content: big title + the pages
    let main = GBox::new(Orientation::Vertical, 0);
    main.set_hexpand(true);
    let title = Label::new(None);
    title.add_css_class("stitle");
    title.set_xalign(0.0);
    main.append(&title);
    let stack = Stack::new();
    stack.set_hexpand(true);

    let pages: Vec<(&'static str, &'static str, Rc<dyn Page>)> = vec![
        ("󰔎", "Look & feel", Legacy::new(&p, "Look & feel")),
        ("󰸉", "Wallpaper & theme", Legacy::new(&p, "Wallpaper & theme")),
        ("󰍂", "Login screen", Legacy::new(&p, "Login screen")),
        ("󰌾", "Screen lock", Legacy::new(&p, "Screen lock")),
        ("󰈺", "System", Rc::new(SystemPage(System::new(&p)))),
        ("󰀻", "Dock", DockPage::new()),
        ("󰍉", "Launcher", Legacy::new(&p, "Launcher")),
        ("󰖩", "Quick links", Links::new(&p)),
        ("󰌌", "Keybinds", Keybinds::new(&p)),
        ("󰐥", "Startup", Rc::new(StartupPage(Startup::new()))),
        ("󰏖", "App Uninstaller", Legacy::new(&p, "App Uninstaller")),
        ("󰍹", "Shell", ShellPage::new()),
        ("󰋩", "Pictures", pictures::PicturesPage::new()),
        ("󰔎", "Glass", glass::GlassPage::new()),
    ];
    // a gap before these pages, like the grouped sidebar in System Settings
    let group_starts = [4usize, 8];

    let st = Rc::new(RefCell::new(None::<Rc<Settings>>));
    let mut nav = Vec::new();
    let mut list = Vec::new();
    for (i, (icon, ptitle, page)) in pages.into_iter().enumerate() {
        let sc = ScrolledWindow::new();
        sc.set_policy(PolicyType::Never, PolicyType::Automatic);
        sc.set_min_content_height(500);
        sc.set_max_content_height(500);
        sc.set_child(Some(page.root()));
        stack.add_named(&sc, Some(ptitle));
        let st2 = st.clone();
        let btn = nav_button(icon, ptitle);
        btn.connect_clicked(move |_| {
            if let Some(s) = st2.borrow().as_ref() {
                s.go(ptitle, true);
            }
        });
        if group_starts.contains(&i) {
            btn.set_margin_top(14);
        }
        side.append(&btn);
        nav.push((ptitle, btn));
        list.push((ptitle, page));
    }
    main.append(&stack);
    body.append(&side);
    body.append(&main);
    p.root.append(&body);

    // search filters the sidebar; Enter jumps to the first match
    let settings = Rc::new(Settings { stack, title, nav, pages: list });
    let s2 = settings.clone();
    search.connect_search_changed(move |e| {
        let q = e.text().trim().to_lowercase();
        for (t, b) in &s2.nav {
            b.set_visible(q.is_empty() || t.to_lowercase().contains(&q));
        }
    });
    let s2 = settings.clone();
    search.connect_activate(move |e| {
        let q = e.text().trim().to_lowercase();
        if let Some((t, _)) = s2.nav.iter().find(|(t, _)| q.is_empty() || t.to_lowercase().contains(&q)) {
            s2.go(t, true);
        }
    });

    settings.go("System", false); // first page that is fully native
    *st.borrow_mut() = Some(settings.clone());
    let win = p.win.clone();
    p.set_on_show(move || {
        GtkWindowExt::set_focus(&win, gtk4::Widget::NONE); // don't open with the search box focused
        settings.on_show();
    });
    p
}
