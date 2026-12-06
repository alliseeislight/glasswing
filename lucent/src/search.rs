//! Live search across every local source, plus a browser fallback.

use crate::clipboard::ClipboardHistory;
use crate::config::Config;
use crate::desktop::AppEntry;
use crate::fuzzy::fuzzy;
use crate::history::HistoryEntry;
use crate::results::{glyph_for_path, path_subtitle, Action, Kind, ResultItem};
use rayon::prelude::*;
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Filter {
    All,
    Apps,
    Commands,
    Files,
    History,
    Web,
    Math,
    Snippets,
    Actions,
    Clipboard,
}

#[derive(Debug, Clone)]
pub struct Query {
    pub raw: String,
    pub text: String,
    pub filter: Filter,
}

impl Query {
    pub fn parse(input: &str) -> Self {
        let mut chars = input.chars();
        let first = chars.next();
        let (filter, text) = match first {
            Some('/') => (Filter::Files, input[1..].to_string()),
            Some('>') => (Filter::Commands, input[1..].to_string()),
            Some('@') => (Filter::Apps, input[1..].to_string()),
            Some('~') => (Filter::History, input[1..].to_string()),
            Some('?') => (Filter::Web, input[1..].to_string()),
            Some('=') => (Filter::Math, input[1..].to_string()),
            Some('#') => (Filter::Snippets, input[1..].to_string()),
            Some('!') => (Filter::Actions, input[1..].to_string()),
            Some('$') => (Filter::Clipboard, input[1..].to_string()),
            _ => (Filter::All, input.to_string()),
        };
        Self { raw: input.to_string(), text: text.trim().to_string(), filter }
    }

    fn allows(&self, kind: Filter) -> bool {
        self.filter == Filter::All || self.filter == kind
    }

    pub fn empty(&self) -> bool {
        self.text.is_empty()
    }
}

#[derive(Debug, Clone)]
struct CommandEntry {
    name: String,
    path: PathBuf,
}

#[derive(Clone)]
struct Cache {
    apps: Vec<AppEntry>,
    commands: Vec<CommandEntry>,
    history: Vec<HistoryEntry>,
    apps_loaded: Instant,
}

impl Default for Cache {
    fn default() -> Self {
        Self {
            apps: Vec::new(),
            commands: Vec::new(),
            history: Vec::new(),
            apps_loaded: Instant::now(),
        }
    }
}

pub struct SearchEngine {
    config: Config,
    cache: Mutex<Cache>,
    files: Arc<RwLock<Vec<PathBuf>>>,
    clipboard: ClipboardHistory,
}

impl SearchEngine {
    pub fn new(config: &Config, clipboard: ClipboardHistory) -> Self {
        let cache = Cache {
            apps: desktop_apps(),
            commands: path_commands(),
            history: crate::history::load(),
            apps_loaded: Instant::now(),
        };
        let files = Arc::new(RwLock::new(Vec::new()));
        let file_config = config.search.clone();
        let watcher_files = Arc::clone(&files);
        std::thread::Builder::new()
            .name("lucent-files".into())
            .spawn(move || {
                loop {
                    let found = walk_files(&file_config);
                    *watcher_files.write().unwrap() = found;
                    std::thread::sleep(Duration::from_secs(45));
                }
            })
            .ok();
        Self {
            config: config.clone(),
            cache: Mutex::new(cache),
            files,
            clipboard,
        }
    }

    /// Refresh volatile sources when Lucent is summoned.
    pub fn refresh_dynamic(&self) {
        if let Ok(mut cache) = self.cache.lock() {
            cache.history = crate::history::load();
            if cache.apps_loaded.elapsed() > Duration::from_secs(300) {
                cache.apps = desktop_apps();
                cache.commands = path_commands();
                cache.apps_loaded = Instant::now();
            }
        }
    }

