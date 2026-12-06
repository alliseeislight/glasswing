use crate::popup::{Opts, Popup};
use crate::ui::*;
use glasswing_core::proc::run;
use gtk4::prelude::*;
use gtk4::{Box as GBox, Button, Label, Orientation, ProgressBar, Separator};
use std::{cell::Cell, collections::HashMap, fs, path::{Path, PathBuf}, rc::Rc, time::Duration};

const PS: &str = "/sys/class/power_supply";
const PROFILES: [(&str, &str, &str); 3] =
    [("power-saver", "󰾆", "Saver"), ("balanced", "󰾅", "Balanced"), ("performance", "󰓅", "Performance")];

struct Snap {
    cap: i32,
    text: String,
    plugged: bool,
    left: String,
    mode: String,
}

fn read(path: &Path) -> String {
    fs::read_to_string(path).map(|s| s.trim().to_string()).unwrap_or_default()
}

fn find_battery() -> Option<PathBuf> {
    let mut v: Vec<PathBuf> = fs::read_dir(PS)
        .ok()?
        .filter_map(|e| e.ok())
        .filter(|e| e.file_name().to_string_lossy().starts_with("BAT"))
        .map(|e| e.path())
        .collect();
    v.sort();
    v.into_iter().next()
}

fn ac_online() -> bool {
    fs::read_dir(PS).map_or(false, |d| {
        d.filter_map(|e| e.ok()).any(|e| read(&e.path().join("type")) == "Mains" && read(&e.path().join("online")) == "1")
    })
}

fn snapshot(bat: &Path) -> Snap {
    let cap = read(&bat.join("capacity")).parse().unwrap_or(0);
    let status = read(&bat.join("status"));
    let limit = read(&bat.join("charge_control_end_threshold"));
    let ac = ac_online();
    let (text, plugged) = if status == "Charging" {
        ("Charging".to_string(), true)
    } else if status == "Full" {
        ("Fully charged".to_string(), true)
    } else if ac {
        let mut t = "Plugged in".to_string();
        if limit.parse::<i32>().map_or(false, |l| l < 100) {
            t += &format!(" · limit {limit}%");
        }
        (t, true)
    } else {
        ("On battery".to_string(), false)
    };
    let mut left = String::new();
    if let Some(dev) = run(&["upower", "-e"]).lines().find(|l| l.contains("battery")) {
        for l in run(&["upower", "-i", dev.trim()]).lines() {
            let l = l.trim();
            if let Some(v) = l.strip_prefix("time to empty:") {
                left = format!("{} remaining", v.trim());
            } else if let Some(v) = l.strip_prefix("time to full:") {
                left = format!("{} until full", v.trim());
            }
        }
    }
    Snap { cap, text, plugged, left, mode: run(&["powerprofilesctl", "get"]).trim().to_string() }
}

struct Ui {
    big: Label,
    state: Label,
    bar: ProgressBar,
    time: Label,
    chips: HashMap<&'static str, Button>,
    timer: Cell<bool>,
    bat: PathBuf,
}

impl Ui {
    fn mark(&self, cur: &str) {
        for (k, b) in &self.chips {
            if *k == cur {
                b.add_css_class("current");
            } else {
                b.remove_css_class("current");
            }
        }
    }

    fn apply(&self, s: Snap) {
        self.big.set_text(&format!("{}%", s.cap));
        self.state.set_text(&s.text);
        self.bar.set_fraction(s.cap as f64 / 100.0);
        self.bar.remove_css_class("charging");
        self.bar.remove_css_class("low");
        if s.plugged {
            self.bar.add_css_class("charging");
        } else if s.cap <= 20 {
            self.bar.add_css_class("low");
        }
        self.time.set_text(&s.left);
        self.mark(&s.mode);
    }

    fn refresh(self: &Rc<Self>) {
        let (ui, bat) = (self.clone(), self.bat.clone());
        bg(move || snapshot(&bat), move |s| ui.apply(s));
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts::default());
    p.root.append(&title_row("Battery"));
    let Some(bat) = find_battery() else {
        p.root.append(&label("No battery found", Some("dimtext"), 0.0, false));
        return p;
    };

    let big = label("", Some("big"), 0.0, false);
    let state = label("", Some("dimtext"), 0.0, false);
    state.set_valign(gtk4::Align::End);
    state.set_margin_bottom(6);
    let top = GBox::new(Orientation::Horizontal, 12);
    top.append(&big);
    top.append(&state);
    p.root.append(&top);
    let bar = ProgressBar::new();
    p.root.append(&bar);
    let time = label("", Some("dimtext"), 0.0, false);
    p.root.append(&time);
    p.root.append(&Separator::new(Orientation::Horizontal));
    p.root.append(&label("POWER MODE", Some("sec"), 0.0, false));

    let row = GBox::new(Orientation::Horizontal, 8);
    row.set_homogeneous(true);
    let mut chips = HashMap::new();
    for (key, icon, name) in PROFILES {
        let b = Button::new();
        b.add_css_class("chip");
        let inner = GBox::new(Orientation::Vertical, 2);
        inner.append(&label(icon, Some("plain"), 0.5, false));
        inner.append(&label(name, Some("plain"), 0.5, false));
        b.set_child(Some(&inner));
        row.append(&b);
        chips.insert(key, b);
    }
    p.root.append(&row);

    let ui = Rc::new(Ui { big, state, bar, time, chips, timer: Cell::new(false), bat });
    for (key, b) in &ui.chips {
        let (ui, key) = (ui.clone(), *key);
        b.connect_clicked(move |_| {
            ui.mark(key);
            bg(move || { run(&["powerprofilesctl", "set", key]); }, |_| {});
        });
    }

    let q = p.clone();
    p.set_on_show(move || {
        ui.refresh();
        if !ui.timer.replace(true) {
            let (ui, q) = (ui.clone(), q.clone());
            gtk4::glib::timeout_add_local(Duration::from_secs(5), move || {
                if !q.visible() {
                    ui.timer.set(false);
                    return gtk4::glib::ControlFlow::Break;
                }
                ui.refresh();
                gtk4::glib::ControlFlow::Continue
            });
        }
    });
    p
}
