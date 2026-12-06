//! Applications launcher: glass search + category chips + most-used row + app grid.
use crate::popup::{Opts, Popup};
use crate::ui::*;
use crate::uninstall as un;
use glasswing_core::{config, home, proc};
use gtk4::prelude::*;
use gtk4::{gdk, gio, glib, graphene, pango, Align, Box as GBox, Button, Entry, EventControllerKey, FlowBox,
           GestureClick, Image, Label, Orientation, Overlay, PolicyType, ScrolledWindow, SelectionMode,
           Separator, Stack, Switch};
use serde_json::{json, Value};
use std::{cell::{Cell, RefCell}, path::PathBuf, rc::Rc, time::Duration};

const COLS: u32 = 5;
const ICON: i32 = 56;
const GROUPS: [&str; 9] =
    ["Internet", "Media", "Games", "Development", "Office", "Graphics", "Utilities", "System", "Education"];

struct App {
    id: String,
    name: String,
    group: &'static str,
    info: gio::AppInfo,
}

/// Pick one friendly group for a .desktop `Categories=` value.
fn group_of(cats: &str) -> &'static str {
    let has = |names: &[&str]| cats.split(';').any(|c| names.contains(&c));
    if has(&["Game"]) {
        "Games"
    } else if has(&["Development", "IDE"]) {
        "Development"
    } else if has(&["Office", "Spreadsheet", "WordProcessor", "Presentation"]) {
        "Office"
    } else if has(&["Graphics", "Photography"]) {
        "Graphics"
    } else if has(&["AudioVideo", "Audio", "Video", "Player"]) {
        "Media"
    } else if has(&["Network", "WebBrowser", "Email", "InstantMessaging", "Chat"]) {
        "Internet"
    } else if has(&["Settings", "System", "Monitor", "PackageManager"]) {
        "System"
    } else if has(&["Education", "Science"]) {
        "Education"
    } else if has(&["Utility", "TextEditor", "Archiving", "Calculator", "FileManager"]) {
        "Utilities"
    } else {
        "Other"
    }
}

fn matches(app: &App, query: &str, cat: &str) -> bool {
    (cat == "All" || app.group == cat) && (query.is_empty() || app.name.to_lowercase().contains(query) || app.id.to_lowercase().contains(query))
}

fn usage_path() -> PathBuf {
    home().join(".local/share/glass/launcher.json")
}

fn load_counts() -> Value {
    std::fs::read_to_string(usage_path())
        .ok()
        .and_then(|t| serde_json::from_str::<Value>(&t).ok())
        .filter(|v| v.is_object())
        .unwrap_or_else(|| json!({}))
}

fn bump(id: &str) {
    let mut counts = load_counts();
    let n = counts[id].as_i64().unwrap_or(0) + 1;
    counts[id] = n.into();
    let path = usage_path();
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let tmp = path.with_extension("tmp");
    if std::fs::write(&tmp, serde_json::to_string_pretty(&counts).unwrap_or_default()).is_ok() {
        let _ = std::fs::rename(tmp, path);
    }
}

/// Up to `n` app ids: most launched first, then the dock's pinned apps to fill the row.
fn top_ids(apps: &[App], counts: &Value, pinned: &[String], n: usize) -> Vec<String> {
    let mut used: Vec<(&str, i64)> = apps
        .iter()
        .filter_map(|a| counts[&a.id].as_i64().filter(|c| *c > 0).map(|c| (a.id.as_str(), c)))
        .collect();
    used.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(b.0)));
    let mut out: Vec<String> = used.into_iter().map(|(id, _)| id.to_string()).take(n).collect();
    for id in pinned {
        if out.len() >= n {
            break;
        }
        if !out.contains(id) && apps.iter().any(|a| &a.id == id) {
            out.push(id.clone());
        }
    }
    out
}

fn build_apps() -> Vec<App> {
    let mut apps: Vec<App> = Vec::new();
    for info in gio::AppInfo::all() {
        if !info.should_show() {
            continue;
        }
        let id = info.id().map(|s| s.to_string()).unwrap_or_default();
        if id.is_empty() || apps.iter().any(|a| a.id == id) {
            continue;
        }
        let group = info
            .downcast_ref::<gio::DesktopAppInfo>()
            .and_then(|d| d.categories())
            .map_or("Other", |c| group_of(c.as_str()));
        apps.push(App { id, name: info.name().to_string(), group, info });
    }
    apps.sort_by_key(|a| a.name.to_lowercase());
    apps
}

