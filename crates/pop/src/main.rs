//! glasswing-pop: Rust popouts (volume, battery, OSD, wifi, bluetooth, clipboard, calendar). Runs beside the Python glassd.
mod battery;
mod bluetooth;
mod calendar;
mod clipboard;
mod launcher;
mod layer;
mod notes;
mod notes_logic;
mod osd;
mod popup;
mod settings;
mod settings_logic;
mod ui;
mod uninstall;
mod volume;
mod wifi;

use glasswing_core::{accent, GLASS_CSS};
use gtk4::prelude::*;
use gtk4::{gdk, gio, glib, Application, CssProvider};
use std::{cell::{Cell, RefCell}, collections::HashMap, rc::Rc, time::Duration};

const SETTINGS_CSS: &str = include_str!("settings.css");
const LAUNCHER_CSS: &str = include_str!("launcher.css");
const NOTES_CSS: &str = include_str!("notes.css");

fn load_css(provider: &CssProvider) {
    let rgb = accent::compute(&accent::kitty_path());
    #[allow(deprecated)]
    provider.load_from_data(&(accent::defines(rgb) + GLASS_CSS + SETTINGS_CSS + LAUNCHER_CSS + NOTES_CSS));
}

struct State {
    pops: HashMap<&'static str, Rc<popup::Popup>>,
    osd: Rc<osd::Osd>,
}

fn main() -> glib::ExitCode {
    let app = Application::builder().application_id("local.glass.pop").build();
    // keep the daemon alive with no windows showing
    std::mem::forget(app.hold());
    let state: Rc<RefCell<Option<Rc<State>>>> = Rc::default();
    let monitor: Rc<RefCell<Option<gio::FileMonitor>>> = Rc::default();

    app.connect_activate(move |app| {
        if state.borrow().is_some() {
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
            m.connect_changed(move |_, _, _, _| {
                if let Some(id) = pending.take() {
                    id.remove();
                }
                let (prov, pend) = (provider.clone(), pending.clone());
                pending.set(Some(glib::timeout_add_local_once(Duration::from_millis(600), move || {
                    pend.set(None);
                    load_css(&prov);
                })));
            });
            *monitor.borrow_mut() = Some(m);
        }

        let osd = osd::build(app);
        let mut pops = HashMap::new();
        pops.insert("volume", volume::build(app));
        pops.insert("battery", battery::build(app));
        pops.insert("wifi", wifi::build(app));
        pops.insert("bluetooth", bluetooth::build(app));
        pops.insert("clipboard", clipboard::build(app));
        pops.insert("calendar", calendar::build(app));
        pops.insert("notes", notes::build(app));
        pops.insert("settings", settings::build(app));
        pops.insert("launcher", launcher::build(app));
        let st = Rc::new(State { pops, osd });

        let toggle = gio::SimpleAction::new("toggle", Some(glib::VariantTy::STRING));
        let s = st.clone();
        toggle.connect_activate(move |_, param| {
            let Some(arg) = param.and_then(|p| p.get::<String>()) else { return };
            let mut it = arg.split_whitespace();
            let (Some(name), Some(x)) = (it.next(), it.next().and_then(|x| x.parse::<i32>().ok())) else { return };
            let Some(pop) = s.pops.get(name) else { return };
            for (n, other) in &s.pops {
                if *n != name && other.visible() && !other.always_on() {
                    other.hide();
                }
            }
            pop.toggle(x);
        });
        app.add_action(&toggle);

        let osd_act = gio::SimpleAction::new("osd", Some(glib::VariantTy::STRING));
        let s = st.clone();
        osd_act.connect_activate(move |_, param| {
            let Some(arg) = param.and_then(|p| p.get::<String>()) else { return };
            let mut it = arg.split_whitespace();
            if let (Some(kind), Some(what)) = (it.next(), it.next()) {
                s.osd.trigger(kind, what);
            }
        });
        app.add_action(&osd_act);

        // popup.sh calls this on the other daemon so only one popout is open at a time
        let hideall = gio::SimpleAction::new("hideall", None);
        let s = st.clone();
        hideall.connect_activate(move |_, _| {
            for p in s.pops.values() {
                if p.visible() && !p.always_on() {
                    p.hide();
                }
            }
        });
        app.add_action(&hideall);

        *state.borrow_mut() = Some(st);
    });
    app.run()
}
