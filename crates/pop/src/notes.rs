//! Notes: keyboard-driven, Apple-Notes-widget look (port of pop_notes.py, redesigned).
//! List view: ↑↓ select, Enter open, Ctrl+N new, Ctrl+D delete (twice), Esc close.
//! Editor view: Esc back, Ctrl+N new, Ctrl+D delete (twice), Ctrl+Shift+C copy.
use crate::notes_logic::{self as nl, Note};
use crate::popup::{Opts, Popup};
use crate::ui::*;
use gtk4::prelude::*;
use gtk4::{gdk, glib, pango, Align, Box as GBox, Button, EventControllerKey, Label, Orientation, Overflow, Overlay,
           PolicyType, ScrolledWindow, Separator, Stack, TextView, WrapMode};
use std::{cell::{Cell, RefCell}, rc::Rc, time::Duration};

const LIST_HINT: &str = "↑↓ Select   ⏎ Open   ⌃N New   ⌃D Delete   Esc Close";
const EDIT_HINT: &str = "Esc Back   ⌃N New   ⌃D Delete   ⌃⇧C Copy";
const DELETE_CONFIRM_MS: u64 = 3000;

// ---------------------------------------------------------------- text helpers (pure, tested)
fn day_label(diff: i64, weekday: &str, time: &str, date: &str) -> String {
    match diff {
        i64::MIN..=0 => time.to_string(),
        1 => "Yesterday".into(),
        2..=6 => weekday.to_string(),
        _ => date.to_string(),
    }
}

/// Preview text: everything after the title line ("No additional text" if there is none).
fn snippet(title: &str, text: &str) -> String {
    let text = text.trim();
    let first = text.lines().next().unwrap_or("");
    let first_as_title: String = first.chars().take(40).collect();
    let body = if first_as_title.trim() == title.trim() { text.split_once('\n').map_or("", |(_, r)| r) } else { text };
    let one = body.split_whitespace().collect::<Vec<_>>().join(" ");
    if one.is_empty() {
        "No additional text".into()
    } else if one.chars().count() > 70 {
        one.chars().take(69).collect::<String>() + "…"
    } else {
        one
    }
}

fn when(ts: i64) -> String {
    let (Ok(now), Ok(then)) = (glib::DateTime::now_local(), glib::DateTime::from_unix_local(ts)) else { return String::new() };
    let day_start = |d: &glib::DateTime| {
        glib::DateTime::from_local(d.year(), d.month(), d.day_of_month(), 0, 0, 0.0).map(|x| x.to_unix()).unwrap_or(0)
    };
    let diff = (day_start(&now) - day_start(&then) + 43200).div_euclid(86400);
    let fmt = |f: &str| then.format(f).map(|s| s.to_string()).unwrap_or_default();
    day_label(diff, &fmt("%A"), &fmt("%H:%M"), &fmt("%d/%m/%Y"))
}

// ---------------------------------------------------------------- ui
struct Ui {
    notes: RefCell<Vec<Note>>,
    cur: Cell<usize>, // real index of the selected / open note
    editing: Cell<bool>,
    loading: Cell<bool>,
    autosave: Cell<Option<glib::SourceId>>,
    pending: Cell<bool>,
    pending_timer: Cell<Option<glib::SourceId>>,
    stack: Stack,
    title: Label,
    count: Label,
    hint: Label,
    list: GBox,
    list_scroll: ScrolledWindow,
    rows: RefCell<Vec<(usize, Button)>>,
    view: TextView,
    placeholder: Label,
}

impl Ui {
    fn order(&self) -> Vec<usize> {
        let notes = self.notes.borrow();
        let mut idx: Vec<usize> = (0..notes.len()).collect();
        idx.sort_by_key(|&i| std::cmp::Reverse(notes[i].updated)); // newest edit first (stable)
        idx
    }

    fn text(&self) -> String {
        let b = self.view.buffer();
        b.text(&b.start_iter(), &b.end_iter(), true).to_string()
    }

    fn save(&self) {
        let _ = nl::save_notes(&self.notes.borrow());
    }

    fn reset_hint(&self) {
        self.hint.remove_css_class("warn");
        self.hint.set_text(if self.editing.get() { EDIT_HINT } else { LIST_HINT });
    }