    pub fn query(&self, input: &str) -> Vec<ResultItem> {
        let query = Query::parse(input);
        let cache = self.cache.lock().unwrap().clone();
        let cfg = &self.config;
        let mut results = Vec::new();

        if query.empty() {
            return self.suggestions();
        }

        if cfg.providers.calculator && query.allows(Filter::Math) {
            if let Some(items) = calculator_results(&query) {
                results.extend(items);
            }
        }

        if cfg.providers.apps && query.allows(Filter::Apps) {
            for app in &cache.apps {
                if let Some(m) = fuzzy(&query.text, &app.name).or_else(|| fuzzy(&query.text, &app.exec)) {
                    let mut item = ResultItem::new(
                        app.name.clone(),
                        app.description.clone(),
                        "◈",
                        Kind::App,
                        m.score + 16,
                        Action::Command {
                            command: app.exec.clone(),
                            terminal: app.terminal,
                        },
                    );
                    item = item.with_positions(m.positions.clone());
                    if let Some(icon) = &app.icon {
                        item = item.with_icon(icon);
                    }
                    results.push(item);
                }
            }
        }

        if cfg.providers.commands && query.allows(Filter::Commands) {
            for cmd in &cache.commands {
                if let Some(m) = fuzzy(&query.text, &cmd.name) {
                    results.push(ResultItem::new(
                        cmd.name.clone(),
                        crate::util::display_path(&cmd.path),
                        "›_",
                        Kind::Command,
                        m.score + 10,
                        Action::Command {
                            command: cmd.name.clone(),
                            terminal: true,
                        },
                    )
                    .with_positions(m.positions.clone()));
                }
            }
        }

        if cfg.providers.history && query.allows(Filter::History) {
            for entry in &cache.history {
                if let Some(m) = fuzzy(&query.text, &entry.command) {
                    let recency = ((entry.when - 1_600_000_000) / 86_400).clamp(0, 24) as i64;
                    let single_line = entry.command.replace('\n', " ⏎ ");
                    results.push(
                        ResultItem::new(
                            single_line,
                            "Run again",
                            "↺",
                            Kind::History,
                            m.score + 6 + recency / 2,
                            Action::Command {
                                command: entry.command.clone(),
                                terminal: true,
                            },
                        )
                        .with_alternate(Action::Copy { text: entry.command.clone() }, "⌘ copy")
                        .with_positions(m.positions.clone()),
                    );
                }
            }
        }

        if cfg.providers.files && query.allows(Filter::Files) {
            let files = self.files.read().unwrap();
            for path in files.iter() {
                let name = crate::util::file_name(path);
                let display = path_subtitle(path);
                let name_match = fuzzy(&query.text, &name);
                let path_match = fuzzy(&query.text, &display);
                let (score, positions) = match (&name_match, &path_match) {
                    (Some(a), Some(b)) if a.score >= b.score - 6 => (a.score, a.positions.clone()),
                    (Some(_), Some(b)) => (b.score - 6, b.positions.clone()),
                    (Some(a), None) => (a.score, a.positions.clone()),
                    (None, Some(b)) => (b.score - 6, b.positions.clone()),
                    (None, None) => continue,
                };
                let kind = if path.is_dir() { Kind::Directory } else { Kind::File };
                results.push(
                    ResultItem::new(
                        name,
                        display,
                        glyph_for_path(path),
                        kind,
                        score,
                        Action::OpenPath { path: path.clone() },
                    )
                    .with_alternate(Action::Reveal { path: path.clone() }, "⌘ reveal")
                    .with_positions(positions),
                );
            }
        }

        if cfg.providers.snippets && query.allows(Filter::Snippets) {
            for (name, text) in &cfg.snippets {
                if let Some(m) = fuzzy(&query.text, name) {
                    let preview = text.replace('\n', " ⏎ ");
                    let preview = if preview.chars().count() > 72 {
                        format!("{}…", preview.chars().take(71).collect::<String>())
                    } else {
                        preview
                    };
                    results.push(ResultItem::new(
                        name.clone(),
                        preview,
                        "✂",
                        Kind::Snippet,
                        m.score + 12,
                        Action::Copy { text: text.clone() },
                    )
                    .with_positions(m.positions.clone()));
                }
            }
        }

        if cfg.providers.clipboard && query.allows(Filter::Clipboard) {
            for (index, text) in self.clipboard.entries().iter().enumerate() {
                let first_line = text.lines().next().unwrap_or("");
                if let Some(m) = fuzzy(&query.text, first_line) {
                    results.push(
                        ResultItem::new(
                            first_line.to_string(),
                            "Copied text",
                            "⎘",
                            Kind::Clipboard,
                            m.score + 12 - index.min(12) as i64,
                            Action::Copy { text: text.clone() },
                        )
                        .with_alternate(Action::Command {
                            command: format!("printf '%s' {} | xclip -selection clipboard", shell_quote(text)),
                            terminal: false,
                        }, "⌘ xclip")
                        .with_positions(m.positions.clone()),
                    );
                }
            }
        }

        if cfg.providers.actions && query.allows(Filter::Actions) {
            for action in &cfg.actions {
                if action.dangerous && query.filter != Filter::Actions {
                    continue;
                }
                if let Some(m) = fuzzy(&query.text, &action.name) {
                    results.push(ResultItem::new(
                        action.name.clone(),
                        if action.dangerous {
                            "Press ↵ twice to confirm".to_string()
                        } else {
                            action.command.clone()
                        },
                        action.glyph.clone(),
                        Kind::System,
                        m.score + 8,
                        Action::System { command: action.command.clone() },
                    )
                    .with_positions(m.positions.clone()));
                }
            }
        }

        let web = if cfg.providers.web && cfg.general.show_web_fallback && query.allows(Filter::Web) {
            web_results(&query)
        } else {
            Vec::new()
        };
        sort_results(&mut results, &query);
        results.truncate(cfg.general.max_results.saturating_sub(web.len()));

        results.extend(web);

        results
    }

