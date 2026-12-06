//! Thin wrapper so the dock still builds (as a plain window) without gtk4-layer-shell.
use gtk4::ApplicationWindow;

/// Which screen edge the dock sits on.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Pos {
    Bottom,
    Left,
    Right,
}

impl Pos {
    pub fn parse(s: &str) -> Pos {
        match s.trim().to_lowercase().as_str() {
            "left" => Pos::Left,
            "right" => Pos::Right,
            _ => Pos::Bottom,
        }
    }
    pub fn vertical(self) -> bool {
        self != Pos::Bottom
    }
}

#[cfg(feature = "layer-shell")]
mod imp {
    use super::*;
    use gtk4_layer_shell::{Edge, KeyboardMode, Layer, LayerShell};

    fn edge(p: Pos) -> Edge {
        match p {
            Pos::Bottom => Edge::Bottom,
            Pos::Left => Edge::Left,
            Pos::Right => Edge::Right,
        }
    }
    pub fn init(win: &ApplicationWindow) {
        win.init_layer_shell();
        win.set_namespace("glass-dock");
        win.set_layer(Layer::Top);
        win.set_keyboard_mode(KeyboardMode::None);
    }
    /// Anchor to one edge only (centred along it) and clear the margins of the others.
    pub fn anchor(win: &ApplicationWindow, pos: Pos) {
        for p in [Pos::Bottom, Pos::Left, Pos::Right] {
            win.set_anchor(edge(p), p == pos);
            if p != pos {
                win.set_margin(edge(p), 0);
            }
        }
    }
    pub fn margin(win: &ApplicationWindow, pos: Pos) -> i32 {
        win.margin(edge(pos))
    }
    pub fn set_margin(win: &ApplicationWindow, pos: Pos, m: i32) {
        win.set_margin(edge(pos), m);
    }
}

#[cfg(not(feature = "layer-shell"))]
mod imp {
    use super::*;
    use std::sync::atomic::{AtomicI32, Ordering};
    static M: AtomicI32 = AtomicI32::new(0);
    pub fn init(_: &ApplicationWindow) {}
    pub fn anchor(_: &ApplicationWindow, _: Pos) {}
    pub fn margin(_: &ApplicationWindow, _: Pos) -> i32 { M.load(Ordering::Relaxed) }
    pub fn set_margin(_: &ApplicationWindow, _: Pos, m: i32) { M.store(m, Ordering::Relaxed); }
}

pub use imp::{anchor, init, margin, set_margin};
