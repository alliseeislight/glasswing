use crate::layer::{self, Edge, Keys};
use crate::popup::{Opts, Popup};
use crate::ui::*;
use glasswing_core::proc::run;
use gtk4::prelude::*;
use gtk4::{gdk, glib, Align, Box as GBox, Label, Orientation, ProgressBar};
use std::{cell::Cell, rc::Rc, time::Duration};

const HIDE_MS: u64 = 1400;
const SINK: &str = "@DEFAULT_AUDIO_SINK@";

fn bright_state() -> i32 {
    run(&["brightnessctl", "-m"])
        .split(',')
        .find_map(|s| s.trim().strip_suffix('%').and_then(|n| n.parse().ok()))
        .unwrap_or(0)
}

/// Do the change, then report (icon, percent) for the overlay.
fn act(kind: &str, action: &str) -> (&'static str, i32) {
    if kind == "volume" {
        match action {
            "up" => { run(&["wpctl", "set-volume", "-l", "1.0", SINK, "5%+"]); }
            "down" => { run(&["wpctl", "set-volume", SINK, "5%-"]); }
            "mute" => { run(&["wpctl", "set-mute", SINK, "toggle"]); }
            _ => {}
        }
        let (v, muted) = crate::volume::get(SINK);
        let icon = if muted || v == 0 { "󰝟" } else if v < 34 { "󰕿" } else if v < 67 { "󰖀" } else { "󰕾" };
        return (icon, if muted { 0 } else { v });
    }
    match action {
        "up" => { run(&["brightnessctl", "set", "5%+"]); }
        "down" => { run(&["brightnessctl", "-n1", "set", "5%-"]); }
        _ => {}
    }
    let b = bright_state();
    (if b < 34 { "󰃞" } else if b < 67 { "󰃟" } else { "󰃠" }, b)
}

pub struct Osd {
    pub popup: Rc<Popup>,
    icon: Label,
    bar: ProgressBar,
    pct: Label,
    timer: Cell<Option<glib::SourceId>>,
}

pub fn build(app: &gtk4::Application) -> Rc<Osd> {
    let p = Popup::new(app, Opts { width: 300, centered: false, autohide: false, top: 12 });
    p.win.add_css_class("osd");
    layer::anchor(&p.win, Edge::Top, false);
    layer::anchor(&p.win, Edge::Left, false);
    layer::anchor(&p.win, Edge::Bottom, true);
    layer::margin(&p.win, Edge::Bottom, 90);
    layer::keys(&p.win, Keys::None);

    p.root.remove_css_class("pad");
    p.root.add_css_class("osdpad");
    let row = GBox::new(Orientation::Horizontal, 14);
    row.set_valign(Align::Center);
    let icon = label("󰕾", Some("osdicon"), 0.5, false);
    let bar = ProgressBar::new();
    bar.set_hexpand(true);
    bar.set_valign(Align::Center);
    let pct = label("", Some("pct"), 1.0, false);
    row.append(&icon);
    row.append(&bar);
    row.append(&pct);
    p.root.append(&row);
    Rc::new(Osd { popup: p, icon, bar, pct, timer: Cell::new(None) })
}

impl Osd {
    pub fn trigger(self: &Rc<Self>, kind: &str, action: &str) {
        let (k, a, me) = (kind.to_string(), action.to_string(), self.clone());
        bg(move || act(&k, &a), move |(icon, pct)| me.update(icon, pct));
    }

    fn update(self: &Rc<Self>, icon: &str, pct: i32) {
        self.icon.set_text(icon);
        self.bar.set_fraction(pct.clamp(0, 100) as f64 / 100.0);
        self.pct.set_text(&format!("{pct}%"));
        let win = &self.popup.win;
        if !win.is_visible() {
            win.present();
            let w = win.clone();
            glib::idle_add_local_once(move || {
                // let clicks go straight through the overlay
                if let Some(surface) = w.surface() {
                    surface.set_input_region(&gdk::cairo::Region::create());
                }
            });
        }
        if let Some(id) = self.timer.take() {
            id.remove();
        }
        let me = self.clone();
        let id = glib::timeout_add_local_once(Duration::from_millis(HIDE_MS), move || {
            me.timer.set(None);
            me.popup.win.set_visible(false);
        });
        self.timer.set(Some(id));
    }
}
