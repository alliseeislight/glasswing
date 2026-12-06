//! glass-widgets: desktop analog clock / weather / photo cards on the wallpaper layer.
mod weather;
mod extra;

use glasswing_core::{accent, home, GLASS_CSS};
use gtk4::cairo::{Context, FontSlant, FontWeight, LineCap};
use gtk4::prelude::*;
use gtk4::{gdk, gdk_pixbuf, gio, glib, pango, Align, Application, ApplicationWindow, Box as GBox, CssProvider,
           DrawingArea, Grid, Label, Orientation, Overflow, Picture};
use std::{cell::{Cell, RefCell}, fs, rc::Rc, time::{Duration, SystemTime, UNIX_EPOCH}};

const CARD_W: i32 = 188;
const GRID_W: i32 = CARD_W * 2 + 12;
const PHOTO_H: i32 = 150;

fn label(text: &str, css: &str, xalign: f32) -> Label {
    let l = Label::new(Some(text));
    l.add_css_class(css);
    l.set_xalign(xalign);
    l
}

fn card(css: &str) -> GBox {
    let b = GBox::new(Orientation::Vertical, 4);
    b.add_css_class(css);
    b
}

fn bg<T: Send + 'static>(work: impl FnOnce() -> T + Send + 'static, done: impl FnOnce(T) + 'static) {
    glib::spawn_future_local(async move {
        if let Ok(v) = gio::spawn_blocking(work).await {
            done(v);
        }
    });
}

fn load_css(provider: &CssProvider) {
    let rgb = accent::compute(&accent::kitty_path());
    #[allow(deprecated)]
    provider.load_from_data(&(accent::defines(rgb) + GLASS_CSS));
}

// ---------------------------------------------------------------- analog clock card
/// Fraction of the current second, so the sweep hand moves smoothly between ticks.
fn second_fraction() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_micros() as f64 / 1_000_000.0).unwrap_or(0.0)
}

fn hand(cr: &Context, cx: f64, cy: f64, value: f64, maximum: f64, length: f64, width: f64, colour: (f64, f64, f64), alpha: f64) {
    let a = value / maximum * std::f64::consts::TAU - std::f64::consts::FRAC_PI_2;
    let (dx, dy) = (a.cos(), a.sin());
    cr.set_source_rgba(colour.0, colour.1, colour.2, alpha);
    cr.set_line_width(width);
    cr.set_line_cap(LineCap::Round);
    cr.move_to(cx - dx * 3.5, cy - dy * 3.5);
    cr.line_to(cx + dx * length, cy + dy * length);
    let _ = cr.stroke();
}

