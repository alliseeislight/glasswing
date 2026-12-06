//! GTK4 layer-shell UI for Lucent.
//!
//! A single compact glass card: bar-sized when idle, expanding downward into a
//! results list only once the user types. All search providers live in
//! `search.rs`; this file only handles presentation and input.

use crate::clipboard::ClipboardHistory;
use crate::config::Config;
use crate::fuzzy::highlight;
use crate::ipc;
use crate::results::{Action, ResultItem};
use crate::search::SearchEngine;
use anyhow::Result;
use gtk4::gdk::prelude::*;
use gtk4::prelude::*;
use gtk4_layer_shell::{Edge, KeyboardMode, Layer, LayerShell};
use std::cell::RefCell;
use std::rc::Rc;
use std::sync::mpsc::Receiver;
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

type AnimationId = Rc<RefCell<Option<glib::SourceId>>>;

/// Number of result rows that fit before the list scrolls.
const VISIBLE_RESULT_ROWS: usize = 7;

struct UiState {
    results: Vec<ResultItem>,
    rows: Vec<gtk4::ListBoxRow>,
    pending_danger: Option<(usize, Instant)>,
    debounce: Option<glib::SourceId>,
}

pub fn run(
    config: Config,
    engine: Arc<SearchEngine>,
    clipboard: ClipboardHistory,
    commands: Receiver<ipc::Command>,
    start_visible: bool,
) -> Result<()> {
    let commands = Rc::new(RefCell::new(commands));
    let app = gtk4::Application::builder()
        .application_id("dev.lucent.launcher")
        .build();

    app.connect_activate(move |app| {
        build_ui(
            app,
            config.clone(),
            engine.clone(),
            clipboard.clone(),
            commands.clone(),
            start_visible,
        );
    });

    // Clap has already consumed argv; don't let GLib parse `show`/`hide` as GTK flags.
    let args: [&str; 0] = [];
    app.run_with_args(&args);
    let _ = std::fs::remove_file(crate::paths::socket_path());
    Ok(())
}