    // ---------------------------------------------------------------- list view
    fn render_list(self: &Rc<Self>) {
        clear(&self.list);
        let order = self.order();
        let mut rows = Vec::new();
        {
            let notes = self.notes.borrow();
            for (pos, &idx) in order.iter().enumerate() {
                if pos > 0 {
                    let s = Separator::new(Orientation::Horizontal);
                    s.add_css_class("nsep");
                    self.list.append(&s);
                }
                let n = &notes[idx];
                let btn = Button::new();
                btn.add_css_class("nrow");
                if idx == self.cur.get() {
                    btn.add_css_class("current");
                }
                let col = GBox::new(Orientation::Vertical, 2);
                let t = label(&nl::title_of(n), Some("ntitle"), 0.0, false);
                t.set_ellipsize(pango::EllipsizeMode::End);
                col.append(&t);
                let line = GBox::new(Orientation::Horizontal, 8);
                line.append(&label(&when(n.updated), Some("ndate"), 0.0, false));
                let snip = label(&snippet(&n.title, &n.text), Some("nsnip"), 0.0, true);
                snip.set_ellipsize(pango::EllipsizeMode::End);
                line.append(&snip);
                col.append(&line);
                btn.set_child(Some(&col));
                let ui = self.clone();
                btn.connect_clicked(move |_| ui.open_note(idx));
                self.list.append(&btn);
                rows.push((idx, btn));
            }
        }
        let n = order.len();
        self.count.set_text(&format!("{n} note{}", if n == 1 { "" } else { "s" }));
        *self.rows.borrow_mut() = rows;
        // make the window grow to fit the notes (about 57px a row)
        self.list_scroll.set_min_content_height((n as i32 * 57).clamp(114, 380));
    }

    fn focus_cur(self: &Rc<Self>) {
        let ui = self.clone();
        glib::idle_add_local_once(move || {
            let cur = ui.cur.get();
            if let Some((_, b)) = ui.rows.borrow().iter().find(|(i, _)| *i == cur) {
                b.grab_focus();
            }
        });
    }

    fn show_list(self: &Rc<Self>) {
        self.flush_autosave();
        self.cancel_pending(false);
        self.editing.set(false);
        self.stack.set_visible_child_name("list");
        self.title.set_text("Notes");
        self.reset_hint();
        self.render_list();
        self.focus_cur();
    }

    fn move_sel(self: &Rc<Self>, delta: i32) {
        let order = self.order();
        let pos = order.iter().position(|&i| i == self.cur.get()).unwrap_or(0) as i32;
        let new = (pos + delta).clamp(0, order.len() as i32 - 1) as usize;
        self.cancel_pending(false);
        self.cur.set(order[new]);
        for (i, b) in self.rows.borrow().iter() {
            if *i == order[new] {
                b.add_css_class("current");
            } else {
                b.remove_css_class("current");
            }
        }
        self.focus_cur();
    }

    // ---------------------------------------------------------------- editor view
    fn open_note(self: &Rc<Self>, idx: usize) {
        let Some((text, title)) = self.notes.borrow().get(idx).map(|n| (n.text.clone(), nl::title_of(n))) else { return };
        self.cancel_pending(false);
        self.cur.set(idx);
        self.editing.set(true);
        self.loading.set(true);
        self.view.buffer().set_text(&text);
        self.loading.set(false);
        self.placeholder.set_visible(text.trim().is_empty());
        self.title.set_text(&title);
        self.update_counts();
        self.stack.set_visible_child_name("edit");
        self.reset_hint();
        let v = self.view.clone();
        glib::idle_add_local_once(move || {
            v.grab_focus();
        });
    }

    fn new_note(self: &Rc<Self>) {
        self.flush_autosave();
        let notes = std::mem::take(&mut *self.notes.borrow_mut());
        let (notes, idx) = nl::add_note(notes, "New note", "");
        *self.notes.borrow_mut() = notes;
        self.save();
        self.open_note(idx);
    }

    fn update_counts(&self) {
        let (w, c) = nl::counts(&self.text());
        self.count.set_text(&format!("{w} words · {c} chars"));
    }

    fn on_text_changed(self: &Rc<Self>) {
        self.placeholder.set_visible(self.text().trim().is_empty());
        if self.loading.get() {
            return;
        }
        self.update_counts();
        if let Some(id) = self.autosave.take() {
            id.remove();
        }
        let ui = self.clone();
        self.autosave.set(Some(glib::timeout_add_local_once(Duration::from_millis(nl::AUTOSAVE_MS), move || {
            ui.autosave.set(None);
            ui.save_current();
        })));
    }

