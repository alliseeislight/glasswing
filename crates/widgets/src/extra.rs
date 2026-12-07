//! Desktop widgets on one fullscreen layer surface: smooth in-process dragging, snap-to-grid with gaps,
//! every card toggled from shell.json (widgets.items.<id>.enabled, position in .col/.row).
use crate::{bg, card, clock_card, cover, label};
use glasswing_core::{accent, config, home};
use gtk4::cairo::{Context, RectangleInt, Region};
use gtk4::prelude::*;
use gtk4::{gdk, gio, glib, pango, Application, ApplicationWindow, Box as GBox, CssProvider, DrawingArea,
           Fixed, GestureDrag, Grid, Orientation, Picture, ProgressBar};
use gtk4_layer_shell::{Edge, KeyboardMode, Layer, LayerShell};
use serde_json::{json, Value};
use std::{cell::{Cell, RefCell}, fs, process::Command, rc::Rc, time::Duration};

const U: i32 = 88; // one grid cell
const G: i32 = 12; // gap between cells
const P: i32 = U + G; // grid pitch (2x2 cell = 188px, same as the old cards)

const EXTRA_CSS: &str = "
.wtile.drag { background-color: rgba(20,22,32,0.62); }
.wsmallcard { padding: 8px 12px; border-radius: 24px; }
.wghost { border: 2px dashed alpha(@glass_accent, 0.75); background-color: alpha(@glass_accent, 0.12); border-radius: 28px; }
label.wquote { font-size: 20px; font-weight: 800; color: white; }
label.wsmall { font-size: 11px; color: rgba(255,255,255,0.72); }
label.wtitle { font-size: 13px; font-weight: bold; color: white; }
label.wtime { font-size: 22px; font-weight: bold; color: white; }
label.wbig { font-size: 40px; font-weight: 300; color: white; }
label.wcount { font-size: 34px; font-weight: bold; color: white; }
label.whead { font-size: 13px; font-weight: bold; color: @glass_accent; }
label.whour { font-size: 10px; color: rgba(255,255,255,0.65); }
label.whtemp { font-size: 13px; font-weight: bold; color: white; }
label.whicon { font-size: 18px; color: white; }
label.wwxicon { font-size: 26px; color: white; }
.wmusicart { border-radius: 14px; background-color: rgba(255,255,255,0.10); }
progressbar trough { background-color: rgba(255,255,255,0.14); border-radius: 8px; min-height: 8px; }
progressbar progress { background-color: @glass_accent; border-radius: 8px; min-height: 8px; }
";

fn every(secs: u32, f: impl Fn() + 'static) {
    f();
    glib::timeout_add_seconds_local(secs, move || {
        f();
        glib::ControlFlow::Continue
    });
}

fn accent_rgb() -> (f64, f64, f64) {
    let (r, g, b) = accent::compute(&accent::kitty_path());
    (r as f64 / 255.0, g as f64 / 255.0, b as f64 / 255.0)
}

fn text(l: &str, css: &str) -> gtk4::Label {
    label(l, css, 0.0)
}

// ---------------------------------------------------------------- cards
fn digital_card(city: String) -> GBox {
    let b = card("wcard");
    b.add_css_class("wsmallcard");
    b.set_valign(gtk4::Align::Center);
    let t = text("--:--", "wtime");
    b.append(&text(&city, "wsmall"));
    b.append(&t);
    every(1, move || {
        if let Ok(n) = glib::DateTime::now_local() {
            t.set_text(&n.format("%H:%M").map(|s| s.to_string()).unwrap_or_default());
        }
    });
    b
}

fn battery_percent() -> Option<(i32, bool)> {
    for e in fs::read_dir("/sys/class/power_supply").ok()?.flatten() {
        if e.file_name().to_string_lossy().starts_with("BAT") {
            let cap = fs::read_to_string(e.path().join("capacity")).ok()?.trim().parse().ok()?;
            let chg = fs::read_to_string(e.path().join("status")).map_or(false, |s| s.trim() == "Charging");
            return Some((cap, chg));
        }
    }
    None
}

fn battery_card() -> GBox {
    let b = card("wcard");
    b.add_css_class("wsmallcard");
    let state = Rc::new(Cell::new((0i32, false)));
    let area = DrawingArea::new();
    area.set_content_width(64);
    area.set_content_height(64);
    area.set_halign(gtk4::Align::Center);
    area.set_valign(gtk4::Align::Center);
    let s = state.clone();
    area.set_draw_func(move |_, cr: &Context, w, h| {
        let (pct, chg) = s.get();
        let (cx, cy, r) = (w as f64 / 2.0, h as f64 / 2.0, w.min(h) as f64 / 2.0 - 5.0);
        let tau = std::f64::consts::TAU;
        let top = -std::f64::consts::FRAC_PI_2;
        cr.set_line_width(7.0);
        cr.set_line_cap(gtk4::cairo::LineCap::Round);
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.18);
        let _ = cr.arc(cx, cy, r, 0.0, tau);
        let _ = cr.stroke();
        let (ar, ag, ab) = if chg { (0.20, 0.78, 0.35) } else if pct <= 20 { (1.0, 0.37, 0.34) } else { accent_rgb() };
        cr.set_source_rgba(ar, ag, ab, 1.0);
        let _ = cr.arc(cx, cy, r, top, top + tau * (pct.clamp(1, 100) as f64 / 100.0));
        let _ = cr.stroke();
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.95);
        cr.select_font_face("Sans", gtk4::cairo::FontSlant::Normal, gtk4::cairo::FontWeight::Bold);
        cr.set_font_size(15.0);
        let s = format!("{pct}%");
        if let Ok(e) = cr.text_extents(&s) {
            cr.move_to(cx - e.width() / 2.0 - e.x_bearing(), cy - e.height() / 2.0 - e.y_bearing());
            let _ = cr.show_text(&s);
        }
    });
    b.append(&area);
    every(30, move || {
        if let Some(v) = battery_percent() {
            state.set(v);
            area.queue_draw();
        }
    });
    b
}

fn days_in(y: i32, m: i32) -> i32 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        _ => if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 { 29 } else { 28 },
    }
}