fn build_ui(
    app: &gtk4::Application,
    config: Config,
    engine: Arc<SearchEngine>,
    clipboard: ClipboardHistory,
    commands: Rc<RefCell<Receiver<ipc::Command>>>,
    start_visible: bool,
) {
    let display = gtk4::gdk::Display::default().expect("no Wayland display");
    let provider = gtk4::CssProvider::new();
    #[allow(deprecated)]
    provider.load_from_data(&stylesheet(&config));
    gtk4::style_context_add_provider_for_display(
        &display,
        &provider,
        gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION,
    );
    {
        let __p = gtk4::CssProvider::new();
        __p.load_from_path(format!("{}/.config/glass/liquid-glass.css", std::env::var("HOME").unwrap_or_default()));
        gtk4::style_context_add_provider_for_display(&display, &__p, gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION + 50);
    }

    let base_margin = primary_monitor(&display)
        .map(|monitor| {
            (monitor.geometry().height() as f64 * config.appearance.top_offset_ratio) as i32
        })
        .unwrap_or(360);
    let animation: AnimationId = Rc::new(RefCell::new(None));

    let window = gtk4::Window::new();
    window.init_layer_shell();
    window.set_namespace(Some("lucent"));
    window.set_layer(Layer::Overlay);
    window.set_anchor(Edge::Top, true);
    window.set_exclusive_zone(0);
    window.set_keyboard_mode(KeyboardMode::OnDemand);
    window.set_decorated(false);
    window.set_resizable(false);
    window.set_default_size(config.appearance.width + 24, -1);
    window.set_margin(Edge::Top, base_margin);
    window.add_css_class("lucent-window");
    window.set_opacity(0.0);

    // Transparent margin keeps the rounded glass card clear of screen edges.
    let shell = gtk4::Box::new(gtk4::Orientation::Vertical, 0);
    shell.add_css_class("shell");
    window.set_child(Some(&shell));

    let card = gtk4::Box::new(gtk4::Orientation::Vertical, 0);
    card.add_css_class("glass-card");
    card.set_size_request(config.appearance.width, -1);
    shell.append(&card);

    // Search bar — the only visible element in the idle state.
    let header = gtk4::Box::new(gtk4::Orientation::Horizontal, 14);
    header.add_css_class("search-bar");
    let search_glyph = gtk4::Label::new(Some("⌕"));
    search_glyph.add_css_class("search-icon");
    let entry = gtk4::Entry::new();
    entry.set_placeholder_text(Some(placeholder_text()));
    entry.set_has_frame(false);
    entry.set_hexpand(true);
    entry.add_css_class("search-entry");
    header.append(&search_glyph);
    header.append(&entry);
    card.append(&header);

    // These stay hidden until there is a query.
    let separator = gtk4::Separator::new(gtk4::Orientation::Horizontal);
    separator.add_css_class("divider");
    separator.set_visible(false);
    card.append(&separator);

    let list = gtk4::ListBox::new();
    list.set_selection_mode(gtk4::SelectionMode::Single);
    list.set_activate_on_single_click(false);
    list.add_css_class("results");
    let scrolled = gtk4::ScrolledWindow::new();
    scrolled.set_policy(gtk4::PolicyType::Never, gtk4::PolicyType::Automatic);
    scrolled.set_propagate_natural_height(true);
    scrolled.set_visible(false);
    scrolled.add_css_class("results-scroll");
    scrolled.set_child(Some(&list));
    card.append(&scrolled);

    let empty = gtk4::Label::new(Some("No results"));
    empty.add_css_class("empty-state");
    empty.set_visible(false);
    card.append(&empty);

    app.add_window(&window);

    let state = Rc::new(RefCell::new(UiState {
        results: Vec::new(),
        rows: Vec::new(),
        pending_danger: None,
        debounce: None,
    }));

    let show = {
        let window = window.clone();
        let entry = entry.clone();
        let engine = engine.clone();
        let clipboard = clipboard.clone();
        let state = state.clone();
        let list = list.clone();
        let separator = separator.clone();
        let scrolled = scrolled.clone();
        let empty = empty.clone();
        let animation = animation.clone();
        move || {
            engine.refresh_dynamic();
            entry.set_placeholder_text(Some(placeholder_text()));
            let clip = clipboard.clone();
            ClipboardHistory::read_current(move |text| {
                if let Some(text) = text {
                    clip.remember(&text);
                }
            });
            entry.set_text("");
            if let Some(source) = state.borrow_mut().debounce.take() {
                source.remove();
            }
            update_results(&entry, &list, &separator, &scrolled, &empty, &engine, &state);
            window.set_keyboard_mode(KeyboardMode::Exclusive);
            window.set_opacity(0.0);
            window.set_margin(Edge::Top, base_margin + 10);
            window.show();
            window.present();
            entry.grab_focus();
            animate_window(&window, base_margin, true, &animation);
        }
    };

    let hide = {
        let window = window.clone();
        let animation = animation.clone();
        move || {
            if window.is_visible() {
                animate_window(&window, base_margin, false, &animation);
            }
        }
    };

    // Populate on each keystroke, with a very small debounce.
    {
        let state = state.clone();
        let entry_signal = entry.clone();
        let entry_for_timeout = entry.clone();
        let list = list.clone();
        let separator = separator.clone();
        let scrolled = scrolled.clone();
        let empty = empty.clone();
        let engine = engine.clone();
        entry_signal.connect_changed(move |_| {
            if let Some(source) = state.borrow_mut().debounce.take() {
                source.remove();
            }
            let source = glib::timeout_add_local(
                Duration::from_millis(config.general.debounce_ms),
                {
                    let entry = entry_for_timeout.clone();
                    let list = list.clone();
                    let separator = separator.clone();
                    let scrolled = scrolled.clone();
                    let empty = empty.clone();
                    let engine = engine.clone();
                    let state = state.clone();
                    move || {
                        update_results(
                            &entry,
                            &list,
                            &separator,
                            &scrolled,
                            &empty,
                            &engine,
                            &state,
                        );
                        state.borrow_mut().debounce = None;
                        glib::ControlFlow::Break
                    }
                },
            );
            state.borrow_mut().debounce = Some(source);
        });
    }

    // Row activation
    let activate = {
        let hide = hide.clone();
        let config = config.clone();
        let state = state.clone();
        let entry = entry.clone();
        move |index: usize, alternate: bool| {
            let item = state.borrow().results.get(index).cloned();
            let Some(item) = item else { return };
            let action = if alternate {
                item.alternate.clone().unwrap_or(item.action.clone())
            } else {
                item.action.clone()
            };

            // Confirm dangerous system actions with a second Enter.
            if !alternate && item.subtitle.contains("Press ↵ twice") {
                let now = Instant::now();
                let confirmed = state
                    .borrow()
                    .pending_danger
                    .is_some_and(|(i, at)| i == index && now.duration_since(at) < Duration::from_secs(4));
                if !confirmed {
                    state.borrow_mut().pending_danger = Some((index, now));
                    return;
                }
                state.borrow_mut().pending_danger = None;
            }

            if matches!(action, Action::None) {
                if let Some(prefix) = item.hint_prefix() {
                    entry.set_text(prefix);
                }
                return;
            }
            if let Err(e) = crate::results::execute(&action, &config) {
                eprintln!("lucent: {e}");
            }
            hide();
        }
    };

    {
        let activate = activate.clone();
        list.connect_row_activated(move |_, row| {
            if let Ok(index) = row.widget_name().parse::<usize>() {
                activate(index, false);
            }
        });
    }

    // Keyboard handling
    let key = gtk4::EventControllerKey::new();
    {
        let state = state.clone();
        let list = list.clone();
        let activate = activate.clone();
        let hide = hide.clone();
        let app = app.clone();
        let entry = entry.clone();
        key.connect_key_pressed(move |_, keyval, _code, modifiers| {
            use gtk4::gdk::Key;
            let control = modifiers.contains(gtk4::gdk::ModifierType::CONTROL_MASK);
            let alt = modifiers.contains(gtk4::gdk::ModifierType::ALT_MASK);
            let move_by = |delta: i32| {
                let count = state.borrow().results.len() as i32;
                if count == 0 {
                    return;
                }
                let current = list.selected_row().map(|r| r.index()).unwrap_or(0);
                let next = (current + delta).clamp(0, count - 1);
                if let Some(row) = list.row_at_index(next) {
                    list.select_row(Some(&row));
                }
            };
            match keyval {
                Key::Escape => {
                    hide();
                    return glib::Propagation::Stop;
                }
                Key::Up => move_by(-1),
                Key::Down => move_by(1),
                Key::Page_Up => move_by(-5),
                Key::Page_Down => move_by(5),
                Key::k if control => move_by(-1),
                Key::j if control => move_by(1),
                Key::Return | Key::KP_Enter => {
                    let index = list.selected_row().map(|r| r.index()).unwrap_or(0) as usize;
                    activate(index, alt);
                }
                Key::Tab => {
                    let index = list.selected_row().map(|r| r.index()).unwrap_or(0) as usize;
                    let kind = state.borrow().results.get(index).map(|r| r.kind);
                    if let Some(prefix) = kind.and_then(prefix_for_kind) {
                        let current = entry.text();
                        let text = current.strip_prefix(prefix).unwrap_or(&current);
                        entry.set_text(&format!("{prefix}{text}"));
                        entry.set_position(-1);
                    }
                }
                Key::c | Key::C if control => {
                    hide();
                    app.quit();
                }
                Key::q | Key::Q if control => {
                    hide();
                    app.quit();
                }
                _ => return glib::Propagation::Proceed,
            }
            glib::Propagation::Stop
        });
    }
    entry.add_controller(key);

    // Dismiss when focus leaves the window (clicking another window, for example).
    if config.general.hide_on_focus_loss {
        let focus = gtk4::EventControllerFocus::new();
        let hide = hide.clone();
        focus.connect_leave(move |_| hide());
        window.add_controller(focus);
    }

    // IPC poll
    {
        let show = show.clone();
        let hide = hide.clone();
        let app = app.clone();
        let window = window.clone();
        glib::timeout_add_local(Duration::from_millis(60), move || {
            let receiver = commands.borrow_mut();
            while let Ok(command) = receiver.try_recv() {
                match command {
                    ipc::Command::Toggle => {
                        if window.is_visible() {
                            hide();
                        } else {
                            show();
                        }
                    }
                    ipc::Command::Show => show(),
                    ipc::Command::Hide => hide(),
                    ipc::Command::Quit => {
                        app.quit();
                        return glib::ControlFlow::Break;
                    }
                }
            }
            glib::ControlFlow::Continue
        });
    }

    window.connect_close_request(|_| {
        glib::Propagation::Stop // keep the single instance alive
    });

    if start_visible {
        show();
    }
}

