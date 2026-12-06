//! Settings > Pictures: choose which pictures the desktop "picture" widget shows.
//! Lives in settings/pictures.rs; the parent module's helpers (Page, group, sec, dim...) come in via super::*.
use super::*;
use gtk4::{gdk, gdk_pixbuf, gio, CssProvider, FlowBox, Picture, SelectionMode};
use std::rc::Weak;

const TW: i32 = 150;
const TH: i32 = 100;

type Raw = (glib::Bytes, i32, i32, usize, bool);

fn dir_text() -> String {
    let cfg = config::load();
    cfg["widgets"]["pictures"]["dir"].as_str().unwrap_or("~/Pictures/pics").to_string()
}

fn expand(d: &str) -> PathBuf {
    match d.strip_prefix("~/") {
        Some(r) => sl::home().join(r),
        None => PathBuf::from(d),
    }
}

fn picked_of() -> Vec<String> {
    let cfg = config::load();
    cfg["widgets"]["pictures"]["selected"]
        .as_array()
        .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

/// scale to fill TW x TH, then crop the middle
fn thumb(path: &str) -> Option<Raw> {
    let (_, iw, ih) = gdk_pixbuf::Pixbuf::file_info(path)?;
    let k = (TW as f64 / iw as f64).max(TH as f64 / ih as f64);
    let sw = TW.max((iw as f64 * k + 0.5) as i32);
    let sh = TH.max((ih as f64 * k + 0.5) as i32);
    let pix = gdk_pixbuf::Pixbuf::from_file_at_scale(path, sw, sh, false).ok()?;
    let sub = pix.new_subpixbuf((sw - TW) / 2, (sh - TH) / 2, TW, TH);
    Some((sub.read_pixel_bytes(), TW, TH, sub.rowstride() as usize, sub.has_alpha()))
}

fn save_picked(v: &[String]) {
    let mut cfg = config::load();
    cfg["widgets"]["pictures"]["selected"] = v.to_vec().into();
    let _ = config::save(&cfg);
}

pub struct PicturesPage {
    root: GBox,
    me: Weak<PicturesPage>,
    syncing: Cell<bool>,
    show: Switch,
    entry: Entry,
    flow: FlowBox,
    status: Label,
    picked: RefCell<Vec<String>>,
    buttons: RefCell<Vec<(String, Button, Label)>>,
    gen: Rc<Cell<u32>>,
}

impl PicturesPage {
    pub fn new() -> Rc<PicturesPage> {
        let provider = CssProvider::new();
        let css = ".pthumb { padding: 0; border-radius: 14px; border: 2px solid transparent; background: rgba(255,255,255,0.06); min-width: 0; min-height: 0; }\n\
                   .pthumb:hover { background-color: rgba(255,255,255,0.14); }\n\
                   .pthumb.picked { border-color: @glass_accent; }\n\
                   label.pcheck { background-color: @glass_accent; color: #101218; border-radius: 10px; min-width: 20px; min-height: 20px; font-weight: bold; margin: 6px; }";
        #[allow(deprecated)]
        provider.load_from_data(&(accent::defines(accent::compute(&accent::kitty_path())) + css));
        if let Some(d) = gdk::Display::default() {
            gtk4::style_context_add_provider_for_display(&d, &provider, gtk4::STYLE_PROVIDER_PRIORITY_APPLICATION + 1);
        }

        let (root, status) = new_page();
        let cfg = config::load();

        root.append(&sec("Picture widget"));
        let grp = group();
        let show = Switch::new();
        show.set_active(cfg["widgets"]["items"]["picture"]["enabled"].as_bool().unwrap_or(true));
        add_row(&grp, &switch_row("Show picture widget", &show));
        let frow = GBox::new(Orientation::Horizontal, 8);
        frow.add_css_class("srow");
        frow.append(&label("Folder", Some("plain"), 0.0, false));
        let entry = Entry::new();
        entry.set_hexpand(true);
        entry.set_text(&dir_text());
        entry.set_tooltip_text(Some("Press Enter to load this folder"));
        frow.append(&entry);
        add_row(&grp, &frow);
        root.append(&grp);

        root.append(&sec("Choose pictures"));
        let hint = dim("Click pictures to show them. Pick several and the widget rotates through them. None picked shows all.");
        hint.set_wrap(true);
        root.append(&hint);
        let bar = GBox::new(Orientation::Horizontal, 8);
        let all_btn = Button::with_label("Select all");
        let none_btn = Button::with_label("Clear");
        for b in [&all_btn, &none_btn] {
            b.add_css_class("chip");
            bar.append(b);
        }
        root.append(&bar);
        let flow = FlowBox::new();
        flow.set_selection_mode(SelectionMode::None);
        flow.set_max_children_per_line(4);
        flow.set_min_children_per_line(2);
        flow.set_row_spacing(8);
        flow.set_column_spacing(8);
        flow.set_homogeneous(true);
        flow.set_valign(Align::Start);
        root.append(&flow);
        root.append(&status);

        let page = Rc::new_cyclic(|me| PicturesPage {
            root,
            me: me.clone(),
            syncing: Cell::new(false),
            show,
            entry,
            flow,
            status,
            picked: RefCell::new(Vec::new()),
            buttons: RefCell::new(Vec::new()),
            gen: Rc::new(Cell::new(0)),
        });

        {
            let p = page.clone();
            page.show.connect_state_set(move |_, state| {
                if !p.syncing.get() {
                    let mut cfg = config::load();
                    cfg["widgets"]["items"]["picture"]["enabled"] = state.into();
                    let _ = config::save(&cfg);
                }
                glib::Propagation::Proceed
            });
        }
        {
            let p = page.clone();
            page.entry.connect_activate(move |e| {
                let mut cfg = config::load();
                cfg["widgets"]["pictures"]["dir"] = e.text().to_string().into();
                cfg["widgets"]["pictures"]["selected"] = Vec::<String>::new().into(); // names belong to the old folder
                let _ = config::save(&cfg);
                p.reload();
            });
        }
        {
            let p = page.clone();
            all_btn.connect_clicked(move |_| {
                let names: Vec<String> = p.buttons.borrow().iter().map(|(n, _, _)| n.clone()).collect();
                p.set_picked(names);
            });
        }
        {
            let p = page.clone();
            none_btn.connect_clicked(move |_| p.set_picked(Vec::new()));
        }
        page.reload();
        page
    }

    fn set_picked(&self, names: Vec<String>) {
        save_picked(&names);
        *self.picked.borrow_mut() = names;
        self.refresh_marks();
    }

    fn toggle(&self, name: &str) {
        let mut v = self.picked.borrow().clone();
        match v.iter().position(|n| n == name) {
            Some(i) => {
                v.remove(i);
            }
            None => v.push(name.to_string()),
        }
        self.set_picked(v);
    }

    fn refresh_marks(&self) {
        let picked = self.picked.borrow();
        for (name, btn, check) in self.buttons.borrow().iter() {
            let on = picked.contains(name);
            if on {
                btn.add_css_class("picked");
            } else {
                btn.remove_css_class("picked");
            }
            check.set_visible(on);
        }
        self.status.set_text(&match picked.len() {
            0 => "None picked, the widget shows every picture in the folder".to_string(),
            1 => "1 picture picked".to_string(),
            n => format!("{n} pictures picked, rotating every minute"),
        });
    }

    fn reload(&self) {
        self.gen.set(self.gen.get() + 1);
        let gen = self.gen.get();
        while let Some(c) = self.flow.first_child() {
            self.flow.remove(&c);
        }
        self.buttons.borrow_mut().clear();
        let cfg = config::load();
        *self.picked.borrow_mut() = picked_of();
        self.syncing.set(true);
        self.show.set_active(cfg["widgets"]["items"]["picture"]["enabled"].as_bool().unwrap_or(true));
        self.syncing.set(false);

        let dir = expand(&dir_text());
        let mut files: Vec<String> = std::fs::read_dir(&dir)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .filter(|p| {
                p.extension().and_then(|x| x.to_str()).map_or(false, |x| matches!(x.to_lowercase().as_str(), "jpg" | "jpeg" | "jpe" | "jfif" | "png" | "webp" | "bmp" | "gif"))
            })
            .filter_map(|p| p.file_name().map(|n| n.to_string_lossy().into_owned()))
            .collect();
        files.sort();
        files.truncate(300);
        if files.is_empty() {
            self.status.set_text(&format!("No pictures found in {}", dir.display()));
            return;
        }
        for name in files {
            let btn = Button::new();
            btn.add_css_class("pthumb");
            let ov = Overlay::new();
            let pic = Picture::new();
            pic.set_size_request(TW, TH);
            pic.set_can_shrink(false);
            pic.set_overflow(gtk4::Overflow::Hidden);
            let check = Label::new(Some("\u{2713}"));
            check.add_css_class("pcheck");
            check.set_halign(Align::End);
            check.set_valign(Align::Start);
            check.set_visible(false);
            ov.set_child(Some(&pic));
            ov.add_overlay(&check);
            btn.set_child(Some(&ov));
            let (me, n2) = (self.me.clone(), name.clone());
            btn.connect_clicked(move |_| {
                if let Some(p) = me.upgrade() {
                    p.toggle(&n2);
                }
            });
            self.flow.insert(&btn, -1);
            self.buttons.borrow_mut().push((name.clone(), btn, check));

            // decode off the UI thread, then drop the thumbnail in
            let path = dir.join(&name).to_string_lossy().into_owned();
            let gen_now = self.gen.clone();
            glib::spawn_future_local(async move {
                if let Ok(Some((bytes, w, h, stride, alpha))) = gio::spawn_blocking(move || thumb(&path)).await {
                    if gen_now.get() == gen {
                        let fmt = if alpha { gdk::MemoryFormat::R8g8b8a8 } else { gdk::MemoryFormat::R8g8b8 };
                        pic.set_paintable(Some(&gdk::MemoryTexture::new(w, h, fmt, &bytes, stride)));
                    }
                }
            });
        }
        self.refresh_marks();
    }
}

impl Page for PicturesPage {
    fn root(&self) -> &GBox {
        &self.root
    }
    fn on_show(&self) {
        self.reload();
    }
}
