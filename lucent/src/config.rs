use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

const DEFAULT_CONFIG: &str = include_str!("../config/default.toml");

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Config {
    #[serde(default = "default_general")]
    pub general: General,
    #[serde(default = "default_appearance")]
    pub appearance: Appearance,
    #[serde(default = "default_search")]
    pub search: Search,
    #[serde(default = "default_providers")]
    pub providers: Providers,
    #[serde(default = "default_web")]
    pub web: Web,
    #[serde(default)]
    pub snippets: BTreeMap<String, String>,
    #[serde(default)]
    pub actions: Vec<SystemAction>,
}

fn default_general() -> General { General::default() }
fn default_appearance() -> Appearance { Appearance::default() }
fn default_search() -> Search { Search::default() }
fn default_providers() -> Providers { Providers::default() }
fn default_web() -> Web { Web::default() }

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(default)]
pub struct General {
    pub terminal: String,
    pub max_results: usize,
    pub debounce_ms: u64,
    pub show_web_fallback: bool,
    pub hide_on_focus_loss: bool,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(default)]
pub struct Appearance {
    pub accent: String,
    pub opacity: f64,
    pub corner_radius: i32,
    pub width: i32,
    pub top_offset_ratio: f64,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(default)]
pub struct Search {
    pub roots: Vec<PathBuf>,
    pub exclude_dirs: Vec<String>,
    pub max_depth: usize,
    pub max_files: usize,
    pub include_hidden: bool,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(default)]
pub struct Providers {
    pub apps: bool,
    pub commands: bool,
    pub files: bool,
    pub history: bool,
    pub clipboard: bool,
    pub calculator: bool,
    pub snippets: bool,
    pub actions: bool,
    pub web: bool,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(default)]
pub struct Web {
    pub engine_url: String,
    pub browser: String,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct SystemAction {
    pub name: String,
    #[serde(default = "default_glyph")]
    pub glyph: String,
    pub command: String,
    #[serde(default)]
    pub dangerous: bool,
}

fn default_glyph() -> String {
    "✦".to_string()
}

impl Default for Config {
    fn default() -> Self {
        toml::from_str(DEFAULT_CONFIG).expect("embedded default config must be valid")
    }
}
impl Default for General {
    fn default() -> Self {
        Self {
            terminal: String::new(),
            max_results: 7,
            debounce_ms: 45,
            show_web_fallback: true,
            hide_on_focus_loss: true,
        }
    }
}
impl Default for Appearance {
    fn default() -> Self {
        Self {
            accent: "#9AC4D4".into(),
            opacity: 0.62,
            corner_radius: 22,
            width: 800,
            top_offset_ratio: 0.36,
        }
    }
}
impl Default for Search {
    fn default() -> Self {
        Self {
            roots: vec![dirs::home_dir().unwrap_or_default()],
            exclude_dirs: vec![".git".into(), "node_modules".into(), "target".into(), ".cache".into()],
            max_depth: 7,
            max_files: 20000,
            include_hidden: false,
        }
    }
}
impl Default for Providers {
    fn default() -> Self {
        Self {
            apps: true,
            commands: true,
            files: true,
            history: true,
            clipboard: true,
            calculator: true,
            snippets: true,
            actions: true,
            web: true,
        }
    }
}
impl Default for Web {
    fn default() -> Self {
        Self {
            engine_url: "https://duckduckgo.com/?q={q}".into(),
            browser: String::new(),
        }
    }
}

impl Config {
    pub fn path() -> PathBuf {
        crate::paths::config_dir().join("config.toml")
    }

    /// Load the user config, writing a commented default file if none exists.
    pub fn load() -> Result<Self> {
        let path = Self::path();
        if !path.exists() {
            crate::paths::ensure_dirs()?;
            fs::write(&path, DEFAULT_CONFIG)
                .with_context(|| format!("writing default config to {}", path.display()))?;
        }
        let text = fs::read_to_string(&path)
            .with_context(|| format!("reading config from {}", path.display()))?;
        let mut config: Config = toml::from_str(&text)
            .with_context(|| format!("parsing config at {}", path.display()))?;
        config.expand_paths();
        Ok(config)
    }

    /// Write a fresh default config (used by `lucent init`).
    pub fn reset() -> Result<PathBuf> {
        let path = Self::path();
        crate::paths::ensure_dirs()?;
        fs::write(&path, DEFAULT_CONFIG)
            .with_context(|| format!("writing default config to {}", path.display()))?;
        Ok(path)
    }

    fn expand_paths(&mut self) {
        fn expand(path: &Path) -> PathBuf {
            let text = path.to_string_lossy();
            if let Some(rest) = text.strip_prefix("~/") {
                dirs::home_dir()
                    .map(|h| h.join(rest))
                    .unwrap_or_else(|| path.to_path_buf())
            } else if text == "~" {
                dirs::home_dir().unwrap_or_else(|| path.to_path_buf())
            } else {
                path.to_path_buf()
            }
        }
        self.search.roots = self.search.roots.iter().map(|p| expand(p)).collect();
    }

    pub fn terminal_command(&self) -> Vec<String> {
        let template = if self.general.terminal.trim().is_empty() {
            detect_terminal().unwrap_or_else(|| "xterm -e".to_string())
        } else {
            self.general.terminal.clone()
        };
        split_command(&template)
    }
}

/// Split a command line into argv, respecting simple quotes.
pub fn split_command(line: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut current = String::new();
    let mut quote: Option<char> = None;
    let mut escaped = false;
    for c in line.chars() {
        if escaped {
            current.push(c);
            escaped = false;
        } else if c == '\\' && quote != Some('\'') {
            escaped = true;
        } else if let Some(q) = quote {
            if c == q {
                quote = None;
            } else {
                current.push(c);
            }
        } else if c == '\'' || c == '"' {
            quote = Some(c);
        } else if c.is_whitespace() {
            if !current.is_empty() {
                out.push(std::mem::take(&mut current));
            }
        } else {
            current.push(c);
        }
    }
    if !current.is_empty() {
        out.push(current);
    }
    out
}

fn detect_terminal() -> Option<String> {
    let candidates: &[(&str, &str)] = &[
        ("foot", "-- sh -c {}"),
        ("kitty", "-- sh -c {}"),
        ("ghostty", "-e sh -c {}"),
        ("alacritty", "-e sh -c {}"),
        ("wezterm", "start -- sh -c {}"),
        ("konsole", "-e sh -c {}"),
        ("gnome-terminal", "-- sh -c {}"),
        ("xterm", "-e sh -c {}"),
    ];
    candidates
        .iter()
        .find(|(bin, _)| crate::util::which(bin).is_some())
        .map(|(bin, args)| format!("{bin} {args}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_config_parses() {
        let c = Config::default();
        assert_eq!(c.general.max_results, 7);
        assert!(c.providers.apps && c.providers.web);
        assert!(!c.actions.is_empty());
    }

    #[test]
    fn split_command_handles_quotes() {
        assert_eq!(
            split_command("foot -- sh -c \"echo 'hello world'\""),
            vec!["foot", "--", "sh", "-c", "echo 'hello world'"]
        );
    }
}
