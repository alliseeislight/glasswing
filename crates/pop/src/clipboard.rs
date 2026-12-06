use crate::popup::{Opts, Popup};
use crate::ui::*;
use glasswing_core::proc::{feed, run, run_input};
use gtk4::prelude::*;
use gtk4::{Box as GBox, Button, Entry, Orientation};
use std::{cell::RefCell, rc::Rc};

const LIMIT: usize = 40;

fn describe(line: &str) -> (&'static str, String) {
    let prev = line.split_once('\t').map_or("", |(_, p)| p).trim();
    if let Some(inner) = prev.strip_prefix("[[ binary data ").and_then(|r| r.strip_suffix(" ]]")) {
        return ("󰋩", match dims(inner) {
            Some(d) => format!("Image · {d}"),
            None => "Image".into(),
        });
    }
    let one = prev.split_whitespace().collect::<Vec<_>>().join(" ");
    let one = if one.chars().count() > 90 { one.chars().take(89).collect::<String>() + "…" } else { one };
    ("󰆏", if one.is_empty() { "(empty)".into() } else { one })
}

/// First "<digits>x<digits>" in the text.
fn dims(s: &str) -> Option<String> {
    let b = s.as_bytes();
    for (i, c) in b.iter().enumerate() {
        if *c != b'x' || i == 0 || !b[i - 1].is_ascii_digit() {
            continue;
        }
        let start = (0..i).rev().take_while(|&j| b[j].is_ascii_digit()).last().unwrap_or(i);
        let end = (i + 1..b.len()).take_while(|&j| b[j].is_ascii_digit()).last();
        if let Some(end) = end {
            return Some(s[start..=end].to_string());
        }
    }
    None
}

fn copy_entry(line: &str) {
    let data = run_input(&["cliphist", "decode"], format!("{line}\n").as_bytes());
    if data.starts_with(b"\x89PNG") {
        feed(&["wl-copy", "--type", "image/png"], &data);
    } else if data.starts_with(b"\xff\xd8") {
        feed(&["wl-copy", "--type", "image/jpeg"], &data);
    } else {
        feed(&["wl-copy"], &data);
    }
}

struct Ui {
    popup: Rc<Popup>,
    lines: RefCell<Vec<String>>,
    entry: Entry,
    list: GBox,
}

impl Ui {
    fn refresh(self: &Rc<Self>) {
        let ui = self.clone();
        bg(
            || run(&["cliphist", "list"]).lines().filter(|l| !l.trim().is_empty()).map(String::from).collect::<Vec<_>>(),
            move |lines| {
                *ui.lines.borrow_mut() = lines;
                ui.render();
            },
        );
    }

    fn filtered(&self) -> Vec<String> {
        let q = self.entry.text().trim().to_lowercase();
        self.lines.borrow().iter().filter(|l| l.to_lowercase().contains(&q)).take(LIMIT).cloned().collect()
    }

    fn render(self: &Rc<Self>) {
        clear(&self.list);
        let rows = self.filtered();
        if rows.is_empty() {
            let msg = if self.lines.borrow().is_empty() { "Nothing copied yet" } else { "No matches" };
            self.list.append(&label(msg, Some("dimtext"), 0.0, false));
            return;
        }
        for line in rows {
            let (icon, text) = describe(&line);
            let ui = self.clone();
            self.list.append(&item(icon, &text, "", false, move || ui.pick(line.clone())));
        }
    }

    fn pick(&self, line: String) {
        self.popup.hide();
        bg(move || copy_entry(&line), |_| {});
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts { width: 440, centered: true, autohide: true, top: 110 });
    let head = GBox::new(Orientation::Horizontal, 10);
    head.append(&label("Clipboard", Some("title"), 0.0, true));
    let clr = Button::with_label("Clear");
    clr.add_css_class("chip");
    head.append(&clr);
    p.root.append(&head);

    let entry = Entry::new();
    entry.set_placeholder_text(Some("Search"));
    p.root.append(&entry);
    let list = GBox::new(Orientation::Vertical, 2);
    list.append(&label("Loading…", Some("dimtext"), 0.0, false));
    p.root.append(&scrolled(&list, 420));

    let ui = Rc::new(Ui { popup: p.clone(), lines: RefCell::default(), entry, list });
    let u = ui.clone();
    ui.entry.connect_changed(move |_| u.render());
    let u = ui.clone();
    ui.entry.connect_activate(move |_| {
        if let Some(first) = u.filtered().into_iter().next() {
            u.pick(first);
        }
    });
    let u = ui.clone();
    clr.connect_clicked(move |_| {
        let u = u.clone();
        bg(|| run(&["cliphist", "wipe"]), move |_| u.refresh());
    });
    p.set_on_show(move || {
        ui.entry.set_text("");
        ui.entry.grab_focus();
        ui.refresh();
    });
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn image_and_text_previews() {
        assert_eq!(describe("12\t[[ binary data 52 KiB png 1920x1080 ]]"), ("󰋩", "Image · 1920x1080".to_string()));
        assert_eq!(describe("12\t[[ binary data 3 KiB png ]]").1, "Image");
        assert_eq!(describe("7\t  hello   world \n").1, "hello world");
        assert_eq!(describe("7\t").1, "(empty)");
        assert_eq!(describe(&format!("1\t{}", "a".repeat(120))).1.chars().count(), 90);
    }
}