/// Short, responsive fade with a few pixels of vertical movement.
fn animate_window(window: &gtk4::Window, base_margin: i32, reveal: bool, animation: &AnimationId) {
    if let Some(source) = animation.borrow_mut().take() {
        source.remove();
    }
    let start = Instant::now();
    let duration_secs = if reveal { 0.14 } else { 0.11 };
    let window = window.clone();
    let animation_for_cb = animation.clone();
    let source = glib::timeout_add_local(Duration::from_millis(16), move || {
        let t = (start.elapsed().as_secs_f64() / duration_secs).min(1.0);
        let eased = 1.0 - (1.0 - t).powi(3);
        if reveal {
            window.set_opacity(eased);
            window.set_margin(Edge::Top, base_margin + ((1.0 - eased) * 10.0) as i32);
        } else {
            window.set_opacity(1.0 - eased);
            window.set_margin(Edge::Top, base_margin + (eased * 8.0) as i32);
        }
        if t >= 1.0 {
            if !reveal {
                window.hide();
                window.set_keyboard_mode(KeyboardMode::OnDemand);
            }
            animation_for_cb.borrow_mut().take();
            glib::ControlFlow::Break
        } else {
            glib::ControlFlow::Continue
        }
    });
    *animation.borrow_mut() = Some(source);
}