fn calendar_card() -> GBox {
    let b = card("wcard");
    let month = text("", "whead");
    let grid = Grid::new();
    grid.set_column_homogeneous(true);
    grid.set_row_spacing(1);
    b.append(&month);
    b.append(&grid);
    every(60, move || {
        let Ok(now) = glib::DateTime::now_local() else { return };
        month.set_text(&now.format("%B").map(|s| s.to_uppercase()).unwrap_or_default());
        while let Some(c) = grid.first_child() {
            grid.remove(&c);
        }
        for (i, d) in "SMTWTFS".chars().enumerate() {
            grid.attach(&label(&d.to_string(), "wk2", 0.5), i as i32, 0, 1, 1);
        }
        let (y, m, today) = (now.year(), now.month(), now.day_of_month());
        let lead = glib::DateTime::from_local(y, m, 1, 0, 0, 0.0).map(|d| d.day_of_week() % 7).unwrap_or(0);
        for day in 1..=days_in(y, m) {
            let idx = lead + day - 1;
            let l = label(&day.to_string(), "wday", 0.5);
            l.set_halign(gtk4::Align::Center);
            if day == today {
                l.add_css_class("today");
            }
            grid.attach(&l, idx % 7, 1 + idx / 7, 1, 1);
        }
    });
    b
}

/// to-do list in ~/.config/glass/reminders.txt, one per line: "[ ] text" or "[x] text"
fn rem_path() -> std::path::PathBuf {
    home().join(".config/glass/reminders.txt")
}

fn rem_load() -> Vec<(bool, String)> {
    fs::read_to_string(rem_path())
        .unwrap_or_default()
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .map(|l| {
            if let Some(t) = l.strip_prefix("[x] ") {
                (true, t.to_string())
            } else if let Some(t) = l.strip_prefix("[ ] ") {
                (false, t.to_string())
            } else {
                (false, l.to_string())
            }
        })
        .collect()
}

fn rem_save(items: &[(bool, String)]) {
    let s: String = items
        .iter()
        .map(|(d, t)| format!("{} {}\n", if *d { "[x]" } else { "[ ]" }, t))
        .collect();
    let _ = fs::write(rem_path(), s);
}

fn reminders_card() -> GBox {
    let b = card("wcard");
    let top = GBox::new(Orientation::Horizontal, 4);
    let count = text("0", "wcount");
    let sp = GBox::new(Orientation::Horizontal, 0);
    sp.set_hexpand(true);
    top.append(&text("Today", "whead"));
    top.append(&sp);
    let clear_btn = gtk4::Button::with_label("Clear");
    clear_btn.add_css_class("wtodo-btn");
    let add_btn = gtk4::Button::with_label("+");
    add_btn.add_css_class("wtodo-btn");
    top.append(&clear_btn);
    top.append(&add_btn);
    top.append(&count);

    let entry = gtk4::Entry::new();
    entry.set_placeholder_text(Some("New task, then Enter"));
    entry.add_css_class("wtodo-entry");
    entry.set_visible(false);

    let list = GBox::new(Orientation::Vertical, 2);
    let sc = gtk4::ScrolledWindow::new();
    sc.set_policy(gtk4::PolicyType::Never, gtk4::PolicyType::Automatic);
    sc.set_vexpand(true);
    sc.set_child(Some(&list));

    b.append(&top);
    b.append(&entry);
    b.append(&sc);

    // re-render through an idle callback so a click handler never rebuilds its own button
    let render: Rc<RefCell<Option<Rc<dyn Fn()>>>> = Rc::new(RefCell::new(None));
    let rr = render.clone();
    let again = move || {
        let r = rr.clone();
        glib::idle_add_local_once(move || {
            let f = r.borrow().clone();
            if let Some(f) = f {
                f();
            }
        });
    };

    let (list2, count2, again2) = (list.clone(), count.clone(), again.clone());
    let f: Rc<dyn Fn()> = Rc::new(move || {
        while let Some(c) = list2.first_child() {
            list2.remove(&c);
        }
        let items = rem_load();
        count2.set_text(&items.iter().filter(|(d, _)| !*d).count().to_string());
        if items.is_empty() {
            list2.append(&text("Nothing to do", "wsmall"));
        }
        for (i, (done, label_text)) in items.iter().enumerate() {
            let row = GBox::new(Orientation::Horizontal, 6);
            let chk = gtk4::CheckButton::new();
            chk.add_css_class("wtodo-check");
            chk.set_active(*done);
            let l = text(label_text, "wsmall");
            l.set_hexpand(true);
            l.set_xalign(0.0);
            l.set_ellipsize(pango::EllipsizeMode::End);
            if *done {
                l.add_css_class("wtodo-done");
            }
            let del = gtk4::Button::with_label("×");
            del.add_css_class("wtodo-del");
            {
                let again = again2.clone();
                chk.connect_toggled(move |c| {
                    let mut it = rem_load();
                    if let Some(e) = it.get_mut(i) {
                        e.0 = c.is_active();
                    }
                    rem_save(&it);
                    again();
                });
            }
            {
                let again = again2.clone();
                del.connect_clicked(move |_| {
                    let mut it = rem_load();
                    if i < it.len() {
                        it.remove(i);
                    }
                    rem_save(&it);
                    again();
                });
            }
            row.append(&chk);
            row.append(&l);
            row.append(&del);
            list2.append(&row);
        }
    });
    *render.borrow_mut() = Some(f.clone());
    f();

    {
        let e = entry.clone();
        add_btn.connect_clicked(move |_| {
            let show = !gtk4::prelude::WidgetExt::is_visible(&e);
            e.set_visible(show);
            if show {
                e.grab_focus();
            }
        });
    }
    {
        let again = again.clone();
        entry.connect_activate(move |e| {
            let t = e.text().trim().to_string();
            if !t.is_empty() {
                let mut it = rem_load();
                it.push((false, t));
                rem_save(&it);
                e.set_text("");
                again();
            }
        });
    }
    {
        let again = again.clone();
        clear_btn.connect_clicked(move |_| {
            rem_save(&[]);
            again();
        });
    }
    every(30, move || f());
    b
}

/// first line of ~/.config/glass/quote.txt
fn quote_card() -> GBox {
    let b = card("wcard");
    b.set_valign(gtk4::Align::Center);
    let q = text("remember why you started.", "wquote");
    q.set_wrap(true);
    b.append(&q);
    every(30, move || {
        if let Ok(s) = fs::read_to_string(home().join(".config/glass/quote.txt")) {
            if let Some(l) = s.lines().find(|l| !l.trim().is_empty()) {
                q.set_text(l.trim());
            }
        }
    });
    b
}

fn cpu_times() -> Option<(u64, u64)> {
    let s = fs::read_to_string("/proc/stat").ok()?;
    let v: Vec<u64> = s.lines().next()?.split_whitespace().skip(1).filter_map(|x| x.parse().ok()).collect();
    Some((v.iter().sum(), v.get(3)? + v.get(4).copied().unwrap_or(0)))
}

