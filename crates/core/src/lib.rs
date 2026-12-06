//! Shared pieces for the Glasswing Rust shell: accent colour, config, Hyprland IPC.
pub mod accent;
pub mod config;
pub mod hypr;

/// The glass stylesheet (same file content the Python popouts use).
pub const GLASS_CSS: &str = include_str!("glass.css");

pub fn home() -> std::path::PathBuf {
    std::env::var_os("HOME").map(Into::into).unwrap_or_default()
}
pub mod proc;