fn update_results(
    entry: &gtk4::Entry,
    list: &gtk4::ListBox,
    separator: &gtk4::Separator,
    scrolled: &gtk4::ScrolledWindow,
    empty: &gtk4::Label,
    engine: &SearchEngine,
    state: &Rc<RefCell<UiState>>,
) {
    let query = entry.text();
    let searching = !query.trim().is_empty();
    let items = if searching { engine.query(&query) } else { Vec::new() };

    let old_rows = std::mem::take(&mut state.borrow_mut().rows);
    for row in old_rows {
        list.remove(&row);
    }

    let mut rows = Vec::with_capacity(items.len());
    for (index, item) in items.iter().enumerate() {
        let row = gtk4::ListBoxRow::new();
        row.set_widget_name(&index.to_string());
        row.add_css_class("result-row");
        row.set_child(Some(&result_row(item)));
        list.append(&row);
        rows.push(row);
    }
    if let Some(row) = list.row_at_index(0) {
        list.select_row(Some(&row));
    }
    size_results(scrolled, &rows);

    let has_results = !items.is_empty();
    separator.set_visible(has_results);
    scrolled.set_visible(has_results);
    empty.set_visible(searching && !has_results);

    let mut borrowed = state.borrow_mut();
    borrowed.results = items;
    borrowed.rows = rows;
    borrowed.pending_danger = None;
}

/// Let GTK size the list from the rows it actually built, but never show more
/// than `VISIBLE_RESULT_ROWS` rows at once. No pixel row height is assumed.
fn size_results(scrolled: &gtk4::ScrolledWindow, rows: &[gtk4::ListBoxRow]) {
    let measured: i32 = rows
        .iter()
        .take(VISIBLE_RESULT_ROWS)
        .map(|row| row.preferred_size().1.height())
        .sum();
    scrolled.set_max_content_height(if measured > 0 { measured } else { -1 });
}

fn result_row(item: &ResultItem) -> gtk4::Box {
    let row = gtk4::Box::new(gtk4::Orientation::Horizontal, 10);
    row.add_css_class("row-content");
    row.add_css_class(item.kind.css_class());

    let icon_box = gtk4::Box::new(gtk4::Orientation::Horizontal, 0);
    icon_box.set_size_request(26, 26);
    icon_box.set_halign(gtk4::Align::Center);
    icon_box.add_css_class("icon-badge");
    if let Some(name) = &item.icon_name {
        let image = gtk4::Image::new();
        image.set_icon_name(Some(name));
        image.set_pixel_size(20);
        icon_box.append(&image);
    } else {
        let glyph = gtk4::Label::new(Some(&item.glyph));
        glyph.add_css_class("glyph");
        icon_box.append(&glyph);
    }

    let text = gtk4::Box::new(gtk4::Orientation::Vertical, 1);
    text.set_hexpand(true);
    let title = gtk4::Label::new(None);
    title.set_markup(&highlight(&item.title, &item.positions));
    title.set_xalign(0.0);
    title.set_ellipsize(gtk4::pango::EllipsizeMode::End);
    title.add_css_class("title");
    let subtitle = gtk4::Label::new(Some(&item.subtitle));
    subtitle.set_xalign(0.0);
    subtitle.set_ellipsize(gtk4::pango::EllipsizeMode::End);
    subtitle.add_css_class("subtitle");
    text.append(&title);
    text.append(&subtitle);

    row.append(&icon_box);
    row.append(&text);
    row
}

trait HintPrefix {
    fn hint_prefix(&self) -> Option<&str>;
}
impl HintPrefix for ResultItem {
    fn hint_prefix(&self) -> Option<&str> {
        if self.hint.is_empty() {
            None
        } else {
            Some(self.hint)
        }
    }
}

/// The search bar greeting changes with the local time of day.
fn placeholder_text() -> &'static str {
    let hour = glib::DateTime::now_local()
        .map(|date_time| date_time.hour())
        .unwrap_or_else(|_| {
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|elapsed| ((elapsed.as_secs() % 86_400) / 3_600) as i32)
                .unwrap_or(0)
        });
    greeting_for_hour(hour)
}