fn mem_frac() -> Option<f64> {
    let s = fs::read_to_string("/proc/meminfo").ok()?;
    let get = |k: &str| -> Option<f64> { s.lines().find(|l| l.starts_with(k))?.split_whitespace().nth(1)?.parse().ok() };
    Some(1.0 - get("MemAvailable:")? / get("MemTotal:")?)
}

fn sysmon_card() -> GBox {
    let b = card("wcard");
    b.add_css_class("wsmallcard");
    let (cl, cb, ml, mb) = (text("CPU", "wsmall"), ProgressBar::new(), text("RAM", "wsmall"), ProgressBar::new());
    for w in [cl.upcast_ref::<gtk4::Widget>(), cb.upcast_ref(), ml.upcast_ref(), mb.upcast_ref()] {
        b.append(w);
    }
    let last = Rc::new(Cell::new(cpu_times().unwrap_or((0, 0))));
    glib::timeout_add_seconds_local(2, move || {
        if let Some((t, i)) = cpu_times() {
            let (lt, li) = last.get();
            let dt = t.saturating_sub(lt) as f64;
            let f = if dt > 0.0 { (1.0 - i.saturating_sub(li) as f64 / dt).clamp(0.0, 1.0) } else { 0.0 };
            last.set((t, i));
            cb.set_fraction(f);
            cl.set_text(&format!("CPU  {:.0}%", f * 100.0));
        }
        if let Some(m) = mem_frac() {
            mb.set_fraction(m);
            ml.set_text(&format!("RAM  {:.0}%", m * 100.0));
        }
        glib::ControlFlow::Continue
    });
    b
}

// ---- photos (2x2 tile, rotates every 15 minutes)
fn photo_tile(folder: std::path::PathBuf, offset: usize) -> Option<GBox> {
    let mut files: Vec<String> = fs::read_dir(folder)
        .ok()?
        .flatten()
        .map(|e| e.path())
        .filter(|p| {
            p.extension()
                .and_then(|x| x.to_str())
                .map_or(false, |x| matches!(x.to_lowercase().as_str(), "jpg" | "jpeg" | "jpe" | "jfif" | "png" | "webp" | "bmp" | "gif"))
        })
        .map(|p| p.to_string_lossy().into_owned())
        .collect();
    if files.is_empty() {
        return None;
    }
    files.sort();
    let b = card("wphoto");
    let pic = Picture::new();
    pic.set_can_shrink(false);
    pic.set_content_fit(gtk4::ContentFit::Cover);
    pic.set_overflow(gtk4::Overflow::Hidden);
    pic.add_css_class("wphotoimg");
    pic.set_size_request(2 * U + G, 2 * U + G);
    b.append(&pic);
    b.set_overflow(gtk4::Overflow::Hidden);
    let idx = Rc::new(Cell::new(offset));
    let files = Rc::new(files);
    every(900, move || {
        let path = files[idx.get() % files.len()].clone();
        idx.set(idx.get() + 2);
        let pic = pic.clone();
        let side = 2 * U + G;
        bg(move || cover(&path, side, side).map(|r| (r.bytes, r.w, r.h, r.stride, r.alpha)), move |raw| {
            if let Some((bytes, w, h, stride, alpha)) = raw {
                let fmt = if alpha { gdk::MemoryFormat::R8g8b8a8 } else { gdk::MemoryFormat::R8g8b8 };
                pic.set_paintable(Some(&gdk::MemoryTexture::new(w, h, fmt, &bytes, stride)));
            }
        });
    });
    Some(b)
}

// ---- picture widget: pictures chosen in Settings > Pictures (widgets.pictures.selected / .dir)
fn pictures_dir(cfg: &Value) -> std::path::PathBuf {
    let d = cfg["widgets"]["pictures"]["dir"].as_str().unwrap_or("~/Pictures/pics");
    match d.strip_prefix("~/") {
        Some(r) => home().join(r),
        None => d.into(),
    }
}

fn is_image(p: &std::path::Path) -> bool {
    p.extension().and_then(|x| x.to_str()).map_or(false, |x| matches!(x.to_lowercase().as_str(), "jpg" | "jpeg" | "jpe" | "jfif" | "png" | "webp" | "bmp" | "gif"))
}

/// the chosen pictures; nothing chosen means every picture in the folder
fn picture_paths(cfg: &Value) -> Vec<String> {
    let dir = pictures_dir(cfg);
    let sel: Vec<String> = cfg["widgets"]["pictures"]["selected"]
        .as_array()
        .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
        .unwrap_or_default();
    let mut out: Vec<String> = sel.iter().map(|n| dir.join(n)).filter(|p| p.is_file()).map(|p| p.to_string_lossy().into_owned()).collect();
    if out.is_empty() {
        out = fs::read_dir(&dir).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| is_image(p))
            .map(|p| p.to_string_lossy().into_owned()).collect();
        out.sort();
        out.truncate(300);
    }
    out
}

fn picture_card() -> GBox {
    let b = card("wphoto");
    let side = 2 * U + G;
    let pic = Picture::new();
    pic.set_size_request(side, side);
    pic.set_can_shrink(true);
    pic.set_content_fit(gtk4::ContentFit::Cover);
    pic.set_overflow(gtk4::Overflow::Hidden);
    pic.add_css_class("wphotoimg");
    let hint = text("Pick pictures in Settings > Pictures", "wsmall");
    hint.set_wrap(true);
    hint.set_halign(gtk4::Align::Center);
    hint.set_valign(gtk4::Align::Center);
    let ov = gtk4::Overlay::new();
    ov.set_child(Some(&pic));
    ov.add_overlay(&hint);
    b.append(&ov);
    b.set_overflow(gtk4::Overflow::Hidden);

    let sig = Rc::new(RefCell::new(String::new()));
    let cur = Rc::new(RefCell::new(String::new()));
    let (idx, ticks) = (Rc::new(Cell::new(0usize)), Rc::new(Cell::new(0u32)));
    every(2, move || {
        let paths = picture_paths(&config::load());
        let s = paths.join("\n");
        let mut changed = false;
        if *sig.borrow() != s {
            *sig.borrow_mut() = s;
            idx.set(0);
            ticks.set(0);
            changed = true;
        } else {
            ticks.set(ticks.get() + 1);
            if paths.len() > 1 && ticks.get() % 30 == 0 {
                idx.set((idx.get() + 1) % paths.len()); // several chosen: rotate every minute
                changed = true;
            }
        }
        hint.set_visible(paths.is_empty());
        if paths.is_empty() {
            pic.set_paintable(gdk::Paintable::NONE);
            cur.borrow_mut().clear();
            return;
        }
        if !changed {
            return;
        }
        let path = paths[idx.get() % paths.len()].clone();
        *cur.borrow_mut() = path.clone();
        let (pic, cur, want) = (pic.clone(), cur.clone(), path.clone());
        bg(move || cover(&path, side, side).map(|r| (r.bytes, r.w, r.h, r.stride, r.alpha)), move |raw| {
            if *cur.borrow() != want {
                return;
            }
            if let Some((bytes, w, h, stride, alpha)) = raw {
                let fmt = if alpha { gdk::MemoryFormat::R8g8b8a8 } else { gdk::MemoryFormat::R8g8b8 };
                pic.set_paintable(Some(&gdk::MemoryTexture::new(w, h, fmt, &bytes, stride)));
            }
        });
    });
    b
}

