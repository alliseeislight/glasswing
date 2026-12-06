//! Persistent text-clipboard history (text copied while Lucent is running).

use anyhow::{Context, Result};
use std::fs;
use std::sync::{Arc, Mutex};

const MAX_ENTRIES: usize = 100;

#[derive(Clone)]
pub struct ClipboardHistory {
    entries: Arc<Mutex<Vec<String>>>,
    path: std::path::PathBuf,
}

impl ClipboardHistory {
    pub fn load() -> Self {
        let path = crate::paths::data_dir().join("clipboard.json");
        let entries = fs::read_to_string(&path)
            .ok()
            .and_then(|s| serde_json::from_str::<Vec<String>>(&s).ok())
            .unwrap_or_default();
        Self { entries: Arc::new(Mutex::new(entries)), path }
    }

    /// Returns true if the text was new.
    pub fn remember(&self, text: &str) -> bool {
        let text = text.trim().to_string();
        if text.is_empty() || text.len() > 20_000 {
            return false;
        }
        let mut entries = self.entries.lock().unwrap();
        if entries.first().is_some_and(|first| first == &text) {
            return false;
        }
        entries.retain(|e| e != &text);
        entries.insert(0, text);
        entries.truncate(MAX_ENTRIES);
        let _ = fs::write(&self.path, serde_json::to_string(&*entries).unwrap_or_default());
        true
    }

    pub fn entries(&self) -> Vec<String> {
        self.entries.lock().unwrap().clone()
    }

    /// Read the current clipboard text asynchronously (must be called from the main thread).
    pub fn read_current(callback: impl FnOnce(Option<String>) + 'static) {
        use gtk4::prelude::*;
        let Some(display) = gtk4::gdk::Display::default() else {
            callback(None);
            return;
        };
        display.clipboard().read_text_async(
            None::<&gio::Cancellable>,
            move |result| callback(result.ok().flatten().map(|s| s.to_string())),
        );
    }
}

pub fn copy(text: &str) -> Result<()> {
    use gtk4::prelude::*;
    let display = gtk4::gdk::Display::default().context("no display available")?;
    display.clipboard().set_text(text);
    Ok(())
}