#[derive(Clone, Copy, PartialEq)]
enum Mode {
    Grid,
    Info,
    Confirm,
    Orphans,
    Busy,
}

/// What we need to know about one app (plain data, so it can go to a worker thread).
#[derive(Clone)]
struct Target {
    id: String,
    name: String,
    file: Option<PathBuf>,
    wm_class: Option<String>,
}

struct Sheets {
    // App info page
    i_icon: Image,
    i_title: Label,
    i_rows: GBox,
    // Remove / unused-packages confirmation page
    c_icon: Image,
    c_title: Label,
    c_body: Label,
    c_data_row: GBox,
    c_switch: Switch,
    c_data_list: Label,
    c_ok: Button,
    c_cancel: Button,
    c_hint: Label,
    // Busy / result page
    b_text: Label,
}

struct Ui {
    popup: Rc<Popup>,
    stack: Stack,
    overlay: Overlay,
    menu: GBox,
    menu_target: RefCell<Option<Target>>,
    mode: Cell<Mode>,
    sheets: Sheets,
    plan: RefCell<Option<(Target, un::Plan)>>,
    orphans: RefCell<Vec<String>>,
    entry: Entry,
    chip_box: GBox,
    recent: GBox,
    recent_sep: Separator,
    flow: FlowBox,
    apps: RefCell<Vec<App>>,
    cat: RefCell<String>,
    dirty: Cell<bool>,
}

impl Ui {
    fn query(&self) -> String {
        self.entry.text().trim().to_lowercase()
    }

    fn app_button(self: &Rc<Self>, app: &App) -> Button {
        let btn = Button::new();
        btn.add_css_class("lapp");
        let col = GBox::new(Orientation::Vertical, 6);
        let img = match app.info.icon() {
            Some(icon) => Image::from_gicon(&icon),
            None => Image::from_icon_name("application-x-executable"),
        };
        img.set_pixel_size(ICON);
        col.append(&img);
        let name = Label::new(Some(&app.name));
        name.set_wrap(true);
        name.set_lines(2);
        name.set_max_width_chars(12);
        name.set_ellipsize(pango::EllipsizeMode::End);
        name.set_justify(gtk4::Justification::Center);
        col.append(&name);
        btn.set_child(Some(&col));
        let (ui, info, id) = (self.clone(), app.info.clone(), app.id.clone());
        btn.connect_clicked(move |_| ui.launch(&info, &id));

        // right-click: App info / Uninstall
        let right = GestureClick::new();
        right.set_button(3);
        let (ui, b, t) = (self.clone(), btn.clone(), Self::target_of(app));
        right.connect_pressed(move |g, _, x, y| {
            g.set_state(gtk4::EventSequenceState::Claimed);
            ui.show_menu(&b, x, y, t.clone());
        });
        btn.add_controller(right);
        btn
    }

    fn target_of(app: &App) -> Target {
        let d = app.info.downcast_ref::<gio::DesktopAppInfo>();
        Target {
            id: app.id.clone(),
            name: app.name.clone(),
            file: d.and_then(|d| d.filename()),
            wm_class: d.and_then(|d| d.startup_wm_class()).map(|s| s.to_string()),
        }
    }

    fn icon_of(&self, id: &str) -> Option<gio::Icon> {
        self.apps.borrow().iter().find(|a| a.id == id).and_then(|a| a.info.icon())
    }

    // ---------------------------------------------------------------- right-click menu
    fn show_menu(&self, btn: &Button, x: f64, y: f64, t: Target) {
        let Some(p) = btn.compute_point(&self.overlay, &graphene::Point::new(x as f32, y as f32)) else { return };
        let (ow, oh) = (self.overlay.width(), self.overlay.height());
        self.menu.set_margin_start((p.x() as i32).clamp(0, (ow - 190).max(0)));
        self.menu.set_margin_top((p.y() as i32).clamp(0, (oh - 100).max(0)));
        *self.menu_target.borrow_mut() = Some(t);
        self.menu.set_visible(true);
    }

    fn hide_menu(&self) {
        self.menu.set_visible(false);
    }