// ---- weather (4x2: current + next hours)
struct Wx {
    city: String,
    temp: String,
    desc: String,
    hi: String,
    lo: String,
    icon: &'static str,
    hours: Vec<(String, &'static str, String)>,
}

fn wx_icon(code: i64) -> &'static str {
    match code {
        113 => "\u{F0599}",
        116 => "\u{F0595}",
        119 | 122 => "\u{F0590}",
        143 | 248 | 260 => "\u{F0591}",
        200 | 386 | 389 | 392 | 395 => "\u{F0593}",
        179 | 182 | 185 | 227 | 230 | 281 | 284 | 311 | 314 | 317 | 320 | 323 | 326 | 329 | 332 | 335 | 338
        | 350 | 362 | 365 | 368 | 371 | 374 | 377 => "\u{F0598}",
        _ => "\u{F0597}",
    }
}

fn fetch_wx(units: &str, location: &str) -> Option<Wx> {
    let cache = home().join(".cache/glass/weather-big.json");
    let url = format!("https://wttr.in/{}?format=j1", location.replace(' ', "+"));
    let live = Command::new("curl").args(["-s", "-m", "10", "-A", "curl/8", &url]).output().ok()
        .filter(|o| o.status.success())
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .and_then(|s| serde_json::from_str::<Value>(&s).ok().map(|v| (s, v)));
    let body: Value = match live {
        Some((s, v)) => {
            let _ = fs::create_dir_all(cache.parent()?);
            let _ = fs::write(&cache, s);
            v
        }
        None => serde_json::from_str(&fs::read_to_string(&cache).ok()?).ok()?,
    };
    let u = if units == "imperial" { "F" } else { "C" };
    let cur = &body["current_condition"][0];
    let d0 = &body["weather"][0];
    let area = body["nearest_area"][0]["areaName"][0]["value"].as_str().unwrap_or("Weather");
    let city = if location.is_empty() { area.to_string() } else { location.to_string() };
    let now_h = glib::DateTime::now_local().map(|d| d.hour()).unwrap_or(0) as i64;
    let mut hours = Vec::new();
    for (di, day) in [d0, &body["weather"][1]].iter().enumerate() {
        for h in day["hourly"].as_array().into_iter().flatten() {
            let hr = h["time"].as_str().and_then(|t| t.parse::<i64>().ok()).unwrap_or(0) / 100;
            if di == 0 && hr + 3 <= now_h {
                continue;
            }
            if hours.len() < 6 {
                let label = match hr { 0 => "12AM".to_string(), 12 => "12PM".to_string(), h if h < 12 => format!("{h}AM"), h => format!("{}PM", h - 12) };
                let code = h["weatherCode"].as_str().and_then(|c| c.parse().ok()).unwrap_or(0);
                hours.push((label, wx_icon(code), format!("{}°", h[format!("temp{u}")].as_str().unwrap_or("-"))));
            }
        }
    }
    Some(Wx {
        city,
        temp: format!("{}°", cur[format!("temp_{u}")].as_str()?),
        desc: cur["weatherDesc"][0]["value"].as_str().unwrap_or("").to_string(),
        hi: d0[format!("maxtemp{u}")].as_str().unwrap_or("-").to_string(),
        lo: d0[format!("mintemp{u}")].as_str().unwrap_or("-").to_string(),
        icon: wx_icon(cur["weatherCode"].as_str().and_then(|c| c.parse().ok()).unwrap_or(0)),
        hours,
    })
}

fn weather_card(units: String, location: String) -> GBox {
    let b = card("wcard");
    let top = GBox::new(Orientation::Horizontal, 8);
    let left = GBox::new(Orientation::Vertical, 0);
    let right = GBox::new(Orientation::Vertical, 2);
    right.set_halign(gtk4::Align::End);
    right.set_hexpand(true);
    let (city, temp) = (text("Weather", "wtitle"), text("--°", "wbig"));
    let (icon, desc, hl) = (label("", "wwxicon", 1.0), label("", "wsmall", 1.0), label("", "wsmall", 1.0));
    left.append(&city);
    left.append(&temp);
    for w in [&icon, &desc, &hl] {
        right.append(w);
    }
    top.append(&left);
    top.append(&right);
    let row = GBox::new(Orientation::Horizontal, 0);
    row.set_homogeneous(true);
    row.set_vexpand(true);
    row.set_valign(gtk4::Align::End);
    b.append(&top);
    b.append(&row);

    let refresh = move || {
        let (u, loc) = (units.clone(), location.clone());
        let (city, temp, icon, desc, hl, row) = (city.clone(), temp.clone(), icon.clone(), desc.clone(), hl.clone(), row.clone());
        bg(move || fetch_wx(&u, &loc), move |w| match w {
            None => desc.set_text("No weather data"),
            Some(w) => {
                city.set_text(&w.city);
                temp.set_text(&w.temp);
                icon.set_text(w.icon);
                desc.set_text(&w.desc);
                hl.set_text(&format!("H:{}°  L:{}°", w.hi, w.lo));
                while let Some(c) = row.first_child() {
                    row.remove(&c);
                }
                for (t, i, d) in w.hours {
                    let col = GBox::new(Orientation::Vertical, 2);
                    for (s, css) in [(t, "whour"), (i.to_string(), "whicon"), (d, "whtemp")] {
                        let l = label(&s, css, 0.5);
                        col.append(&l);
                    }
                    row.append(&col);
                }
            }
        });
    };
    refresh();
    glib::timeout_add_seconds_local(1200, move || {
        refresh();
        glib::ControlFlow::Continue
    });
    b
}

// ---- music (4x1): only the allowed MPRIS players (default Spotify, mpd/RMPC, vinyl) can reach this card
fn playerctl(player: &str, arg: &str) {
    let _ = Command::new("playerctl").args(["-p", player, arg]).spawn();
}

