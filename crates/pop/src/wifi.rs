use crate::popup::{Opts, Popup};
use crate::ui::*;
use glasswing_core::proc::{fire, run, run_rc};
use gtk4::prelude::*;
use gtk4::{glib, Align, Box as GBox, Button, Entry, Label, Orientation, Separator, Switch};
use std::{cell::{Cell, RefCell}, collections::HashSet, rc::Rc, time::Duration};

const SIG: [&str; 4] = ["󰤟", "󰤢", "󰤥", "󰤨"];

#[derive(Clone)]
struct Net {
    ssid: String,
    sig: i32,
    sec: bool,
    cur: bool,
}

fn unesc(s: &str) -> String {
    s.replace("\\:", ":").replace("\\\\", "\\")
}

fn scan() -> (Vec<Net>, HashSet<String>) {
    let out = run(&["nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "dev", "wifi", "list", "--rescan", "no"]);
    let mut nets: Vec<Net> = Vec::new();
    for line in out.lines() {
        let parts: Vec<&str> = line.splitn(4, ':').collect();
        if parts.len() < 4 {
            continue;
        }
        let ssid = unesc(parts[3]);
        if ssid.is_empty() {
            continue;
        }
        let sig = parts[1].parse().unwrap_or(0);
        let cur = parts[0].trim() == "*";
        let sec = !matches!(parts[2].trim(), "" | "--");
        match nets.iter_mut().find(|n| n.ssid == ssid) {
            None => nets.push(Net { ssid, sig, sec, cur }),
            Some(old) => {
                if cur || (!old.cur && sig > old.sig) {
                    *old = Net { ssid, sig, sec, cur };
                }
            }
        }
    }
    let mut saved = HashSet::new();
    for line in run(&["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"]).lines() {
        if let Some((name, typ)) = line.rsplit_once(':') {
            if typ == "802-11-wireless" {
                saved.insert(unesc(name));
            }
        }
    }
    nets.sort_by_key(|n| (!n.cur, -n.sig));
    (nets, saved)
}

struct Ui {
    popup: Rc<Popup>,
    guard: Cell<bool>,
    saved: RefCell<HashSet<String>>,
    pw_ssid: RefCell<Option<String>>,
    sw: Switch,
    list: GBox,
    status: Label,
    pw_box: GBox,
    entry: Entry,
}

impl Ui {
    fn say(&self, t: &str) {
        self.status.set_text(t);
    }

    fn refresh_once(self: &Rc<Self>) {
        if self.popup.visible() {
            self.refresh();
        }
    }

    fn refresh(self: &Rc<Self>) {
        if !self.sw.is_active() {
            clear(&self.list);
            self.list.append(&label("Wi-Fi is off", Some("dimtext"), 0.0, false));
            return;
        }
        let ui = self.clone();
        bg(scan, move |(nets, saved)| ui.build_list(nets, saved));
    }

    fn build_list(self: &Rc<Self>, nets: Vec<Net>, saved: HashSet<String>) {
        *self.saved.borrow_mut() = saved;
        clear(&self.list);
        if nets.is_empty() {
            self.list.append(&label("No networks found", Some("dimtext"), 0.0, false));
            return;
        }
        for n in nets {
            let trailing = if n.cur { "󰄬" } else if n.sec { "󰌾" } else { "" };
            let (ui, net) = (self.clone(), n.clone());
            self.list.append(&item(SIG[((n.sig / 25) as usize).min(3)], &n.ssid, trailing, n.cur, move || {
                ui.connect(net.clone(), None)
            }));
        }
    }

    fn connect(self: &Rc<Self>, net: Net, password: Option<String>) {
        if net.cur {
            return;
        }
        if net.sec && password.is_none() && !self.saved.borrow().contains(&net.ssid) {
            self.ask_password(&net.ssid);
            return;
        }
        self.pw_box.set_visible(false);
        self.say(&format!("Connecting to {}…", net.ssid));
        let (ui, n, pw) = (self.clone(), net.clone(), password.clone());
        bg(
            move || {
                let mut args = vec!["nmcli", "dev", "wifi", "connect", n.ssid.as_str()];
                if let Some(p) = pw.as_deref().filter(|p| !p.is_empty()) {
                    args.extend(["password", p]);
                }
                run_rc(&args, 35).0
            },
            move |rc| {
                if rc == 0 {
                    ui.say(&format!("Connected to {}", net.ssid));
                    ui.refresh();
                } else if net.sec && password.is_none() {
                    ui.ask_password(&net.ssid);
                } else {
                    ui.say("Couldn't connect — check the password");
                }
            },
        );
    }

    fn ask_password(&self, ssid: &str) {
        *self.pw_ssid.borrow_mut() = Some(ssid.to_string());
        self.say(&format!("Password for {ssid}"));
        self.entry.set_text("");
        self.pw_box.set_visible(true);
        self.entry.grab_focus();
    }

    fn submit_password(self: &Rc<Self>) {
        let pw = self.entry.text().to_string();
        let ssid = self.pw_ssid.borrow().clone();
        if let (Some(ssid), false) = (ssid, pw.is_empty()) {
            self.connect(Net { ssid, sig: 0, sec: true, cur: false }, Some(pw));
        }
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts::default());
    let sw = Switch::new();
    sw.set_valign(Align::Center);
    p.root.append(&title_row_with("Wi-Fi", &sw));

    let list = GBox::new(Orientation::Vertical, 2);
    list.append(&label("Loading…", Some("dimtext"), 0.0, false));
    p.root.append(&scrolled(&list, 330));
    let status = label("", Some("dimtext"), 0.0, false);
    p.root.append(&status);

    let pw_box = GBox::new(Orientation::Horizontal, 8);
    let entry = Entry::new();
    entry.set_visibility(false);
    entry.set_hexpand(true);
    entry.set_placeholder_text(Some("Password"));
    let go = Button::with_label("Join");
    go.add_css_class("chip");
    pw_box.append(&entry);
    pw_box.append(&go);
    pw_box.set_visible(false);
    p.root.append(&pw_box);

    if !run(&["which", "nm-connection-editor"]).trim().is_empty() {
        p.root.append(&Separator::new(Orientation::Horizontal));
        let q = p.clone();
        p.root.append(&footer_button("󰒓  Network settings", move || {
            fire(&["nm-connection-editor"]);
            q.hide();
        }));
    }

    let ui = Rc::new(Ui {
        popup: p.clone(),
        guard: Cell::new(false),
        saved: RefCell::default(),
        pw_ssid: RefCell::default(),
        sw,
        list,
        status,
        pw_box,
        entry,
    });

    let u = ui.clone();
    ui.entry.connect_activate(move |_| u.submit_password());
    let u = ui.clone();
    go.connect_clicked(move |_| u.submit_password());

    let u = ui.clone();
    ui.sw.connect_state_set(move |_, state| {
        if !u.guard.get() {
            let u = u.clone();
            bg(
                move || run(&["nmcli", "radio", "wifi", if state { "on" } else { "off" }]),
                move |_| {
                    glib::timeout_add_local_once(Duration::from_millis(1800), move || u.refresh_once());
                },
            );
        }
        glib::Propagation::Proceed
    });

    p.set_on_show(move || {
        ui.pw_box.set_visible(false);
        ui.entry.set_text("");
        ui.say("");
        let u = ui.clone();
        bg(|| run(&["nmcli", "radio", "wifi"]).trim() == "enabled", move |on| {
            u.guard.set(true);
            u.sw.set_active(on);
            u.guard.set(false);
            u.refresh();
        });
        let u = ui.clone();
        bg(|| run(&["nmcli", "dev", "wifi", "rescan"]), move |_| {
            glib::timeout_add_local_once(Duration::from_millis(2500), move || u.refresh_once());
        });
    });
    p
}
