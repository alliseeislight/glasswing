use crate::popup::{Opts, Popup};
use crate::ui::*;
use glasswing_core::proc::{fire, run};
use gtk4::prelude::*;
use gtk4::{Box as GBox, Button, Label, Orientation, Scale, Separator};
use std::{cell::Cell, rc::Rc};

const OUT: &str = "@DEFAULT_AUDIO_SINK@";
const INP: &str = "@DEFAULT_AUDIO_SOURCE@";

pub fn get(target: &str) -> (i32, bool) {
    let out = run(&["wpctl", "get-volume", target]);
    match out.split_whitespace().nth(1).and_then(|v| v.parse::<f64>().ok()) {
        Some(v) => ((v * 100.0).round() as i32, out.contains("MUTED")),
        None => (0, false),
    }
}

fn sinks() -> Vec<(String, String)> {
    let Ok(serde_json::Value::Array(list)) = serde_json::from_str(&run(&["pactl", "-f", "json", "list", "sinks"])) else {
        return vec![];
    };
    list.iter()
        .filter_map(|s| {
            let name = s.get("name")?.as_str()?.to_string();
            let desc = s.get("description").and_then(|d| d.as_str()).unwrap_or(&name).to_string();
            Some((name, desc))
        })
        .collect()
}

struct Row {
    target: &'static str,
    icon_on: &'static str,
    icon_off: &'static str,
    guard: Cell<bool>,
    root: GBox,
    btn: Button,
    scale: Scale,
    pct: Label,
}

impl Row {
    fn new(target: &'static str, icon_on: &'static str, icon_off: &'static str) -> Rc<Row> {
        let root = GBox::new(Orientation::Horizontal, 10);
        let btn = Button::with_label(icon_on);
        btn.add_css_class("mute");
        let scale = Scale::with_range(Orientation::Horizontal, 0.0, 100.0, 1.0);
        scale.set_draw_value(false);
        scale.set_hexpand(true);
        let pct = Label::new(None);
        pct.add_css_class("pct");
        root.append(&btn);
        root.append(&scale);
        root.append(&pct);
        let row = Rc::new(Row { target, icon_on, icon_off, guard: Cell::new(false), root, btn, scale, pct });

        let r = row.clone();
        row.scale.connect_value_changed(move |s| {
            if r.guard.get() {
                return;
            }
            let v = s.value() as i32;
            r.pct.set_text(&format!("{v}%"));
            fire(&["wpctl", "set-volume", r.target, &format!("{:.2}", v as f64 / 100.0)]);
        });
        let r = row.clone();
        row.btn.connect_clicked(move |_| {
            let (t, r) = (r.target, r.clone());
            bg(move || { run(&["wpctl", "set-mute", t, "toggle"]); get(t) }, move |res| r.apply(res));
        });
        row
    }

    fn refresh(self: &Rc<Self>) {
        let (t, r) = (self.target, self.clone());
        bg(move || get(t), move |res| r.apply(res));
    }

    fn apply(&self, (v, muted): (i32, bool)) {
        self.guard.set(true);
        self.scale.set_value(v as f64);
        self.guard.set(false);
        self.pct.set_text(&format!("{v}%"));
        self.btn.set_label(if muted { self.icon_off } else { self.icon_on });
    }
}

struct Ui {
    out: Rc<Row>,
    mic: Rc<Row>,
    devs: GBox,
}

impl Ui {
    fn build_devices(self: &Rc<Self>, cur: String, devs: Vec<(String, String)>) {
        clear(&self.devs);
        for (name, desc) in devs {
            let is_cur = name == cur;
            let (ui, n) = (self.clone(), name.clone());
            self.devs.append(&item(if is_cur { "󰄬" } else { "󰓃" }, &desc, "", is_cur, move || ui.pick(n.clone())));
        }
    }

    fn pick(self: &Rc<Self>, name: String) {
        let ui = self.clone();
        let n = name.clone();
        bg(
            move || {
                run(&["pactl", "set-default-sink", &n]);
                for line in run(&["pactl", "list", "short", "sink-inputs"]).lines() {
                    if let Some(id) = line.split_whitespace().next() {
                        fire(&["pactl", "move-sink-input", id, &n]);
                    }
                }
                (n, sinks())
            },
            move |(cur, devs)| ui.build_devices(cur, devs),
        );
        self.out.refresh();
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts::default());
    let root = &p.root;
    root.append(&label("OUTPUT", Some("sec"), 0.0, false));
    let out = Row::new(OUT, "󰕾", "󰝟");
    root.append(&out.root);
    let devs = GBox::new(Orientation::Vertical, 2);
    root.append(&devs);
    root.append(&Separator::new(Orientation::Horizontal));
    root.append(&label("INPUT", Some("sec"), 0.0, false));
    let mic = Row::new(INP, "󰍬", "󰍭");
    root.append(&mic.root);
    if !run(&["which", "pavucontrol"]).trim().is_empty() {
        root.append(&Separator::new(Orientation::Horizontal));
        let q = p.clone();
        root.append(&footer_button("󰒓  Open mixer", move || {
            fire(&["pavucontrol"]);
            q.hide();
        }));
    }

    let ui = Rc::new(Ui { out, mic, devs });
    p.set_on_show(move || {
        ui.out.refresh();
        ui.mic.refresh();
        let ui = ui.clone();
        bg(
            || (run(&["pactl", "get-default-sink"]).trim().to_string(), sinks()),
            move |(cur, devs)| ui.build_devices(cur, devs),
        );
    });
    p
}
