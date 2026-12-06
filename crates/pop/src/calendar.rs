use crate::popup::{Opts, Popup};
use crate::ui::*;
use gtk4::prelude::*;
use gtk4::{gdk, glib, Align, Box as GBox, Button, EventControllerKey, Grid, Label, Orientation};
use std::{cell::Cell, rc::Rc};

const MONTHS: [&str; 12] = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December",
];
const DAYS: &str = "SMTWTFS";

fn today() -> (i32, i32, i32) {
    glib::DateTime::now_local().map(|n| (n.year(), n.month(), n.day_of_month())).unwrap_or((1970, 1, 1))
}

fn days_in(y: i32, m: i32) -> i32 {
    match m {
        2 if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    }
}

/// 0 = Sunday .. 6 = Saturday for the 1st of the month.
fn first_dow(y: i32, m: i32) -> i32 {
    glib::DateTime::from_local(y, m, 1, 0, 0, 0.0).map(|d| d.day_of_week() % 7).unwrap_or(0)
}

struct Ui {
    y: Cell<i32>,
    m: Cell<i32>,
    month: Label,
    year: Label,
    grid: Grid,
}

impl Ui {
    fn shift(&self, delta: i32) {
        let m = self.m.get() + delta;
        self.y.set(self.y.get() + (m - 1).div_euclid(12));
        self.m.set((m - 1).rem_euclid(12) + 1);
        self.render();
    }

    fn go_today(&self) {
        let (y, m, _) = today();
        self.y.set(y);
        self.m.set(m);
        self.render();
    }

    fn render(&self) {
        let (y, m) = (self.y.get(), self.m.get());
        self.month.set_text(MONTHS[(m - 1) as usize]);
        self.year.set_text(&y.to_string());
        while let Some(c) = self.grid.first_child() {
            self.grid.remove(&c);
        }
        for (i, d) in DAYS.chars().enumerate() {
            self.grid.attach(&label(&d.to_string(), Some("wk"), 0.5, false), i as i32, 0, 1, 1);
        }
        let t = today();
        let (lead, dim) = (first_dow(y, m), days_in(y, m));
        let (py, pm) = if m == 1 { (y - 1, 12) } else { (y, m - 1) };
        let (ny, nm) = if m == 12 { (y + 1, 1) } else { (y, m + 1) };
        let total = (lead + dim + 6) / 7 * 7;
        for idx in 0..total {
            let off = idx - lead + 1;
            let ((yy, mm, dd), other) = if off < 1 {
                ((py, pm, days_in(py, pm) + off), true)
            } else if off > dim {
                ((ny, nm, off - dim), true)
            } else {
                ((y, m, off), false)
            };
            let lab = label(&dd.to_string(), Some("day"), 0.5, false);
            lab.set_halign(Align::Center);
            if other {
                lab.add_css_class("dim");
            }
            if (yy, mm, dd) == t {
                lab.add_css_class("today");
            }
            self.grid.attach(&lab, idx % 7, 1 + idx / 7, 1, 1);
        }
    }
}

pub fn build(app: &gtk4::Application) -> Rc<Popup> {
    let p = Popup::new(app, Opts { width: 340, ..Opts::default() });
    let (y, m, _) = today();

    let head = GBox::new(Orientation::Horizontal, 4);
    let prev = Button::with_label("󰅁");
    prev.add_css_class("nav");
    let next = Button::with_label("󰅂");
    next.add_css_class("nav");
    let month = label("", Some("month"), 0.0, false);
    let year = label("", Some("year"), 0.0, false);
    let title = GBox::new(Orientation::Horizontal, 8);
    title.append(&month);
    title.append(&year);
    let tbtn = Button::new();
    tbtn.add_css_class("nav");
    tbtn.set_child(Some(&title));
    tbtn.set_hexpand(true);
    head.append(&tbtn);
    head.append(&prev);
    head.append(&next);
    p.root.append(&head);

    let grid = Grid::new();
    grid.set_column_homogeneous(true);
    grid.set_row_spacing(4);
    grid.set_column_spacing(2);
    p.root.append(&grid);

    let ui = Rc::new(Ui { y: Cell::new(y), m: Cell::new(m), month, year, grid });
    let u = ui.clone();
    prev.connect_clicked(move |_| u.shift(-1));
    let u = ui.clone();
    next.connect_clicked(move |_| u.shift(1));
    let u = ui.clone();
    tbtn.connect_clicked(move |_| u.go_today());

    let keys = EventControllerKey::new();
    let u = ui.clone();
    keys.connect_key_pressed(move |_, k, _, _| {
        if k == gdk::Key::Left {
            u.shift(-1);
        } else if k == gdk::Key::Right {
            u.shift(1);
        } else if k == gdk::Key::Home {
            u.go_today();
        } else {
            return glib::Propagation::Proceed;
        }
        glib::Propagation::Stop
    });
    p.win.add_controller(keys);

    ui.render();
    p.set_on_show(move || ui.go_today());
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn month_lengths() {
        assert_eq!(days_in(2024, 2), 29);
        assert_eq!(days_in(2026, 2), 28);
        assert_eq!(days_in(1900, 2), 28);
        assert_eq!(days_in(2000, 2), 29);
        assert_eq!(days_in(2026, 11), 30);
    }

    #[test]
    fn first_weekday() {
        // 1 Nov 2026 is a Sunday, 1 Dec 2026 a Tuesday
        assert_eq!(first_dow(2026, 11), 0);
        assert_eq!(first_dow(2026, 12), 2);
    }
}