#[derive(Clone, Copy, PartialEq)]
enum Ic {
    Prev,
    Play,
    Next,
}

/// round, drawn buttons (no font glyphs, so they always show)
fn icon_button(kind: Ic, playing: Rc<Cell<bool>>, on_click: impl Fn() + 'static) -> DrawingArea {
    let size = if kind == Ic::Play { 42 } else { 34 };
    let a = DrawingArea::new();
    a.set_content_width(size);
    a.set_content_height(size);
    a.set_valign(gtk4::Align::Center);
    a.set_cursor_from_name(Some("pointer"));
    let hover = Rc::new(Cell::new(false));
    let hv = hover.clone();
    a.set_draw_func(move |_, cr: &Context, w, h| {
        let (w, h) = (w as f64, h as f64);
        let (cx, cy) = (w / 2.0, h / 2.0);
        let tau = std::f64::consts::TAU;
        let hot = hv.get();
        if kind == Ic::Play {
            let (r, g, b) = accent_rgb();
            cr.set_source_rgba(1.0, 1.0, 1.0, if hot { 1.0 } else { 0.92 });
            let _ = cr.arc(cx, cy, w / 2.0 - 1.0, 0.0, tau);
            let _ = cr.fill();
            cr.set_source_rgba(r * 0.35, g * 0.35, b * 0.35, 1.0);
            if playing.get() {
                cr.rectangle(cx - 6.5, cy - 7.0, 4.5, 14.0);
                cr.rectangle(cx + 2.0, cy - 7.0, 4.5, 14.0);
            } else {
                cr.move_to(cx - 4.5, cy - 8.0);
                cr.line_to(cx + 8.0, cy);
                cr.line_to(cx - 4.5, cy + 8.0);
                cr.close_path();
            }
            let _ = cr.fill();
        } else {
            if hot {
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.18);
                let _ = cr.arc(cx, cy, w / 2.0 - 1.0, 0.0, tau);
                let _ = cr.fill();
            }
            let d = if kind == Ic::Next { 1.0 } else { -1.0 };
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.95);
            cr.move_to(cx + d * -6.0, cy - 7.0);
            cr.line_to(cx + d * 4.0, cy);
            cr.line_to(cx + d * -6.0, cy + 7.0);
            cr.close_path();
            let bx = if d > 0.0 { cx + 5.0 } else { cx - 8.0 };
            cr.rectangle(bx, cy - 7.0, 3.0, 14.0);
            let _ = cr.fill();
        }
    });
    let motion = gtk4::EventControllerMotion::new();
    {
        let (hover, a2) = (hover.clone(), a.clone());
        motion.connect_enter(move |_, _, _| {
            hover.set(true);
            a2.queue_draw();
        });
    }
    {
        let (hover, a2) = (hover.clone(), a.clone());
        motion.connect_leave(move |_| {
            hover.set(false);
            a2.queue_draw();
        });
    }
    a.add_controller(motion);
    let click = gtk4::GestureClick::new();
    click.connect_released(move |_, _, _, _| on_click());
    a.add_controller(click);
    a
}

fn music_card(players: String) -> GBox {
    let b = card("wcard");
    b.add_css_class("wsmallcard");
    let row = GBox::new(Orientation::Horizontal, 10);
    row.set_valign(gtk4::Align::Center);
    let art = Picture::new();
    art.set_size_request(60, 60);
    art.set_can_shrink(true); // never let a big cover grow the card
    art.set_halign(gtk4::Align::Start);
    art.set_valign(gtk4::Align::Center);
    art.set_content_fit(gtk4::ContentFit::Cover);
    art.set_overflow(gtk4::Overflow::Hidden);
    art.add_css_class("wmusicart");
    let info = GBox::new(Orientation::Vertical, 2);
    info.set_hexpand(true);
    info.set_valign(gtk4::Align::Center);
    let (title, artist) = (text("Music is stopped", "wtitle"), text("", "wsmall"));
    title.set_ellipsize(pango::EllipsizeMode::End);
    artist.set_ellipsize(pango::EllipsizeMode::End);
    let prog = ProgressBar::new();
    prog.set_visible(false);
    info.append(&title);
    info.append(&artist);
    info.append(&prog);

    let playing = Rc::new(Cell::new(false));
    let current: Rc<RefCell<String>> = Rc::default(); // player being shown ("" = none playing)
    let target = {
        let (current, players) = (current.clone(), players.clone());
        move || {
            let c = current.borrow().clone();
            if c.is_empty() { players.clone() } else { c }
        }
    };
    let (t1, t2, t3) = (target.clone(), target.clone(), target);
    let prev = icon_button(Ic::Prev, playing.clone(), move || playerctl(&t1(), "previous"));
    let play = icon_button(Ic::Play, playing.clone(), move || playerctl(&t2(), "play-pause"));
    let next = icon_button(Ic::Next, playing.clone(), move || playerctl(&t3(), "next"));
    let btns = GBox::new(Orientation::Horizontal, 4);
    btns.set_valign(gtk4::Align::Center);
    for w in [&prev, &play, &next] {
        btns.append(w);
    }
    row.append(&art);
    row.append(&info);
    row.append(&btns);
    b.append(&row);

    let last_art: Rc<RefCell<String>> = Rc::default();
    every(2, move || {
        let (title, artist, play, art, last_art, playing, current, prog) =
            (title.clone(), artist.clone(), play.clone(), art.clone(), last_art.clone(), playing.clone(), current.clone(), prog.clone());
        let list = players.clone();
        bg(
            move || {
                // only query players whose name is on the allowlist (instances like "spotify.instance123" match "spotify")
                let allowed: Vec<String> = list.split(',').map(|s| s.trim().to_lowercase()).filter(|s| !s.is_empty()).collect();
                let names = Command::new("playerctl").arg("-l").output().ok()
                    .and_then(|o| String::from_utf8(o.stdout).ok()).unwrap_or_default();
                let mut out = String::new();
                for n in names.lines().map(str::trim).filter(|n| !n.is_empty()) {
                    let base = n.split('.').next().unwrap_or(n).to_lowercase();
                    if !allowed.contains(&base) {
                        continue;
                    }
                    if let Some(o) = Command::new("playerctl")
                        .args(["-p", n, "metadata", "--format",
                               "{{status}}\t{{title}}\t{{artist}}\t{{mpris:artUrl}}\t{{position}}\t{{mpris:length}}"])
                        .output().ok().filter(|o| o.status.success())
                    {
                        out.push_str(n);
                        out.push('\t');
                        out.push_str(String::from_utf8_lossy(&o.stdout).trim_end());
                        out.push('\n');
                    }
                }
                Some(out)
            },
            move |out| {
                let out = out.unwrap_or_default();
                let rows: Vec<Vec<&str>> = out.lines().map(|l| l.split('\t').collect::<Vec<_>>()).filter(|f| f.len() >= 7).collect();
                // prefer a playing player, then a paused one; stopped ones don't count
                let pick = rows.iter().find(|f| f[1] == "Playing").or_else(|| rows.iter().find(|f| f[1] == "Paused"));
                let Some(f) = pick else {
                    title.set_text("Music is stopped");
                    artist.set_text("");
                    prog.set_visible(false);
                    playing.set(false);
                    play.queue_draw();
                    current.borrow_mut().clear();
                    art.set_paintable(gdk::Paintable::NONE);
                    last_art.borrow_mut().clear();
                    return;
                };
                *current.borrow_mut() = f[0].to_string();
                title.set_text(if f[2].is_empty() { "Unknown" } else { f[2] });
                artist.set_text(f[3]);
                playing.set(f[1] == "Playing");
                play.queue_draw();
                let (pos, len) = (f[5].parse::<f64>().unwrap_or(0.0), f[6].parse::<f64>().unwrap_or(0.0));
                prog.set_visible(len > 0.0);
                if len > 0.0 {
                    prog.set_fraction((pos / len).clamp(0.0, 1.0));
                }
                let url = f[4].to_string();
                if url != *last_art.borrow() {
                    *last_art.borrow_mut() = url.clone();
                    if url.is_empty() {
                        art.set_paintable(gdk::Paintable::NONE);
                        return;
                    }
                    let (art, last_art, want) = (art.clone(), last_art.clone(), url.clone());
                    bg(
                        move || {
                            let path = if let Some(p) = url.strip_prefix("file://") {
                                p.to_string()
                            } else {
                                let mut h = std::collections::hash_map::DefaultHasher::new();
                                std::hash::Hash::hash(&url, &mut h);
                                let path = format!("/tmp/glass-art-{:x}", std::hash::Hasher::finish(&h));
                                if !std::path::Path::new(&path).exists() {
                                    let ok = Command::new("curl").args(["-sfL", "-m", "8", "-o", &path, &url]).status().map_or(false, |s| s.success());
                                    if !ok {
                                        let _ = fs::remove_file(&path);
                                        return None;
                                    }
                                }
                                path
                            };
                            // pre-scale to exactly 60x60 so a huge cover can never grow the card
                            cover(&path, 60, 60).map(|r| (r.bytes, r.w, r.h, r.stride, r.alpha))
                        },
                        move |raw| {
                            // ignore a slow download for a track that has already changed
                            if *last_art.borrow() != want {
                                return;
                            }
                            if let Some((bytes, w, h, stride, alpha)) = raw {
                                let fmt = if alpha { gdk::MemoryFormat::R8g8b8a8 } else { gdk::MemoryFormat::R8g8b8 };
                                art.set_paintable(Some(&gdk::MemoryTexture::new(w, h, fmt, &bytes, stride)));
                            }
                        },
                    );
                }
            },
        );
    });
    b
}

