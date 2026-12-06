//! Settings > Glass: switch the Liquid Glass style (dark / light / clear).
use super::*;
use gtk4::CssProvider;

thread_local! {
    static PROV: RefCell<Option<CssProvider>> = RefCell::new(None);
}

fn home() -> String {
    std::env::var("HOME").unwrap_or_default()
}

fn apply(key: &str) {
    // copies the theme, restarts dock + widgets
    let _ = std::process::Command::new("bash")
        .arg("-c")
        .arg(format!("setsid -f {}/.local/bin/glass-theme {} >/dev/null 2>&1", home(), key))
        .spawn();
    // restyle this window live
    let path = format!("{}/.config/glass/themes/{}.css", home(), key);
    PROV.with(|p| {
        let mut p = p.borrow_mut();
        if p.is_none() {
            let prov = CssProvider::new();
            if let Some(d) = gtk4::gdk::Display::default() {
                gtk4::style_context_add_provider_for_display(&d, &prov, gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION + 60);
            }
            *p = Some(prov);
        }
        if let Some(prov) = p.as_ref() {
            prov.load_from_path(&path);
        }
    });
}

pub struct GlassPage {
    root: GBox,
}

impl GlassPage {
    pub fn new() -> Rc<GlassPage> {
        let (root, _status) = new_page();
        root.append(&sec("Liquid glass"));
        let grp = group();
        let row = GBox::new(Orientation::Horizontal, 8);
        row.add_css_class("srow");
        row.append(&label("Style", Some("plain"), 0.0, true));
        for (key, name) in [("dark", "Dark"), ("light", "Light"), ("clear", "Clear")] {
            row.append(&chip(name, move || apply(key)));
        }
        add_row(&grp, &row);
        root.append(&grp);
        root.append(&dim("Dock and widgets restart when you switch."));
        Rc::new(GlassPage { root })
    }
}

impl Page for GlassPage {
    fn root(&self) -> &GBox {
        &self.root
    }
}