    fn flush_autosave(self: &Rc<Self>) {
        if let Some(id) = self.autosave.take() {
            id.remove();
            self.save_current();
        }
    }

    fn save_current(self: &Rc<Self>) {
        let text = self.text();
        let idx = self.cur.get();
        let Some(old) = self.notes.borrow().get(idx).map(|n| n.title.trim().to_string()) else { return };
        let mut title = if old.is_empty() { "Untitled".to_string() } else { old };
        // still the default title and there is content: use the first line
        if title == "New note" && !text.trim().is_empty() {
            let first: String = text.trim().lines().next().unwrap_or("").chars().take(40).collect();
            title = if first.is_empty() { "Untitled".into() } else { first };
        }
        let notes = std::mem::take(&mut *self.notes.borrow_mut());
        let notes = nl::update_note(notes, idx, Some(&title), Some(&text));
        let shown = notes.get(idx).map(nl::title_of).unwrap_or_default();
        *self.notes.borrow_mut() = notes;
        self.save();
        if self.editing.get() {
            self.title.set_text(&shown);
        }
    }

    fn copy(&self) {
        let text = self.text();
        if !text.is_empty() {
            self.view.clipboard().set_text(&text);
            self.hint.set_text("Copied to clipboard");
            let ui_hint = self.hint.clone();
            glib::timeout_add_local_once(Duration::from_millis(1400), move || ui_hint.set_text(EDIT_HINT));
        }
    }

    // ---------------------------------------------------------------- delete (press twice)
    fn delete_pressed(self: &Rc<Self>) {
        if self.notes.borrow().len() <= 1 {
            self.hint.add_css_class("warn");
            self.hint.set_text("That's your only note, so it can't be deleted");
            return;
        }
        if self.pending.get() {
            self.cancel_pending(false);
            self.delete_cur();
            return;
        }
        self.pending.set(true);
        self.hint.add_css_class("warn");
        self.hint.set_text("Press ⌃D again to delete this note");
        if let Some((_, b)) = self.rows.borrow().iter().find(|(i, _)| *i == self.cur.get()) {
            b.add_css_class("pending");
        }
        let ui = self.clone();
        self.pending_timer.set(Some(glib::timeout_add_local_once(Duration::from_millis(DELETE_CONFIRM_MS), move || {
            ui.pending_timer.set(None);
            ui.cancel_pending(true);
        })));
    }

    fn cancel_pending(&self, from_timer: bool) {
        if let Some(id) = self.pending_timer.take() {
            if !from_timer {
                id.remove();
            }
        }
        if self.pending.replace(false) {
            for (_, b) in self.rows.borrow().iter() {
                b.remove_css_class("pending");
            }
            self.reset_hint();
        }
    }

    fn delete_cur(self: &Rc<Self>) {
        if let Some(id) = self.autosave.take() {
            id.remove(); // the note is going away; don't save its text
        }
        let idx = self.cur.get();
        let notes = std::mem::take(&mut *self.notes.borrow_mut());
        let notes = nl::delete_note(notes, idx);
        let len = notes.len();
        *self.notes.borrow_mut() = notes;
        self.cur.set(idx.min(len - 1));
        self.save();
        self.show_list();
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts { width: 440, centered: true, autohide: false, top: 120 });
    p.root.remove_css_class("pad");
    p.root.add_css_class("nroot");
    p.root.set_spacing(0);
    p.root.set_overflow(Overflow::Hidden);

    // yellow header band
    let head = GBox::new(Orientation::Horizontal, 10);
    head.add_css_class("nhead");
    head.append(&label("󰎞", Some("nicon"), 0.5, false));
    let title = label("Notes", None, 0.0, true);
    title.set_ellipsize(pango::EllipsizeMode::End);
    let count = label("", Some("ncount"), 1.0, false);
    head.append(&title);
    head.append(&count);
    p.root.append(&head);

    let list = GBox::new(Orientation::Vertical, 0);
    let list_scroll = ScrolledWindow::new();
    list_scroll.set_policy(PolicyType::Never, PolicyType::Automatic);
    list_scroll.set_propagate_natural_height(true);
    list_scroll.set_max_content_height(380);
    list_scroll.set_child(Some(&list));
    let list_scroll_ref = list_scroll.clone();