// ---------------------------------------------------------------- grid + windows
struct Tile {
    id: &'static str,
    cw: i32,
    ch: i32,
    def: (i32, i32),
    w: GBox,
    cell: Cell<(i32, i32)>,
    shown: Cell<bool>,
}

struct Ctx {
    win: ApplicationWindow,
    fixed: Fixed,
    ghost: GBox,
    tiles: Vec<Tile>,
    ox: i32,
    oy: i32,
}

fn span(n: i32) -> i32 {
    n * U + (n - 1) * G
}

impl Ctx {
    fn px(&self, c: (i32, i32)) -> (f64, f64) {
        ((self.ox + c.0 * P) as f64, (self.oy + c.1 * P) as f64)
    }

    fn overlaps(a: (i32, i32, i32, i32), b: (i32, i32, i32, i32)) -> bool {
        a.0 < b.0 + b.2 && b.0 < a.0 + a.2 && a.1 < b.1 + b.3 && b.1 < a.1 + a.3
    }

    /// nearest free cell to `want` for tile `idx`, avoiding `taken` rects (col, row, w, h)
    fn free_cell(taken: &[(i32, i32, i32, i32)], want: (i32, i32), cw: i32, ch: i32) -> (i32, i32) {
        for d in 0..80i32 {
            for dy in -d..=d {
                let rem = d - dy.abs();
                for dx in if rem == 0 { vec![0] } else { vec![-rem, rem] } {
                    let (c, r) = (want.0 + dx, want.1 + dy);
                    if c >= 0 && r >= 0 && !taken.iter().any(|t| Self::overlaps((c, r, cw, ch), *t)) {
                        return (c, r);
                    }
                }
            }
        }
        want
    }

    fn rect(t: &Tile) -> (i32, i32, i32, i32) {
        let c = t.cell.get();
        (c.0, c.1, t.cw, t.ch)
    }

    fn update_input_region(&self) {
        let Some(surface) = self.win.surface() else { return };
        let reg = Region::create();
        for t in self.tiles.iter().filter(|t| t.shown.get()) {
            let (x, y) = self.px(t.cell.get());
            let _ = reg.union_rectangle(&RectangleInt::new(x as i32, y as i32, span(t.cw), span(t.ch)));
        }
        surface.set_input_region(&reg);
    }

    /// place every shown tile at its wanted cell, nudging overlaps to the nearest free cell
    fn layout(&self, cfg: &Value) {
        let master = cfg["widgets"]["enabled"].as_bool().unwrap_or(true);
        let mut taken: Vec<(i32, i32, i32, i32)> = Vec::new();
        for t in &self.tiles {
            let it = &cfg["widgets"]["items"][t.id];
            let on = master && it["enabled"].as_bool().unwrap_or(true);
            t.shown.set(on);
            t.w.set_visible(on);
            if !on {
                continue;
            }
            let want = (
                it["col"].as_i64().map_or(t.def.0, |n| n as i32),
                it["row"].as_i64().map_or(t.def.1, |n| n as i32),
            );
            let cell = Self::free_cell(&taken, want, t.cw, t.ch);
            t.cell.set(cell);
            taken.push((cell.0, cell.1, t.cw, t.ch));
            let (x, y) = self.px(cell);
            self.fixed.move_(&t.w, x, y);
        }
        self.update_input_region();
    }