    fn suggestions(&self) -> Vec<ResultItem> {
        let mut out = Vec::new();
        let mut add = |title: &str, subtitle: &str, glyph: &str, kind: Kind, hint: &'static str| {
            out.push(ResultItem::new(title, subtitle, glyph, kind, 0, Action::None).with_hint(hint));
        };
        add("Search apps, files, commands…", "Start typing — everything is searched at once", "⌕", Kind::App, "");
        add("Try  /  for files", "or > commands, ~ history, ? web, = math, ! actions", "╱", Kind::File, "");
        add("Try  = 2+2", "calculations appear instantly", "∑", Kind::Calculator, "");
        out
    }
}

// Helper trait to let suggestion rows show a hint string.
trait WithHint {
    fn with_hint(self, hint: &'static str) -> Self;
}
impl WithHint for ResultItem {
    fn with_hint(mut self, hint: &'static str) -> Self {
        self.hint = hint;
        self
    }
}

fn calculator_results(query: &Query) -> Option<Vec<ResultItem>> {
    let expression = crate::calculator::expression(&query.raw)?;
    let value = crate::calculator::evaluate(&expression)?;
    let formatted = crate::calculator::format_result(value);
    Some(vec![ResultItem::new(
        format!("= {formatted}"),
        expression.clone(),
        "∑",
        Kind::Calculator,
        1000,
        Action::Copy { text: formatted },
    )])
}

fn web_results(query: &Query) -> Vec<ResultItem> {
    let text = query.text.trim();
    let mut out = Vec::new();
    let looks_like_url = text.starts_with("http://")
        || text.starts_with("https://")
        || text.starts_with("www.")
        || (text.contains('.') && !text.contains(' ') && !text.contains('/'));
    if looks_like_url {
        let url = if text.starts_with("http") {
            text.to_string()
        } else {
            format!("https://{text}")
        };
        out.push(ResultItem::new(
            format!("Open {text}"),
            "Default browser",
            "🌐",
            Kind::Web,
            -50,
            Action::OpenUrl { url },
        ));
    }
    out.push(ResultItem::new(
        format!("Search the web for “{text}”"),
        "Browser search",
        "⌕",
        Kind::Web,
        -100,
        Action::WebSearch { query: text.to_string() },
    ));
    out
}

fn shell_quote(text: &str) -> String {
    format!("'{}'", text.replace('\'', "'\\''"))
}

fn path_commands() -> Vec<CommandEntry> {
    let Some(path_env) = std::env::var_os("PATH") else { return Vec::new() };
    let mut seen = std::collections::HashSet::new();
    let mut out = Vec::new();
    for dir in std::env::split_paths(&path_env) {
        let Ok(entries) = fs::read_dir(dir) else { continue };
        for entry in entries.flatten() {
            let path = entry.path();
            if !crate::util::is_executable(&path) {
                continue;
            }
            let name = entry.file_name().to_string_lossy().to_string();
            if name.starts_with('.') || name.contains(' ') {
                continue;
            }
            if seen.insert(name.clone()) {
                out.push(CommandEntry { name, path });
            }
        }
    }
    out.sort_by(|a, b| a.name.cmp(&b.name));
    out
}

fn desktop_apps() -> Vec<AppEntry> {
    crate::desktop::load_all()
}

fn walk_files(config: &crate::config::Search) -> Vec<PathBuf> {
    let roots: Vec<PathBuf> = config
        .roots
        .iter()
        .filter(|root| root.exists())
        .cloned()
        .collect();
    let excluded: std::collections::HashSet<String> =
        config.exclude_dirs.iter().cloned().collect();
    let max_files = config.max_files;
    let include_hidden = config.include_hidden;
    let max_depth = config.max_depth;

    let mut all: Vec<Vec<PathBuf>> = roots
        .par_iter()
        .map(|root| {
            let count = Arc::new(AtomicUsize::new(0));
            let mut paths = Vec::new();
            let excluded = excluded.clone();
            let counter = Arc::clone(&count);
            let walker = ignore::WalkBuilder::new(root)
                .hidden(!include_hidden)
                .max_depth(Some(max_depth))
                .filter_entry(move |entry| {
                    if counter.load(Ordering::Relaxed) >= max_files {
                        return false;
                    }
                    let name = entry.file_name().to_string_lossy();
                    !excluded.contains(name.as_ref())
                })
                .build();
            for entry in walker.flatten() {
                if count.load(Ordering::Relaxed) >= max_files {
                    break;
                }
                let path = entry.into_path();
                if path.is_file() || path.is_dir() {
                    count.fetch_add(1, Ordering::Relaxed);
                    paths.push(path);
                }
            }
            paths
        })
        .collect();
    let mut flat = Vec::with_capacity(all.iter().map(Vec::len).sum());
    for mut chunk in all.drain(..) {
        flat.append(&mut chunk);
    }
    flat.sort();
    flat.dedup();
    flat
}

/// Plain queries use a source-first order so a high-scoring history entry can
/// never outrank a matching application. Prefix filters keep the old tiers.
fn sort_results(results: &mut [ResultItem], query: &Query) {
    let tier: fn(Kind) -> u8 = if query.filter == Filter::All {
        plain_kind_tier
    } else {
        kind_tier
    };
    results.sort_by(|a, b| {
        tier(a.kind)
            .cmp(&tier(b.kind))
            .then_with(|| b.score.cmp(&a.score))
            .then_with(|| a.title.cmp(&b.title))
    });
}

fn plain_kind_tier(kind: Kind) -> u8 {
    match kind {
        Kind::App => 0,
        Kind::Command => 1,
        Kind::File | Kind::Directory => 2,
        Kind::History => 3,
        Kind::Clipboard | Kind::Snippet => 4,
        Kind::Calculator => 5,
        Kind::System => 6,
        Kind::Web => 9,
    }
}

fn kind_tier(kind: Kind) -> u8 {
    match kind {
        Kind::Calculator => 0,
        Kind::App => 1,
        Kind::System | Kind::Command => 2,
        Kind::File | Kind::Directory => 3,
        Kind::History => 4,
        Kind::Snippet | Kind::Clipboard => 5,
        Kind::Web => 9,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kind_tiers_put_apps_before_history() {
        assert!(kind_tier(Kind::App) < kind_tier(Kind::Command));
        assert!(kind_tier(Kind::Command) < kind_tier(Kind::File));
        assert!(kind_tier(Kind::File) < kind_tier(Kind::History));
        assert!(kind_tier(Kind::History) < kind_tier(Kind::Clipboard));
        assert!(kind_tier(Kind::Clipboard) < kind_tier(Kind::Web));
    }

    #[test]
    fn plain_query_orders_by_kind_then_score() {
        let item = |title: &str, kind: Kind, score: i64| {
            ResultItem::new(title, "", "", kind, score, Action::None)
        };
        let mut results = vec![
            item("history", Kind::History, 999),
            item("web", Kind::Web, 999),
            item("snippet", Kind::Snippet, 999),
            item("clipboard", Kind::Clipboard, 1000),
            item("directory", Kind::Directory, 1),
            item("file", Kind::File, 2),
            item("command", Kind::Command, 1),
            item("app", Kind::App, 1),
        ];
        sort_results(&mut results, &Query::parse("ope"));
        let order: Vec<&str> = results.iter().map(|r| r.title.as_str()).collect();
        assert_eq!(
            order,
            ["app", "command", "file", "directory", "history", "clipboard", "snippet", "web"]
        );
    }

    #[test]
    fn empty_query_shows_suggestions() {
        let config = Config::default();
        let engine = SearchEngine::new(&config, ClipboardHistory::load());
        assert_eq!(engine.query("").len(), 3);
    }

    #[test]
    fn prefixes() {
        assert_eq!(Query::parse("/foo").filter, Filter::Files);
        assert_eq!(Query::parse(">ls").filter, Filter::Commands);
        assert_eq!(Query::parse("hello").filter, Filter::All);
    }

    #[test]
    fn web_fallback_always_present() {
        let results = web_results(&Query::parse("what is wayland"));
        assert!(results.iter().any(|r| r.kind == Kind::Web));
    }

    #[test]
    fn url_detection() {
        let results = web_results(&Query::parse("example.com"));
        assert_eq!(results[0].hint, "↵");
        assert!(results[0].title.contains("Open"));
    }

    #[test]
    fn calculation_ranking() {
        let results = calculator_results(&Query::parse("=12*34")).unwrap();
        assert_eq!(results[0].title, "= 408");
    }
}