    fn back_to_grid(self: &Rc<Self>) {
        self.mode.set(Mode::Grid);
        self.hide_menu();
        self.stack.set_visible_child_name("grid");
        self.entry.grab_focus();
        if self.dirty.get() {
            self.fill_grid();
            self.on_show();
        }
    }

    // ---------------------------------------------------------------- App info
    fn open_info(self: &Rc<Self>, t: Target) {
        self.hide_menu();
        self.mode.set(Mode::Info);
        let sh = &self.sheets;
        sh.i_title.set_text(&t.name);
        match self.icon_of(&t.id) {
            Some(i) => sh.i_icon.set_from_gicon(&i),
            None => sh.i_icon.set_icon_name(Some("application-x-executable")),
        }
        clear(&sh.i_rows);
        sh.i_rows.append(&label("Loading…", Some("dimtext"), 0.0, false));
        self.stack.set_visible_child_name("info");
        let (ui, file, id) = (self.clone(), t.file.clone(), t.id.clone());
        bg(
            move || {
                let source = un::detect(file.as_deref(), &id);
                let mut rows = un::info_rows(&source);
                if let Some(f) = &file {
                    rows.push(("Shortcut file".into(), f.display().to_string()));
                }
                rows
            },
            move |rows| {
                clear(&ui.sheets.i_rows);
                for (k, v) in rows {
                    let row = GBox::new(Orientation::Horizontal, 12);
                    let key = label(&k, Some("dimtext"), 0.0, false);
                    key.set_size_request(110, -1);
                    key.set_valign(Align::Start);
                    let val = label(&v, Some("plain"), 0.0, true);
                    val.set_wrap(true);
                    row.append(&key);
                    row.append(&val);
                    ui.sheets.i_rows.append(&row);
                }
            },
        );
    }

    // ---------------------------------------------------------------- Uninstall
    fn open_confirm(self: &Rc<Self>, t: Target) {
        self.hide_menu();
        self.mode.set(Mode::Confirm);
        let sh = &self.sheets;
        sh.c_title.set_text(&format!("Remove {}?", t.name));
        match self.icon_of(&t.id) {
            Some(i) => sh.c_icon.set_from_gicon(&i),
            None => sh.c_icon.set_icon_name(Some("application-x-executable")),
        }
        sh.c_body.set_text("Checking what this removes…");
        sh.c_data_row.set_visible(false);
        sh.c_data_list.set_visible(false);
        sh.c_ok.set_sensitive(false);
        sh.c_ok.set_label("Remove (Y)");
        sh.c_hint.set_text("Y  Remove      N  Cancel");
        self.stack.set_visible_child_name("confirm");
        sh.c_cancel.grab_focus();
        let (ui, tt) = (self.clone(), t.clone());
        bg(
            move || un::plan(t.file.as_deref(), &t.id, t.wm_class.as_deref()),
            move |plan| ui.fill_confirm(tt, plan),
        );
    }

