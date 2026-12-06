//! A glass card that is built once, then shown/hidden instantly under the clicked bar module.
use crate::layer::{self, Edge, Keys};
use gtk4::prelude::*;
use gtk4::{gdk, glib, ApplicationWindow, Box as GBox, EventControllerKey, Orientation};
use std::{cell::{Cell, RefCell}, rc::Rc, time::{Duration, Instant}};

const TOP_MARGIN: i32 = 12; // gap between top of screen and popup (just under the bar pills)
const EDGE: i32 = 8; // minimum distance from the screen edges

pub struct Opts {
    pub width: i32,
    pub centered: bool,
    pub autohide: bool,
    pub top: i32,
}

impl Default for Opts {
    fn default() -> Self {
        Opts { width: 360, centered: false, autohide: true, top: TOP_MARGIN }
    }
}

pub struct Popup {
    pub win: ApplicationWindow,
    pub root: GBox,
    opts: Opts,
    hidden_at: Cell<Option<Instant>>,
    always_on: Cell<bool>,
    middle: Cell<bool>,
    was_active: Cell<bool>,
    on_show: RefCell<Option<Box<dyn Fn()>>>,
    on_hide: RefCell<Option<Box<dyn Fn()>>>,
}

pub fn screen_width() -> i32 {
    gdk::Display::default()
        .and_then(|d| d.monitors().item(0))
        .and_then(|m| m.downcast::<gdk::Monitor>().ok())
        .map(|m| m.geometry().width())
        .unwrap_or(1920)
}

impl Popup {
    pub fn new(app: &gtk4::Application, opts: Opts) -> Rc<Self> {
        let win = ApplicationWindow::builder().application(app).build();
        win.add_css_class("glass");
        layer::init(&win, "glass-popup");
        layer::anchor(&win, Edge::Top, true);
        layer::anchor(&win, Edge::Left, true);
        layer::margin(&win, Edge::Top, TOP_MARGIN);
        layer::margin(&win, Edge::Left, 100);
        layer::keys(&win, Keys::OnDemand);

        let root = GBox::new(Orientation::Vertical, 6);
        root.add_css_class("pad");
        root.set_size_request(opts.width, -1);
        win.set_child(Some(&root));

        let p = Rc::new(Popup {
            win,
            root,
            opts,
            hidden_at: Cell::new(None),
            always_on: Cell::new(false),
            middle: Cell::new(false),
            was_active: Cell::new(false),
            on_show: RefCell::new(None),
            on_hide: RefCell::new(None),
        });

        let keys = EventControllerKey::new();
        let q = p.clone();
        keys.connect_key_pressed(move |_, k, _, _| {
            if k == gdk::Key::Escape {
                q.hide();
            }
            glib::Propagation::Proceed
        });
        p.win.add_controller(keys);

        let q = p.clone();
        p.win.connect_is_active_notify(move |w| {
            if w.is_active() {
                q.was_active.set(true);
            } else if q.opts.autohide && q.was_active.get() && w.is_visible() {
                q.hide();
            }
        });
        let q = p.clone();
        p.win.connect_close_request(move |_| {
            q.hide();
            glib::Propagation::Stop
        });
        p
    }

    pub fn set_on_show(&self, f: impl Fn() + 'static) {
        *self.on_show.borrow_mut() = Some(Box::new(f));
    }

    pub fn set_on_hide(&self, f: impl Fn() + 'static) {
        *self.on_hide.borrow_mut() = Some(Box::new(f));
    }

    /// An always-on popup ignores toggles while visible and is skipped by hide-all.
    pub fn set_always_on(&self, on: bool) {
        self.always_on.set(on);
    }

    pub fn always_on(&self) -> bool {
        self.always_on.get()
    }

    pub fn visible(&self) -> bool {
        self.win.is_visible()
    }

    /// Sit in the exact middle of the screen (no anchors = layer-shell centres the window).
    pub fn center_on_screen(&self) {
        self.middle.set(true);
        layer::anchor(&self.win, Edge::Top, false);
        layer::anchor(&self.win, Edge::Left, false);
    }

    fn place(&self, x: i32) {
        if self.middle.get() {
            return;
        }
        let sw = screen_width();
        let w = self.opts.width;
        let left = if self.opts.centered {
            (sw - w) / 2
        } else {
            (x - w / 2).min(sw - w - EDGE).max(EDGE)
        };
        layer::margin(&self.win, Edge::Left, left);
        layer::margin(&self.win, Edge::Top, self.opts.top);
    }

    pub fn show(&self, x: i32) {
        self.place(x);
        self.was_active.set(false);
        self.win.present();
        if let Some(f) = self.on_show.borrow().as_ref() {
            f();
        }
    }

    pub fn hide(&self) {
        if let Some(f) = self.on_hide.borrow().as_ref() {
            f();
        }
        self.hidden_at.set(Some(Instant::now()));
        self.was_active.set(false);
        self.win.set_visible(false);
    }

    pub fn toggle(&self, x: i32) {
        if self.always_on.get() && self.visible() {
            return;
        }
        if self.visible() {
            self.hide();
            return;
        }
        // clicking the bar steals focus first (which hides us); don't pop straight back up
        if self.hidden_at.get().map_or(false, |t| t.elapsed() < Duration::from_millis(300)) {
            return;
        }
        self.show(x);
    }
}