/// Port of the original AnalogClockCard: a glass-housed analog clock drawn with
/// the live wallpaper accent, replacing the desktop calendar card.
fn clock_card() -> GBox {
    let boxw = card("wclock");
    boxw.set_size_request(CARD_W, CARD_W);
    let area = DrawingArea::new();
    area.add_css_class("wclock-face");
    area.set_halign(Align::Center);
    area.set_valign(Align::Center);
    area.set_size_request(CARD_W - 16, CARD_W - 16);
    area.set_draw_func(move |_, cr, w, h| {
        let (r, g, b) = accent::compute(&accent::kitty_path());
        let accent = (r as f64 / 255.0, g as f64 / 255.0, b as f64 / 255.0);
        let now = glib::DateTime::now_local().unwrap_or_else(|_| glib::DateTime::from_local(1970, 1, 1, 0, 0, 0.0).unwrap());
        let sec = now.second() as f64 + second_fraction();
        let minute = now.minute() as f64 + sec / 60.0;
        let hour = (now.hour() % 12) as f64 + minute / 60.0;
        let (cx, cy) = (w as f64 / 2.0, h as f64 / 2.0);
        let radius = w.min(h) as f64 / 2.0 - 3.0;
        let tau = std::f64::consts::TAU;

        // Soft face inside the glass housing, with a fine rim and edge highlight.
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.055);
        let _ = cr.arc(cx, cy, radius, 0.0, tau);
        let _ = cr.fill();
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.20);
        cr.set_line_width(1.0);
        let _ = cr.arc(cx, cy, radius - 0.5, 0.0, tau);
        let _ = cr.stroke();
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.10);
        let _ = cr.arc(cx, cy, radius - 4.0, std::f64::consts::PI * 1.08, std::f64::consts::PI * 1.72);
        let _ = cr.stroke();

        // Minute ticks; every fifth mark is longer and brighter.
        for i in 0..60 {
            let a = i as f64 * tau / 60.0 - std::f64::consts::FRAC_PI_2;
            let major = i % 5 == 0;
            let r1 = radius - if major { 13.0 } else { 6.0 };
            let r2 = radius - 3.0;
            let alpha = if major { 0.78 } else { 0.38 };
            cr.set_source_rgba(1.0, 1.0, 1.0, alpha);
            cr.set_line_width(if major { 1.6 } else { 0.8 });
            cr.move_to(cx + a.cos() * r1, cy + a.sin() * r1);
            cr.line_to(cx + a.cos() * r2, cy + a.sin() * r2);
            let _ = cr.stroke();
        }

        // Numerals 1-12, centered on each hour position.
        cr.select_font_face("Sans", FontSlant::Normal, FontWeight::Normal);
        cr.set_font_size(13.0);
        for n in 1..=12 {
            let a = n as f64 * tau / 12.0 - std::f64::consts::FRAC_PI_2;
            let r = radius - 29.0;
            let x = cx + a.cos() * r;
            let y = cy + a.sin() * r;
            let s = n.to_string();
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.92);
            if let Ok(ext) = cr.text_extents(&s) {
                cr.move_to(x - ext.width() / 2.0 - ext.x_bearing(), y - ext.height() / 2.0 - ext.y_bearing());
                let _ = cr.show_text(&s);
            }
        }

        let white = (1.0, 1.0, 1.0);
        hand(&cr, cx, cy, hour, 12.0, radius * 0.46, 3.2, white, 0.96);
        hand(&cr, cx, cy, minute, 60.0, radius * 0.66, 2.2, white, 0.90);
        hand(&cr, cx, cy, sec, 60.0, radius * 0.78, 1.2, accent, 0.95);

        cr.set_source_rgba(accent.0, accent.1, accent.2, 1.0);
        let _ = cr.arc(cx, cy, 3.0, 0.0, tau);
        let _ = cr.fill();
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.55);
        let _ = cr.arc(cx, cy, 1.4, 0.0, tau);
        let _ = cr.fill();
    });
    boxw.append(&area);

    let tick_area = area.clone();
    glib::timeout_add_seconds_local(1, move || {
        tick_area.queue_draw();
        glib::ControlFlow::Continue
    });
    boxw
}

// ---------------------------------------------------------------- weather card
fn weather_card(units: String) -> GBox {
    let boxw = card("wcard");
    boxw.set_size_request(CARD_W, CARD_W);
    let city = label("Weather", "wcity", 0.0);
    city.set_ellipsize(pango::EllipsizeMode::End);
    let temp = label("--°", "wtemp", 0.0);
    let icon = label("󰖐", "wicon", 0.0);
    let desc = label("", "wcond", 0.0);
    desc.set_ellipsize(pango::EllipsizeMode::End);
    let hl = label("", "wcond", 0.0);
    boxw.append(&city);
    boxw.append(&temp);
    let spacer = GBox::new(Orientation::Vertical, 0);
    spacer.set_vexpand(true);
    boxw.append(&spacer);
    boxw.append(&icon);
    boxw.append(&desc);
    boxw.append(&hl);

    let refresh = move || {
        let u = units.clone();
        let (city, temp, icon, desc, hl) = (city.clone(), temp.clone(), icon.clone(), desc.clone(), hl.clone());
        bg(move || weather::fetch(&u), move |w| match w {
            None => desc.set_text("No weather data"),
            Some(w) => {
                city.set_text(if w.city.is_empty() { "Weather" } else { &w.city });
                temp.set_text(&format!("{}°", w.temp));
                icon.set_text(w.icon);
                desc.set_text(&w.desc);
                hl.set_text(&format!("H:{}°  L:{}°", w.hi, w.lo));
            }
        });
    };
    refresh();
    glib::timeout_add_seconds_local(1200, move || {
        refresh();
        glib::ControlFlow::Continue
    });
    boxw
}

// ---------------------------------------------------------------- photo card
struct Raw {
    bytes: glib::Bytes,
    w: i32,
    h: i32,
    stride: usize,
    alpha: bool,
}

/// Scale to fill w x h, then crop the middle (CSS "cover").
fn cover(path: &str, w: i32, h: i32) -> Option<Raw> {
    let (_, iw, ih) = gdk_pixbuf::Pixbuf::file_info(path)?;
    let k = (w as f64 / iw as f64).max(h as f64 / ih as f64);
    let sw = w.max((iw as f64 * k + 0.5) as i32);
    let sh = h.max((ih as f64 * k + 0.5) as i32);
    let pix = gdk_pixbuf::Pixbuf::from_file_at_scale(path, sw, sh, false).ok()?;
    let sub = pix.new_subpixbuf((sw - w) / 2, (sh - h) / 2, w, h);
    Some(Raw { bytes: sub.read_pixel_bytes(), w, h, stride: sub.rowstride() as usize, alpha: sub.has_alpha() })
}