    let view = TextView::new();
    view.set_wrap_mode(WrapMode::WordChar);
    view.set_monospace(false);
    view.add_css_class("notes-textview");
    let placeholder = label("Start typing…", Some("notes-placeholder"), 0.0, false);
    placeholder.set_halign(Align::Start);
    placeholder.set_valign(Align::Start);
    placeholder.set_margin_start(14);
    placeholder.set_margin_top(14);
    placeholder.set_can_target(false);
    let overlay = Overlay::new();
    overlay.set_child(Some(&view));
    overlay.add_overlay(&placeholder);
    let edit_scroll = ScrolledWindow::new();
    edit_scroll.set_policy(PolicyType::Never, PolicyType::Automatic);
    edit_scroll.set_propagate_natural_height(true);
    edit_scroll.set_min_content_height(220);
    edit_scroll.set_max_content_height(340);
    edit_scroll.add_css_class("notes-scrolled");
    edit_scroll.set_child(Some(&overlay));

    let stack = Stack::new();
    stack.set_vhomogeneous(false);
    stack.add_named(&list_scroll, Some("list"));
    stack.add_named(&edit_scroll, Some("edit"));
    let body = GBox::new(Orientation::Vertical, 0);
    body.add_css_class("nbody");
    body.append(&stack);
    p.root.append(&body);

    let hint = label(LIST_HINT, Some("nhint"), 0.5, true);
    let foot = GBox::new(Orientation::Horizontal, 0);
    foot.add_css_class("nfoot");
    foot.append(&hint);
    p.root.append(&foot);

    let ui = Rc::new(Ui {
        notes: RefCell::new(nl::load_notes()),
        cur: Cell::new(0),
        editing: Cell::new(false),
        loading: Cell::new(false),
        autosave: Cell::new(None),
        pending: Cell::new(false),
        pending_timer: Cell::new(None),
        stack,
        title,
        count,
        hint,
        list,
        list_scroll: list_scroll_ref,
        rows: RefCell::default(),
        view,
        placeholder,
    });

    let u = ui.clone();
    ui.view.buffer().connect_changed(move |_| u.on_text_changed());

    // keyboard first: runs before the popup's own Esc-closes handler
    let keys = EventControllerKey::new();
    keys.set_propagation_phase(gtk4::PropagationPhase::Capture);
    let u = ui.clone();
    keys.connect_key_pressed(move |_, key, _, mods| {
        let ctrl = mods.contains(gdk::ModifierType::CONTROL_MASK);
        let shift = mods.contains(gdk::ModifierType::SHIFT_MASK);
        let letter = |a: gdk::Key, b: gdk::Key| key == a || key == b;
        if ctrl && letter(gdk::Key::n, gdk::Key::N) {
            u.new_note();
        } else if ctrl && letter(gdk::Key::d, gdk::Key::D) {
            u.delete_pressed();
        } else if u.editing.get() {
            if key == gdk::Key::Escape {
                u.show_list();
            } else if ctrl && shift && letter(gdk::Key::c, gdk::Key::C) {
                u.copy();
            } else {
                return glib::Propagation::Proceed;
            }
        } else if key == gdk::Key::Down {
            u.move_sel(1);
        } else if key == gdk::Key::Up {
            u.move_sel(-1);
        } else if key == gdk::Key::Return || key == gdk::Key::KP_Enter {
            u.open_note(u.cur.get());
        } else {
            return glib::Propagation::Proceed; // Esc in the list closes the popup
        }
        glib::Propagation::Stop
    });
    p.win.add_controller(keys);

    let u = ui.clone();
    p.set_on_show(move || {
        let first = u.order().first().copied().unwrap_or(0);
        u.cur.set(first);
        u.show_list();
    });
    let u = ui.clone();
    p.set_on_hide(move || {
        u.flush_autosave();
        u.cancel_pending(false);
    });
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn date_labels() {
        assert_eq!(day_label(0, "Monday", "14:05", "01/12/2026"), "14:05");
        assert_eq!(day_label(1, "Monday", "14:05", "01/12/2026"), "Yesterday");
        assert_eq!(day_label(4, "Friday", "14:05", "01/12/2026"), "Friday");
        assert_eq!(day_label(30, "Friday", "14:05", "01/11/2026"), "01/11/2026");
    }

    #[test]
    fn previews() {
        assert_eq!(snippet("Shopping", "Shopping\nmilk  and\n eggs"), "milk and eggs");
        assert_eq!(snippet("Shopping", "Shopping"), "No additional text");
        assert_eq!(snippet("Note 1", "just some words\nmore"), "just some words more");
        assert_eq!(snippet("T", &format!("T\n{}", "x".repeat(100))).chars().count(), 70);
    }
}
