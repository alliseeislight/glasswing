//! Shared widget helpers (ports of label/item/footer_button/... from glass.py).
use gtk4::prelude::*;
use gtk4::{gio, glib, pango, Box as GBox, Button, Label, Orientation, PolicyType, ScrolledWindow, Switch, Widget};

pub fn label(text: &str, css: Option<&str>, xalign: f32, hexpand: bool) -> Label {
    let l = Label::new(Some(text));
    l.set_xalign(xalign);
    if let Some(c) = css {
        l.add_css_class(c);
    }
    l.set_hexpand(hexpand);
    l
}

pub fn title_row(text: &str) -> GBox {
    let b = GBox::new(Orientation::Horizontal, 10);
    b.append(&label(text, Some("title"), 0.0, true));
    b
}

pub fn title_row_with(text: &str, sw: &Switch) -> GBox {
    let b = title_row(text);
    b.append(sw);
    b
}

pub fn scrolled(child: &impl IsA<Widget>, max_height: i32) -> ScrolledWindow {
    let sw = ScrolledWindow::new();
    sw.set_policy(PolicyType::Never, PolicyType::Automatic);
    sw.set_propagate_natural_height(true);
    sw.set_max_content_height(max_height);
    sw.set_child(Some(child));
    sw
}

pub fn item(icon: &str, text: &str, trailing: &str, current: bool, on_click: impl Fn() + 'static) -> Button {
    let btn = Button::new();
    btn.add_css_class("dev");
    if current {
        btn.add_css_class("current");
    }
    let row = GBox::new(Orientation::Horizontal, 10);
    let ic = label(icon, Some("plain"), 0.0, false);
    ic.set_size_request(24, -1);
    row.append(&ic);
    let name = label(text, Some("plain"), 0.0, true);
    name.set_ellipsize(pango::EllipsizeMode::End);
    row.append(&name);
    if !trailing.is_empty() {
        row.append(&label(trailing, Some("plain"), 0.0, false));
    }
    btn.set_child(Some(&row));
    btn.connect_clicked(move |_| on_click());
    btn
}

pub fn footer_button(text: &str, on_click: impl Fn() + 'static) -> Button {
    let btn = Button::new();
    btn.add_css_class("foot");
    btn.set_child(Some(&label(text, Some("plain"), 0.0, false)));
    btn.connect_clicked(move |_| on_click());
    btn
}

pub fn clear(b: &GBox) {
    while let Some(c) = b.first_child() {
        b.remove(&c);
    }
}

/// Run `work` on a thread, then `done` on the UI thread.
pub fn bg<T: Send + 'static>(work: impl FnOnce() -> T + Send + 'static, done: impl FnOnce(T) + 'static) {
    glib::spawn_future_local(async move {
        if let Ok(v) = gio::spawn_blocking(work).await {
            done(v);
        }
    });
}