fn photo_card(folder: std::path::PathBuf) -> Option<GBox> {
    let files: Vec<String> = fs::read_dir(folder)
        .ok()?
        .filter_map(|e| e.ok())
        .map(|e| e.path())
        .filter(|p| {
            p.extension()
                .and_then(|x| x.to_str())
                .map_or(false, |x| matches!(x.to_lowercase().as_str(), "jpg" | "jpeg" | "png" | "webp"))
        })
        .map(|p| p.to_string_lossy().into_owned())
        .collect();
    if files.is_empty() {
        return None;
    }
    let boxw = card("wphoto");
    let pic = Picture::new();
    pic.set_size_request(GRID_W, PHOTO_H);
    pic.set_can_shrink(false);
    pic.set_content_fit(gtk4::ContentFit::Cover);
    pic.set_overflow(Overflow::Hidden);
    pic.add_css_class("wphotoimg");
    boxw.append(&pic);
    boxw.set_overflow(Overflow::Hidden);

    let files = Rc::new(files);
    let next = {
        let (pic, files) = (pic.clone(), files.clone());
        move || {
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.subsec_nanos() as usize)
                .unwrap_or(0);
            let path = files[nanos % files.len()].clone();
            let pic = pic.clone();
            // the decoded pixels cross threads as plain bytes; the texture is built on the UI thread
            bg(move || cover(&path, GRID_W, PHOTO_H).map(|r| (r.bytes, r.w, r.h, r.stride, r.alpha)), move |raw| {
                if let Some((bytes, w, h, stride, alpha)) = raw {
                    let fmt = if alpha { gdk::MemoryFormat::R8g8b8a8 } else { gdk::MemoryFormat::R8g8b8 };
                    pic.set_paintable(Some(&gdk::MemoryTexture::new(w, h, fmt, &bytes, stride)));
                }
            });
        }
    };
    next();
    glib::timeout_add_seconds_local(900, move || {
        next();
        glib::ControlFlow::Continue
    });
    Some(boxw)
}

// ---------------------------------------------------------------- window
#[cfg(feature = "layer-shell")]
fn layer_init(win: &ApplicationWindow, top: i32, left: i32) {
    use gtk4_layer_shell::{Edge, KeyboardMode, Layer, LayerShell};
    win.init_layer_shell();
    win.set_namespace("glass-widget");
    win.set_layer(Layer::Bottom);
    win.set_anchor(Edge::Top, true);
    win.set_anchor(Edge::Left, true);
    win.set_margin(Edge::Top, top);
    win.set_margin(Edge::Left, left);
    win.set_keyboard_mode(KeyboardMode::None);
}
#[cfg(not(feature = "layer-shell"))]
fn layer_init(_: &ApplicationWindow, _: i32, _: i32) {}

fn build(app: &Application) {
    let cfg = glasswing_core::config::load();
    let w = &cfg["widgets"];
    let int = |k: &str, d: i64| w.get(k).and_then(|v| v.as_i64()).unwrap_or(d) as i32;
    let units = w.get("units").and_then(|v| v.as_str()).unwrap_or("metric").to_string();
    let photo_dir = w.get("photo_dir").and_then(|v| v.as_str()).unwrap_or("~/Pictures/widgets").to_string();
    let photo_dir = match photo_dir.strip_prefix("~/") {
        Some(rest) => home().join(rest),
        None => photo_dir.into(),
    };

    let win = ApplicationWindow::builder().application(app).build();
    win.add_css_class("widgets");
    layer_init(&win, int("margin_top", 56), int("margin_left", 20));

    let grid = Grid::new();
    grid.set_row_spacing(12);
    grid.set_column_spacing(12);
    grid.attach(&clock_card(), 0, 0, 1, 1);
    grid.attach(&weather_card(units), 1, 0, 1, 1);
    if let Some(photo) = photo_card(photo_dir) {
        grid.attach(&photo, 0, 1, 2, 1);
    }
    win.set_child(Some(&grid));
    win.present();
}

fn main() -> glib::ExitCode {
    let app = Application::builder().application_id("local.glass.widgets").build();
    let started = Rc::new(Cell::new(false));
    let monitor: Rc<RefCell<Option<gio::FileMonitor>>> = Rc::default();

    app.connect_activate(move |app| {
        if started.replace(true) {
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
        extra::build(app);
    });
    app.run()
}