fn greeting_for_hour(hour: i32) -> &'static str {
    match hour {
        5..=11 => "Morning, sir. What are we searching for today?",
        12..=17 => "Afternoon, sir. What are we searching for today?",
        _ => "Evening, sir. What are we searching for today?",
    }
}

fn prefix_for_kind(kind: crate::results::Kind) -> Option<&'static str> {
    use crate::results::Kind;
    match kind {
        Kind::App => Some("@"),
        Kind::Command => Some(">"),
        Kind::File | Kind::Directory => Some("/"),
        Kind::History => Some("~"),
        Kind::Web => Some("?"),
        Kind::Calculator => Some("="),
        Kind::Snippet => Some("#"),
        Kind::Clipboard => Some("$"),
        Kind::System => Some("!"),
    }
}

fn primary_monitor(display: &gtk4::gdk::Display) -> Option<gtk4::gdk::Monitor> {
    display
        .monitors()
        .item(0)
        .and_then(|o| o.downcast::<gtk4::gdk::Monitor>().ok())
}

fn stylesheet(config: &Config) -> String {
    let a = config.appearance.opacity.clamp(0.0, 1.0);
    let accent = sanitize_color(&config.appearance.accent);
    format!(
        r#"
        .lucent-window {{
            background: transparent;
            color: rgba(244, 248, 252, 0.96);
            font-family: "Inter", "SF Pro Display", "Segoe UI", sans-serif;
            font-size: 15px;
        }}
        .shell {{ margin: 12px; }}
        .glass-card {{
            background: rgba(18, 24, 33, {a});
            border-radius: {radius}px;
            border: 1px solid rgba(255, 255, 255, 0.11);
            box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.09);
        }}
        .search-bar {{ min-height: 64px; padding: 0 22px; }}
        .search-icon {{
            min-width: 24px;
            color: rgba(226, 236, 246, 0.58);
            font-size: 26px;
        }}
        .search-entry {{
            background: transparent;
            border: none;
            outline: none;
            box-shadow: none;
            padding: 0 12px;
            color: rgba(247, 250, 253, 0.98);
            font-size: 22px;
            caret-color: {accent};
        }}
        .search-entry placeholder {{
            color: rgba(220, 230, 240, 0.40);
            font-size: 22px;
        }}
        .divider {{
            background: rgba(255, 255, 255, 0.075);
            margin: 0 18px;
        }}
        .results-scroll {{ margin: 6px 10px 10px 10px; }}
        .results {{ background: transparent; border: none; }}
        .result-row {{ background: transparent; margin: 0 4px; border-radius: 12px; }}
        .row-content {{
            padding: 9px 12px;
            border-radius: 12px;
            background: transparent;
            transition: background 120ms ease;
        }}
        .result-row:hover .row-content {{ background: rgba(255, 255, 255, 0.055); }}
        .result-row:selected .row-content {{
            background: rgba(255, 255, 255, 0.09);
            box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.055);
        }}
        .icon-badge {{
            min-width: 34px;
            min-height: 34px;
            border-radius: 10px;
            background: rgba(255, 255, 255, 0.055);
            color: rgba(226, 236, 246, 0.76);
        }}
        .glyph {{ font-size: 18px; }}
        .title {{
            font-weight: 500;
            font-size: 16px;
            color: rgba(246, 249, 252, 0.96);
        }}
        .subtitle {{
            font-size: 13px;
            color: rgba(208, 220, 232, 0.48);
        }}
        .empty-state {{
            padding: 16px;
            font-size: 14px;
            color: rgba(214, 224, 234, 0.44);
        }}
    "#,
        a = a,
        radius = config.appearance.corner_radius,
        accent = accent
    )
}

/// Only allow simple #rrggbb colors into generated CSS.
fn sanitize_color(value: &str) -> String {
    let trimmed = value.trim();
    if trimmed.len() == 7
        && trimmed.starts_with('#')
        && trimmed[1..].chars().all(|c| c.is_ascii_hexdigit())
    {
        trimmed.to_string()
    } else {
        "#9AC4D4".to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::greeting_for_hour;

    #[test]
    fn greeting_follows_time_of_day() {
        assert!(greeting_for_hour(5).starts_with("Morning"));
        assert!(greeting_for_hour(11).starts_with("Morning"));
        assert!(greeting_for_hour(12).starts_with("Afternoon"));
        assert!(greeting_for_hour(17).starts_with("Afternoon"));
        assert!(greeting_for_hour(18).starts_with("Evening"));
        assert!(greeting_for_hour(4).starts_with("Evening"));
    }
}