    fn fill_confirm(self: &Rc<Self>, t: Target, plan: un::Plan) {
        let sh = &self.sheets;
        if let Some(why) = &plan.blocked {
            sh.c_body.set_text(why);
            sh.c_ok.set_sensitive(false);
            sh.c_hint.set_text("N  Back");
        } else {
            let mut body = format!("This will uninstall {}.", plan.source.label());
            if !plan.also.is_empty() {
                body += &format!("
Also removed, because nothing else needs them: {}", plan.also.join(", "));
            }
            sh.c_body.set_text(&body);
            if !plan.leftovers.is_empty() {
                let shown: Vec<String> = plan.leftovers.iter().take(5).map(|p| p.display().to_string().replacen(&home().display().to_string(), "~", 1)).collect();
                let more = plan.leftovers.len().saturating_sub(5);
                sh.c_data_list.set_text(&(shown.join("
") + &if more > 0 { format!("
…and {more} more") } else { String::new() }));
                sh.c_switch.set_active(true);
                sh.c_data_row.set_visible(true);
                sh.c_data_list.set_visible(true);
            }
            sh.c_ok.set_sensitive(true);
        }
        *self.plan.borrow_mut() = Some((t, plan));
    }

    fn confirm_yes(self: &Rc<Self>) {
        match self.mode.get() {
            Mode::Confirm => {
                let Some((t, plan)) = self.plan.borrow().clone() else { return };
                if plan.blocked.is_some() {
                    return;
                }
                let delete = self.sheets.c_switch.is_active() && self.sheets.c_data_row.is_visible();
                self.busy(&format!("Removing {}…
Enter your password if asked.", t.name));
                let ui = self.clone();
                bg(move || un::execute(&plan, delete), move |res| ui.removal_done(res));
            }
            Mode::Orphans => {
                let list = self.orphans.borrow().clone();
                self.busy("Removing unused packages…
Enter your password if asked.");
                let ui = self.clone();
                bg(move || un::remove_orphans(&list), move |res| {
                    let msg = res.unwrap_or_else(|e| e);
                    ui.finish(&msg);
                });
            }
            _ => {}
        }
    }

    fn busy(&self, text: &str) {
        self.mode.set(Mode::Busy);
        self.sheets.b_text.set_text(text);
        self.stack.set_visible_child_name("busy");
    }

    fn removal_done(self: &Rc<Self>, res: Result<String, String>) {
        self.dirty.set(true);
        match res {
            Err(e) => self.finish(&e),
            Ok(msg) => {
                self.sheets.b_text.set_text(&format!("{msg}
Checking for leftover packages…"));
                let ui = self.clone();
                bg(un::orphans, move |list| {
                    if list.is_empty() {
                        ui.finish(&format!("{msg}
Nothing left behind."));
                    } else {
                        ui.offer_orphans(list);
                    }
                });
            }
        }
    }

    fn offer_orphans(self: &Rc<Self>, list: Vec<String>) {
        let sh = &self.sheets;
        self.mode.set(Mode::Orphans);
        sh.c_title.set_text("Clean up unused packages?");
        sh.c_icon.set_icon_name(Some("edit-clear-all"));
        sh.c_body.set_text(&format!(
            "{} package{} nothing needs any more:
{}",
            list.len(),
            if list.len() == 1 { " is" } else { "s are" },
            list.join(", ")
        ));
        sh.c_data_row.set_visible(false);
        sh.c_data_list.set_visible(false);
        sh.c_ok.set_label("Remove (Y)");
        sh.c_ok.set_sensitive(true);
        sh.c_hint.set_text("Y  Remove      N  Keep them");
        *self.orphans.borrow_mut() = list;
        self.stack.set_visible_child_name("confirm");
        sh.c_cancel.grab_focus();
    }

    /// Show a message, then return to the app grid.
    fn finish(self: &Rc<Self>, msg: &str) {
        self.dirty.set(true);
        self.busy(msg);
        let ui = self.clone();
        glib::timeout_add_local_once(Duration::from_millis(2200), move || {
            if ui.mode.get() == Mode::Busy {
                ui.back_to_grid();
            }
        });
    }

    fn launch(&self, info: &gio::AppInfo, id: &str) {
        self.popup.hide();
        match info.downcast_ref::<gio::DesktopAppInfo>().and_then(|d| d.filename()) {
            Some(file) => proc::fire(&["gio", "launch", &file.to_string_lossy()]),
            None => {
                let _ = info.launch(&[], gio::AppLaunchContext::NONE);
            }
        }
        bump(id);
    }

    /// (Re)build the grid from the installed apps.
    fn fill_grid(self: &Rc<Self>) {
        clear_flow(&self.flow);
        let apps = build_apps();
        for a in &apps {
            self.flow.insert(&self.app_button(a), -1);
        }
        *self.apps.borrow_mut() = apps;
        self.dirty.set(false);
    }

    fn fill_chips(self: &Rc<Self>) {
        clear(&self.chip_box);
        let present: Vec<&str> = {
            let apps = self.apps.borrow();
            GROUPS.iter().copied().filter(|g| apps.iter().any(|a| a.group == *g)).collect()
        };
        let mut names = vec!["All"];
        names.extend(present);
        let cur = self.cat.borrow().clone();
        for n in names {
            let b = Button::with_label(n);
            b.add_css_class("lchip");
            if n == cur {
                b.add_css_class("current");
            }
            let ui = self.clone();
            b.connect_clicked(move |_| {
                *ui.cat.borrow_mut() = n.to_string();
                ui.fill_chips();
                ui.flow.invalidate_filter();
                ui.update_recent();
            });
            self.chip_box.append(&b);
        }
    }

    fn update_recent(self: &Rc<Self>) {
        clear(&self.recent);
        let show = self.query().is_empty() && *self.cat.borrow() == "All";
        self.recent.set_visible(show);
        self.recent_sep.set_visible(show);
        if !show {
            return;
        }
        let pinned: Vec<String> = config::load()["dock"]["pinned"]
            .as_array()
            .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
            .unwrap_or_default();
        let apps = self.apps.borrow();
        for id in top_ids(&apps, &load_counts(), &pinned, COLS as usize) {
            if let Some(a) = apps.iter().find(|a| a.id == id) {
                self.recent.append(&self.app_button(a));
            }
        }
    }

    fn on_show(self: &Rc<Self>) {
        self.mode.set(Mode::Grid);
        self.hide_menu();
        self.stack.set_visible_child_name("grid");
        if self.dirty.get() {
            self.fill_grid();
        }
        self.entry.set_text("");
        *self.cat.borrow_mut() = "All".into();
        self.fill_chips();
        self.flow.invalidate_filter();
        self.update_recent();
        self.entry.grab_focus();
    }

    fn launch_first(&self) {
        let (q, cat) = (self.query(), self.cat.borrow().clone());
        let pick = self.apps.borrow().iter().find(|a| matches(a, &q, &cat)).map(|a| (a.info.clone(), a.id.clone()));
        if let Some((info, id)) = pick {
            self.launch(&info, &id);
        }
    }
}

fn clear_flow(f: &FlowBox) {
    while let Some(c) = f.first_child() {
        f.remove(&c);
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts { width: 680, centered: true, autohide: true, top: 130 });
    p.center_on_screen();

    // ---- page 1: the app grid
    let grid_page = GBox::new(Orientation::Vertical, 6);
    let head = GBox::new(Orientation::Horizontal, 4);
    head.append(&label("󰀻", Some("lglyph"), 0.5, false));
    let entry = Entry::new();
    entry.add_css_class("lsearch");
    entry.set_placeholder_text(Some("Applications"));
    entry.set_hexpand(true);
    head.append(&entry);
    grid_page.append(&head);

    let chip_box = GBox::new(Orientation::Horizontal, 6);
    let chips = ScrolledWindow::new();
    chips.set_policy(PolicyType::Automatic, PolicyType::Never);
    chips.set_child(Some(&chip_box));
    grid_page.append(&chips);

    let recent = GBox::new(Orientation::Horizontal, 0);
    recent.set_homogeneous(true);
    grid_page.append(&recent);
    let recent_sep = Separator::new(Orientation::Horizontal);
    recent_sep.add_css_class("lsep");
    grid_page.append(&recent_sep);

    let flow = FlowBox::new();
    flow.add_css_class("lgrid");
    flow.set_selection_mode(SelectionMode::None);
    flow.set_homogeneous(true);
    flow.set_min_children_per_line(COLS);
    flow.set_max_children_per_line(COLS);
    flow.set_valign(Align::Start);
    let scroller = ScrolledWindow::new();
    scroller.set_policy(PolicyType::Never, PolicyType::Automatic);
    scroller.set_min_content_height(330);
    scroller.set_max_content_height(330);
    scroller.set_child(Some(&flow));
    grid_page.append(&scroller);

    // ---- page 2: App info
    let info_page = GBox::new(Orientation::Vertical, 10);
    info_page.add_css_class("lsheet");
    let i_icon = Image::new();
    i_icon.set_pixel_size(64);
    i_icon.set_halign(Align::Start);
    let i_title = label("", Some("ltitle"), 0.0, false);
    let i_rows = GBox::new(Orientation::Vertical, 8);
    info_page.append(&i_icon);
    info_page.append(&i_title);
    info_page.append(&i_rows);
    let spacer = GBox::new(Orientation::Vertical, 0);
    spacer.set_vexpand(true);
    info_page.append(&spacer);
    info_page.append(&label("Esc  Back", Some("nhint"), 0.5, false));

    // ---- page 3: confirm (remove app / remove unused packages)
    let c_page = GBox::new(Orientation::Vertical, 10);
    c_page.add_css_class("lsheet");
    let c_icon = Image::new();
    c_icon.set_pixel_size(64);
    c_icon.set_halign(Align::Start);
    let c_title = label("", Some("ltitle"), 0.0, false);
    let c_body = label("", Some("plain"), 0.0, false);
    c_body.set_wrap(true);
    let c_switch = Switch::new();
    c_switch.set_valign(Align::Center);
    let c_data_row = GBox::new(Orientation::Horizontal, 10);
    c_data_row.append(&label("Also delete its settings and data", Some("plain"), 0.0, true));
    c_data_row.append(&c_switch);
    let c_data_list = label("", Some("dimtext"), 0.0, false);
    c_data_list.set_wrap(true);
    let buttons = GBox::new(Orientation::Horizontal, 10);
    buttons.set_halign(Align::End);
    let c_cancel = Button::with_label("Cancel (N)");
    c_cancel.add_css_class("chip");
    let c_ok = Button::with_label("Remove (Y)");
    c_ok.add_css_class("chip");
    c_ok.add_css_class("danger");
    buttons.append(&c_cancel);
    buttons.append(&c_ok);
    let c_hint = label("", Some("nhint"), 0.5, false);
    let spacer2 = GBox::new(Orientation::Vertical, 0);
    spacer2.set_vexpand(true);
    for w in [&c_icon.clone().upcast::<gtk4::Widget>(), c_title.upcast_ref(), c_body.upcast_ref(), c_data_row.upcast_ref(), c_data_list.upcast_ref(), spacer2.upcast_ref(), buttons.upcast_ref(), c_hint.upcast_ref()] {
        c_page.append(w);
    }

    // ---- page 4: working / result
    let busy_page = GBox::new(Orientation::Vertical, 10);
    busy_page.add_css_class("lsheet");
    busy_page.set_valign(Align::Center);
    let b_text = label("", Some("ltitle"), 0.5, false);
    b_text.set_wrap(true);
    b_text.set_justify(gtk4::Justification::Center);
    busy_page.append(&b_text);

    let stack = Stack::new();
    stack.set_hhomogeneous(true);
    stack.set_vhomogeneous(true);
    stack.add_named(&grid_page, Some("grid"));
    stack.add_named(&info_page, Some("info"));
    stack.add_named(&c_page, Some("confirm"));
    stack.add_named(&busy_page, Some("busy"));

    // ---- right-click menu floats over the grid
    let menu = GBox::new(Orientation::Vertical, 2);
    menu.add_css_class("lmenu");
    menu.set_halign(Align::Start);
    menu.set_valign(Align::Start);
    menu.set_visible(false);
    let overlay = Overlay::new();
    overlay.set_child(Some(&stack));
    overlay.add_overlay(&menu);
    p.root.append(&overlay);

    let ui = Rc::new(Ui {
        popup: p.clone(),
        stack,
        overlay: overlay.clone(),
        menu: menu.clone(),
        menu_target: RefCell::new(None),
        mode: Cell::new(Mode::Grid),
        sheets: Sheets { i_icon, i_title, i_rows, c_icon, c_title, c_body, c_data_row, c_switch, c_data_list, c_ok: c_ok.clone(), c_cancel: c_cancel.clone(), c_hint, b_text },
        plan: RefCell::new(None),
        orphans: RefCell::new(Vec::new()),
        entry,
        chip_box,
        recent,
        recent_sep,
        flow,
        apps: RefCell::default(),
        cat: RefCell::new("All".into()),
        dirty: Cell::new(true),
    });
    ui.fill_grid();

    // menu items
    for (text, danger) in [("󰋽   App info", false), ("󰆴   Uninstall…", true)] {
        let b = Button::with_label(text);
        b.add_css_class("lmenu-item");
        if danger {
            b.add_css_class("danger");
        }
        let u = ui.clone();
        b.connect_clicked(move |_| {
            let t = u.menu_target.borrow().clone();
            if let Some(t) = t {
                if danger { u.open_confirm(t) } else { u.open_info(t) }
            }
        });
        menu.append(&b);
    }
    // a click anywhere outside the menu closes it
    let dismiss = GestureClick::new();
    dismiss.set_button(0);
    dismiss.set_propagation_phase(gtk4::PropagationPhase::Capture);
    let (u, ov) = (ui.clone(), overlay.clone());
    dismiss.connect_pressed(move |_, _, x, y| {
        let inside = u.menu.compute_bounds(&ov).map_or(false, |r| r.contains_point(&graphene::Point::new(x as f32, y as f32)));
        if u.menu.is_visible() && !inside {
            u.hide_menu();
        }
    });
    overlay.add_controller(dismiss);

    // confirm / cancel buttons
    let u = ui.clone();
    c_ok.connect_clicked(move |_| u.confirm_yes());
    let u = ui.clone();
    c_cancel.connect_clicked(move |_| u.back_to_grid());

    // keyboard: Y / N on the confirm page, Esc goes back one step
    let keys = EventControllerKey::new();
    keys.set_propagation_phase(gtk4::PropagationPhase::Capture);
    let u = ui.clone();
    keys.connect_key_pressed(move |_, key, _, _| {
        let is = |a: gdk::Key, b: gdk::Key| key == a || key == b;
        match u.mode.get() {
            Mode::Grid => {
                if key == gdk::Key::Escape && u.menu.is_visible() {
                    u.hide_menu();
                    return glib::Propagation::Stop;
                }
                glib::Propagation::Proceed
            }
            Mode::Info => {
                if key == gdk::Key::Escape || key == gdk::Key::BackSpace {
                    u.back_to_grid();
                }
                glib::Propagation::Stop
            }
            Mode::Confirm | Mode::Orphans => {
                if is(gdk::Key::y, gdk::Key::Y) {
                    u.confirm_yes();
                } else if is(gdk::Key::n, gdk::Key::N) || key == gdk::Key::Escape {
                    u.back_to_grid();
                } else {
                    return glib::Propagation::Proceed; // Tab / Enter work on the buttons
                }
                glib::Propagation::Stop
            }
            Mode::Busy => glib::Propagation::Stop, // don't interrupt a removal
        }
    });
    p.win.add_controller(keys);

    let u = ui.clone();
    ui.flow.set_filter_func(move |child| {
        let (q, cat) = (u.query(), u.cat.borrow().clone());
        u.apps.borrow().get(child.index() as usize).map_or(false, |a| matches(a, &q, &cat))
    });
    let u = ui.clone();
    ui.entry.connect_changed(move |_| {
        u.flow.invalidate_filter();
        u.update_recent();
    });
    let u = ui.clone();
    ui.entry.connect_activate(move |_| u.launch_first());

    // pick up newly installed / hidden apps next time the launcher opens
    let u = ui.clone();
    let monitor = gio::AppInfoMonitor::get();
    monitor.connect_changed(move |_| u.dirty.set(true));
    std::mem::forget(monitor);

    let u = ui.clone();
    p.set_on_show(move || u.on_show());
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn groups() {
        assert_eq!(group_of("Network;WebBrowser;"), "Internet");
        assert_eq!(group_of("Game;ActionGame;"), "Games");
        assert_eq!(group_of("Development;IDE;TextEditor;"), "Development");
        assert_eq!(group_of("AudioVideo;Audio;Player;"), "Media");
        assert_eq!(group_of("System;TerminalEmulator;"), "System");
        assert_eq!(group_of("Utility;"), "Utilities");
        assert_eq!(group_of(""), "Other");
    }

    fn app(id: &str, name: &str, group: &'static str) -> App {
        App { id: id.into(), name: name.into(), group, info: gio::AppInfo::create_from_commandline("true", None, gio::AppInfoCreateFlags::NONE).unwrap() }
    }

    #[test]
    fn filtering_and_top_row() {
        let apps = vec![app("a.desktop", "Alpha", "Media"), app("b.desktop", "Beta", "Games"), app("c.desktop", "Gamma", "Games")];
        assert!(matches(&apps[1], "", "Games") && !matches(&apps[0], "", "Games"));
        assert!(matches(&apps[2], "gam", "All") && !matches(&apps[0], "gam", "All"));
        let counts = json!({"c.desktop": 5, "a.desktop": 2});
        let pinned = vec!["b.desktop".to_string(), "a.desktop".to_string(), "zzz.desktop".to_string()];
        assert_eq!(top_ids(&apps, &counts, &pinned, 5), ["c.desktop", "a.desktop", "b.desktop"]);
        assert_eq!(top_ids(&apps, &json!({}), &pinned, 1), ["b.desktop"]);
    }
}