    fn hit(&self, x: f64, y: f64) -> Option<usize> {
        self.tiles.iter().enumerate().rev().find_map(|(i, t)| {
            if !t.shown.get() {
                return None;
            }
            let (px, py) = self.px(t.cell.get());
            (x >= px && x < px + span(t.cw) as f64 && y >= py && y < py + span(t.ch) as f64).then_some(i)
        })
    }

    fn snap(&self, idx: usize, x: f64, y: f64) -> (i32, i32) {
        let t = &self.tiles[idx];
        let want = (((x - self.ox as f64) / P as f64).round().max(0.0) as i32, ((y - self.oy as f64) / P as f64).round().max(0.0) as i32);
        let taken: Vec<_> = self.tiles.iter().enumerate().filter(|(i, o)| *i != idx && o.shown.get()).map(|(_, o)| Self::rect(o)).collect();
        Self::free_cell(&taken, want, t.cw, t.ch)
    }
}

fn save_cell(id: &str, c: (i32, i32)) {
    let mut cfg = config::load();
    cfg["widgets"]["items"][id]["col"] = json!(c.0);
    cfg["widgets"]["items"][id]["row"] = json!(c.1);
    let _ = config::save(&cfg);
}

fn wire_drag(ctx: &Rc<Ctx>) {
    let drag = GestureDrag::new();
    drag.set_button(gdk::BUTTON_PRIMARY);
    let active: Rc<Cell<Option<(usize, f64, f64)>>> = Rc::default();
    let raised: Rc<Cell<bool>> = Rc::default();
    {
        let (ctx, active, raised) = (ctx.clone(), active.clone(), raised.clone());
        drag.connect_drag_begin(move |_, x, y| {
            if let Some(i) = ctx.hit(x, y) {
                let t = &ctx.tiles[i];
                let (px, py) = ctx.px(t.cell.get());
                raised.set(false);
                active.set(Some((i, px, py)));
            }
        });
    }
    {
        let (ctx, active, raised) = (ctx.clone(), active.clone(), raised.clone());
        drag.connect_drag_update(move |_, dx, dy| {
            if let Some((i, px, py)) = active.get() {
                if !raised.get() {
                    if dx * dx + dy * dy < 36.0 {
                        return;
                    }
                    raised.set(true);
                    let t = &ctx.tiles[i];
                    // raise the tile above the others
                    ctx.fixed.remove(&t.w);
                    ctx.fixed.put(&t.w, px, py);
                    t.w.add_css_class("drag");
                    ctx.ghost.set_size_request(span(t.cw), span(t.ch));
                    ctx.fixed.move_(&ctx.ghost, px, py);
                    ctx.ghost.set_visible(true);
                }
                let (x, y) = ((px + dx).max(0.0), (py + dy).max(0.0));
                ctx.fixed.move_(&ctx.tiles[i].w, x, y);
                let c = ctx.snap(i, x, y);
                let (gx, gy) = ctx.px(c);
                ctx.fixed.move_(&ctx.ghost, gx, gy);
            }
        });
    }
    {
        let (ctx, active, raised) = (ctx.clone(), active.clone(), raised.clone());
        drag.connect_drag_end(move |_, dx, dy| {
            if let Some((i, px, py)) = active.take() {
                if !raised.replace(false) {
                    return;
                }
                let t = &ctx.tiles[i];
                let c = ctx.snap(i, (px + dx).max(0.0), (py + dy).max(0.0));
                t.cell.set(c);
                let (x, y) = ctx.px(c);
                ctx.fixed.move_(&t.w, x, y);
                t.w.remove_css_class("drag");
                ctx.ghost.set_visible(false);
                save_cell(t.id, c);
                ctx.update_input_region();
            }
        });
    }
    ctx.fixed.add_controller(drag);
}

/// after the layer window is mapped again, make the visible tiles clickable
fn restore_region(win: &ApplicationWindow, fixed: &Fixed) {
    if let Some(surface) = win.surface() {
        let reg = Region::create();
        let mut c = fixed.first_child();
        while let Some(w) = c {
            if gtk4::prelude::WidgetExt::is_visible(&w) {
                if let Some(b) = w.compute_bounds(fixed) {
                    let _ = reg.union_rectangle(&RectangleInt::new(b.x() as i32, b.y() as i32, b.width() as i32, b.height() as i32));
                }
            }
            c = w.next_sibling();
        }
        surface.set_input_region(&reg);
    }
}

/// true when the active workspace has at least one non-floating (tiled/fullscreen) window
fn tiled_open() -> bool {
    let run = |a: &[&str]| {
        Command::new("hyprctl")
            .args(a)
            .output()
            .ok()
            .and_then(|o| serde_json::from_slice::<Value>(&o.stdout).ok())
    };
    let id = run(&["-j", "activeworkspace"]).and_then(|v| v["id"].as_i64()).unwrap_or(-1);
    run(&["-j", "clients"])
        .and_then(|v| {
            v.as_array().map(|a| {
                a.iter().any(|c| {
                    c["workspace"]["id"].as_i64() == Some(id)
                        && c["mapped"].as_bool().unwrap_or(true)
                        && !c["hidden"].as_bool().unwrap_or(false)
                        && !c["floating"].as_bool().unwrap_or(false)
                })
            })
        })
        .unwrap_or(false)
}

fn autohide_log(msg: &str) {
    use std::io::Write;
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open("/tmp/glass-autohide.log") {
        let _ = writeln!(f, "{msg}");
    }
}

