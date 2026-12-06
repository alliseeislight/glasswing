use crate::popup::{Opts, Popup};
use crate::ui::*;
use glasswing_core::proc::{fire, run, run_rc};
use gtk4::prelude::*;
use gtk4::{glib, Align, Box as GBox, Label, Orientation, Separator, Switch};
use std::{cell::Cell, rc::Rc, time::Duration};

struct Dev {
    mac: String,
    name: String,
    on: bool,
    icon: &'static str,
    batt: String,
}

fn icon_for(kind: &str) -> &'static str {
    let k = kind.to_lowercase();
    if k.contains("headset") || k.contains("headphone") {
        "󰋋"
    } else if k.contains("keyboard") {
        "󰌌"
    } else if k.contains("mouse") {
        "󰦋"
    } else if k.contains("phone") {
        "󰏲"
    } else if k.contains("audio") || k.contains("speaker") {
        "󰓃"
    } else {
        "󰂯"
    }
}

/// Names that are just a MAC address (aa:bb:cc:dd:ee:ff or with dashes) are skipped.
fn is_mac(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 17 && b.iter().enumerate().all(|(i, c)| if i % 3 == 2 { *c == b'-' || *c == b':' } else { c.is_ascii_hexdigit() })
}

fn devices() -> Vec<Dev> {
    let mut out = run(&["bluetoothctl", "devices", "Paired"]);
    if out.trim().is_empty() {
        out = run(&["bluetoothctl", "devices"]);
    }
    let mut res = Vec::new();
    for line in out.lines() {
        let parts: Vec<&str> = line.splitn(3, ' ').collect();
        if parts.len() < 3 || parts[0] != "Device" || is_mac(parts[2]) {
            continue;
        }
        let (mac, name) = (parts[1], parts[2]);
        let info = run(&["bluetoothctl", "info", mac]);
        let (mut kind, mut batt) = (String::new(), String::new());
        for l in info.lines() {
            let l = l.trim();
            if let Some(v) = l.strip_prefix("Icon:") {
                kind = v.trim().to_string();
            } else if l.starts_with("Battery Percentage:") {
                if let (Some(a), Some(b)) = (l.rfind('('), l.rfind(')')) {
                    if a < b {
                        batt = format!("{}%", &l[a + 1..b]);
                    }
                }
            }
        }
        res.push(Dev { mac: mac.into(), name: name.into(), on: info.contains("Connected: yes"), icon: icon_for(&kind), batt });
    }
    res.sort_by_key(|d| (!d.on, d.name.to_lowercase()));
    res
}

struct Ui {
    popup: Rc<Popup>,
    guard: Cell<bool>,
    sw: Switch,
    list: GBox,
    status: Label,
}

impl Ui {
    fn refresh_once(self: &Rc<Self>) {
        if self.popup.visible() {
            self.refresh();
        }
    }

    fn refresh(self: &Rc<Self>) {
        if !self.sw.is_active() {
            clear(&self.list);
            self.list.append(&label("Bluetooth is off", Some("dimtext"), 0.0, false));
            return;
        }
        let ui = self.clone();
        bg(devices, move |d| ui.build_list(d));
    }

    fn build_list(self: &Rc<Self>, devs: Vec<Dev>) {
        clear(&self.list);
        if devs.is_empty() {
            self.list.append(&label("No paired devices", Some("dimtext"), 0.0, false));
            return;
        }
        for d in devs {
            let mut bits = Vec::new();
            if !d.batt.is_empty() {
                bits.push(d.batt.clone());
            }
            if d.on {
                bits.push("󰄬".to_string());
            }
            let (ui, mac, name, on) = (self.clone(), d.mac.clone(), d.name.clone(), d.on);
            self.list.append(&item(d.icon, &d.name, &bits.join("  "), d.on, move || {
                ui.toggle_dev(&mac, &name, on)
            }));
        }
    }

    fn toggle_dev(self: &Rc<Self>, mac: &str, name: &str, on: bool) {
        self.status.set_text(&format!("{} {}…", if on { "Disconnecting from" } else { "Connecting to" }, name));
        let (ui, mac) = (self.clone(), mac.to_string());
        bg(
            move || run_rc(&["bluetoothctl", if on { "disconnect" } else { "connect" }, &mac], 25).0,
            move |rc| {
                ui.status.set_text(if rc == 0 { "" } else { "That didn't work — is the device on?" });
                ui.refresh();
            },
        );
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts::default());
    let sw = Switch::new();
    sw.set_valign(Align::Center);
    p.root.append(&title_row_with("Bluetooth", &sw));
    let list = GBox::new(Orientation::Vertical, 2);
    list.append(&label("Loading…", Some("dimtext"), 0.0, false));
    p.root.append(&scrolled(&list, 330));
    let status = label("", Some("dimtext"), 0.0, false);
    p.root.append(&status);
    if !run(&["which", "blueman-manager"]).trim().is_empty() {
        p.root.append(&Separator::new(Orientation::Horizontal));
        let q = p.clone();
        p.root.append(&footer_button("󰒓  Bluetooth settings", move || {
            fire(&["blueman-manager"]);
            q.hide();
        }));
    }

    let ui = Rc::new(Ui { popup: p.clone(), guard: Cell::new(false), sw, list, status });
    let u = ui.clone();
    ui.sw.connect_state_set(move |_, state| {
        if !u.guard.get() {
            let u = u.clone();
            bg(
                move || run(&["bluetoothctl", "power", if state { "on" } else { "off" }]),
                move |_| {
                    glib::timeout_add_local_once(Duration::from_millis(1200), move || u.refresh_once());
                },
            );
        }
        glib::Propagation::Proceed
    });
    p.set_on_show(move || {
        ui.status.set_text("");
        let u = ui.clone();
        bg(|| run(&["bluetoothctl", "show"]).contains("Powered: yes"), move |on| {
            u.guard.set(true);
            u.sw.set_active(on);
            u.guard.set(false);
            u.refresh();
        });
    });
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mac_detection() {
        assert!(is_mac("AA:BB:CC:DD:EE:FF"));
        assert!(is_mac("aa-bb-cc-dd-ee-0f"));
        assert!(!is_mac("WH-1000XM4"));
        assert!(!is_mac("AA:BB:CC:DD:EE"));
    }
}
