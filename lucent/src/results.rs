//! Result metadata and the actions a result can perform.

use crate::config::{Config, split_command};
use crate::util::{display_path, spawn_detached};
use gio::prelude::FileExt;
use anyhow::Result;
use std::path::PathBuf;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    App,
    Command,
    File,
    Directory,
    History,
    Calculator,
    Clipboard,
    Snippet,
    Web,
    System,
}

impl Kind {
    pub fn css_class(self) -> &'static str {
        match self {
            Kind::App => "kind-app",
            Kind::Command => "kind-command",
            Kind::File => "kind-file",
            Kind::Directory => "kind-directory",
            Kind::History => "kind-history",
            Kind::Calculator => "kind-calculator",
            Kind::Clipboard => "kind-clipboard",
            Kind::Snippet => "kind-snippet",
            Kind::Web => "kind-web",
            Kind::System => "kind-system",
        }
    }
}

#[derive(Debug, Clone)]
pub enum Action {
    Command { command: String, terminal: bool },
    OpenPath { path: PathBuf },
    Reveal { path: PathBuf },
    Copy { text: String },
    OpenUrl { url: String },
    WebSearch { query: String },
    System { command: String },
    /// A decorative row with no associated action.
    None,
}

#[derive(Debug, Clone)]
pub struct ResultItem {
    pub title: String,
    pub subtitle: String,
    pub glyph: String,
    pub kind: Kind,
    pub score: i64,
    pub action: Action,
    pub alternate: Option<Action>,
    /// Optional freedesktop themed icon name (apps).
    pub icon_name: Option<String>,
    /// Matched character indices for bold highlighting.
    pub positions: Vec<usize>,
    /// Descriptor shown on the right edge of the row (e.g. `↵ open`).
    pub hint: &'static str,
}

impl ResultItem {
    pub fn new(title: impl Into<String>, subtitle: impl Into<String>, glyph: impl Into<String>, kind: Kind, score: i64, action: Action) -> Self {
        Self {
            title: title.into(),
            subtitle: subtitle.into(),
            glyph: glyph.into(),
            kind,
            score,
            action,
            alternate: None,
            icon_name: None,
            positions: Vec::new(),
            hint: "↵",
        }
    }

    pub fn with_alternate(mut self, alternate: Action, hint: &'static str) -> Self {
        self.alternate = Some(alternate);
        self.hint = hint;
        self
    }

    pub fn with_icon(mut self, icon: impl Into<String>) -> Self {
        self.icon_name = Some(icon.into());
        self
    }

    pub fn with_positions(mut self, positions: Vec<usize>) -> Self {
        self.positions = positions;
        self
    }
}

/// Execute an action. Called on the GTK main thread.
pub fn execute(action: &Action, config: &Config) -> Result<()> {
    match action {
        Action::Command { command, terminal } => {
            if *terminal {
                let mut argv = config.terminal_command();
                let mut expanded = Vec::with_capacity(argv.len());
                let quoted = shell_quote(command);
                let mut substituted = false;
                for arg in argv.drain(..) {
                    if arg.contains("{}") {
                        expanded.push(arg.replace("{}", &quoted));
                        substituted = true;
                    } else {
                        expanded.push(arg);
                    }
                }
                if !substituted {
                    expanded.push(quoted);
                }
                spawn_detached(&expanded)?;
            } else {
                spawn_detached(&["sh".into(), "-c".into(), command.clone()])?;
            }
        }
        Action::OpenPath { path } => {
            let uri = gio::File::for_path(path).uri();
            gio::AppInfo::launch_default_for_uri(&uri, None::<&gio::AppLaunchContext>)?;
        }
        Action::Reveal { path } => {
            let parent = path.parent().unwrap_or(path);
            let uri = gio::File::for_path(parent).uri();
            gio::AppInfo::launch_default_for_uri(&uri, None::<&gio::AppLaunchContext>)?;
        }
        Action::Copy { text } => {
            crate::clipboard::copy(text)?;
        }
        Action::OpenUrl { url } => {
            let browser = split_command(&config.web.browser);
            crate::util::open_uri(url, &browser)?;
        }
        Action::WebSearch { query } => {
            let url = config
                .web
                .engine_url
                .replace("{q}", &urlencoding::encode(query));
            let browser = split_command(&config.web.browser);
            crate::util::open_uri(&url, &browser)?;
        }
        Action::System { command } => {
            let argv = split_command(command);
            spawn_detached(&argv)?;
        }
        Action::None => {}
    }
    Ok(())
}

fn shell_quote(text: &str) -> String {
    format!("'{}'", text.replace('\'', "'\\''"))
}

pub fn glyph_for_path(path: &PathBuf) -> &'static str {
    if path.is_dir() {
        "📁"
    } else {
        match path.extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase().as_str() {
            "rs" | "py" | "js" | "ts" | "go" | "c" | "h" | "sh" | "lua" | "html" | "css" => "⌘",
            "png" | "jpg" | "jpeg" | "gif" | "webp" | "svg" => "🖼",
            "pdf" => "📕",
            "md" | "txt" | "org" => "📄",
            "mp3" | "wav" | "flac" | "ogg" => "🎵",
            "mp4" | "mkv" | "webm" => "🎬",
            "zip" | "tar" | "gz" | "xz" => "📦",
            _ => "✦",
        }
    }
}

pub fn path_subtitle(path: &PathBuf) -> String {
    display_path(path)
}