/// two background threads report "hide" (true) / "show" (false): a poller (safety net) and an event listener (instant)
fn autohide_watch(tx: std::sync::mpsc::Sender<bool>) {
    use std::io::{BufRead, BufReader};
    use std::os::unix::net::UnixStream;

    let txp = tx.clone();
    std::thread::spawn(move || {
        let mut last: Option<bool> = None;
        loop {
            let v = tiled_open();
            if last != Some(v) {
                last = Some(v);
                autohide_log(&format!("poll -> hide={v}"));
                if txp.send(v).is_err() {
                    return;
                }
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    });

    loop {
        if let (Ok(rt), Ok(sig)) = (std::env::var("XDG_RUNTIME_DIR"), std::env::var("HYPRLAND_INSTANCE_SIGNATURE")) {
            match UnixStream::connect(format!("{rt}/hypr/{sig}/.socket2.sock")) {
                Ok(s) => {
                    autohide_log("event socket connected");
                    for line in BufReader::new(s).lines().map_while(Result::ok) {
                        let ev = line.split(">>").next().unwrap_or("");
                        if matches!(
                            ev,
                            "openwindow" | "closewindow" | "movewindow" | "movewindowv2" | "workspace" | "workspacev2"
                                | "changefloatingmode" | "fullscreen" | "activewindow" | "activewindowv2"
                                | "focusedmon" | "moveworkspace"
                        ) {
                            let v = tiled_open();
                            autohide_log(&format!("event {ev} -> hide={v}"));
                            if tx.send(v).is_err() {
                                return;
                            }
                        }
                    }
                    autohide_log("event socket closed");
                }
                Err(e) => autohide_log(&format!("event socket error: {e}")),
            }
        } else {
            autohide_log("no HYPRLAND_INSTANCE_SIGNATURE");
        }
        std::thread::sleep(Duration::from_secs(2));
    }
}

pub fn build(app: &Application) {
    let p = CssProvider::new();
    #[allow(deprecated)]
    p.load_from_data(EXTRA_CSS);
    if let Some(d) = gdk::Display::default() {
        gtk4::style_context_add_provider_for_display(&d, &p, gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION + 1);
    }

    let cfg = config::load();
    let w = &cfg["widgets"];
    let (ml, mt) = (w["margin_left"].as_i64().unwrap_or(8) as i32, w["margin_top"].as_i64().unwrap_or(8) as i32);
    let units = w["units"].as_str().unwrap_or("metric").to_string();
    let location = w["location"].as_str().unwrap_or("").to_string();
    // only these MPRIS players may use the music card (playerctl names; browsers/YouTube are not listed)
    let players = w["music_players"]
        .as_array()
        .map(|a| a.iter().filter_map(|v| v.as_str()).collect::<Vec<_>>().join(","))
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "spotify,mpd,rmpc,vinyl".to_string());
    let photo_dir = w["photo_dir"].as_str().unwrap_or("~/Pictures/widgets").to_string();
    let photo_dir = match photo_dir.strip_prefix("~/") {
        Some(r) => home().join(r),
        None => photo_dir.into(),
    };

    let win = ApplicationWindow::builder().application(app).build();
    win.add_css_class("widgets");
    win.init_layer_shell();
    win.set_namespace("glass-widget"); // existing blur rule
    win.set_layer(Layer::Bottom);
    for e in [Edge::Top, Edge::Bottom, Edge::Left, Edge::Right] {
        win.set_anchor(e, true);
    }
    win.set_keyboard_mode(KeyboardMode::OnDemand);
    let fixed = Fixed::new();
    win.set_child(Some(&fixed));
    // autohide v4: the whole widget window is unmapped while a non-floating window is open (widgets.autohide=false in shell.json turns it off)
    if cfg["widgets"]["autohide"].as_bool().unwrap_or(true) {
        std::mem::forget(app.hold());
        let (tx, rx) = std::sync::mpsc::channel::<bool>();
        std::thread::spawn(move || autohide_watch(tx));
        let (w2, f2) = (win.clone(), fixed.clone());
        let hide = Rc::new(Cell::new(false));
        let shown = Rc::new(Cell::new(true));
        glib::timeout_add_local(Duration::from_millis(120), move || {
            while let Ok(v) = rx.try_recv() {
                hide.set(v);
            }
            let want = !hide.get();
            if shown.get() != want {
                // don't hide before the window has been shown the first time
                if !want && !gtk4::prelude::WidgetExt::is_mapped(&w2) {
                    return glib::ControlFlow::Continue;
                }
                shown.set(want);
                autohide_log(&format!("apply visible={want}"));
                if want {
                    w2.set_visible(true);
                    let (w3, f3) = (w2.clone(), f2.clone());
                    glib::timeout_add_local_once(Duration::from_millis(250), move || restore_region(&w3, &f3));
                } else {
                    w2.set_visible(false);
                }
            }
            glib::ControlFlow::Continue
        });
    }

    let ghost = GBox::new(Orientation::Vertical, 0);
    ghost.add_css_class("wghost");
    ghost.set_visible(false);
    fixed.put(&ghost, 0.0, 0.0);

    // id, cells wide, cells high, default cell, card
    let defs: Vec<(&'static str, i32, i32, (i32, i32), Option<GBox>)> = vec![
        ("clock", 2, 2, (0, 0), Some(clock_card())),
        ("weather", 4, 2, (2, 0), Some(weather_card(units, location.clone()))),
        ("photo", 2, 2, (6, 0), photo_tile(photo_dir.clone(), 0)),
        ("calendar", 2, 2, (0, 2), Some(calendar_card())),
        ("reminders", 2, 2, (2, 2), Some(reminders_card())),
        ("photo2", 2, 2, (4, 2), photo_tile(photo_dir, 1)),
        ("picture", 2, 2, (6, 2), Some(picture_card())),
        ("music", 4, 1, (0, 4), Some(music_card(players))),
        ("quote", 2, 1, (4, 4), Some(quote_card())),
        ("sysmon", 2, 1, (0, 5), Some(sysmon_card())),
        ("battery", 1, 1, (2, 5), Some(battery_card())),
        ("digital", 1, 1, (3, 5), Some(digital_card(if location.is_empty() { "Local".into() } else { location }))),
    ];
    let mut tiles = Vec::new();
    for (id, cw, ch, def, c) in defs {
        let Some(c) = c else { continue };
        c.add_css_class("wtile");
        c.set_size_request(span(cw), span(ch));
        c.set_halign(gtk4::Align::Start);
        c.set_valign(gtk4::Align::Start);
        c.set_overflow(gtk4::Overflow::Hidden);
        fixed.put(&c, 0.0, 0.0);
        tiles.push(Tile { id, cw, ch, def, w: c, cell: Cell::new(def), shown: Cell::new(true) });
    }
    let ctx = Rc::new(Ctx { win: win.clone(), fixed, ghost, tiles, ox: ml, oy: mt });
    wire_drag(&ctx);
    ctx.layout(&cfg);
    win.present();
    {
        let ctx = ctx.clone();
        glib::timeout_add_local_once(Duration::from_millis(300), move || ctx.update_input_region());
    }

    // follow the settings pane: any change to shell.json re-applies (debounced)
    let file = gio::File::for_path(config::path());
    if let Ok(m) = file.monitor_file(gio::FileMonitorFlags::NONE, gio::Cancellable::NONE) {
        let pending: Rc<RefCell<Option<glib::SourceId>>> = Rc::default();
        m.connect_changed(move |_, _, _, _| {
            if let Some(id) = pending.borrow_mut().take() {
                id.remove();
            }
            let (ctx, pending2) = (ctx.clone(), pending.clone());
            *pending.borrow_mut() = Some(glib::timeout_add_local_once(Duration::from_millis(150), move || {
                pending2.borrow_mut().take();
                ctx.layout(&config::load());
            }));
        });
        std::mem::forget(m);
    }
}
