//! Layer-shell helpers; without the feature the popups are plain windows (for compile checks).
use gtk4::ApplicationWindow;

#[derive(Clone, Copy)]
pub enum Edge { Top, Left, Bottom }
#[derive(Clone, Copy)]
pub enum Keys { None, OnDemand }

#[cfg(feature = "layer-shell")]
mod imp {
    use super::*;
    use gtk4_layer_shell as ls;
    use gtk4_layer_shell::LayerShell;

    fn e(x: Edge) -> ls::Edge {
        match x { Edge::Top => ls::Edge::Top, Edge::Left => ls::Edge::Left, Edge::Bottom => ls::Edge::Bottom }
    }
    pub fn init(win: &ApplicationWindow, ns: &str) {
        win.init_layer_shell();
        win.set_namespace(ns);
        win.set_layer(ls::Layer::Top);
    }
    pub fn anchor(win: &ApplicationWindow, edge: Edge, on: bool) { win.set_anchor(e(edge), on); }
    pub fn margin(win: &ApplicationWindow, edge: Edge, m: i32) { win.set_margin(e(edge), m); }
    pub fn keys(win: &ApplicationWindow, k: Keys) {
        win.set_keyboard_mode(match k { Keys::None => ls::KeyboardMode::None, Keys::OnDemand => ls::KeyboardMode::OnDemand });
    }
}

#[cfg(not(feature = "layer-shell"))]
mod imp {
    use super::*;
    pub fn init(_: &ApplicationWindow, _: &str) {}
    pub fn anchor(_: &ApplicationWindow, _: Edge, _: bool) {}
    pub fn margin(_: &ApplicationWindow, _: Edge, _: i32) {}
    pub fn keys(_: &ApplicationWindow, _: Keys) {}
}

pub use imp::{anchor, init, keys, margin};
