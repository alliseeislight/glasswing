//! Minimal `.desktop` file parser and launcher.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone)]
pub struct AppEntry {
    pub id: String,
    pub name: String,
    pub exec: String,
    pub icon: Option<String>,
    pub terminal: bool,
    pub description: String,
}

pub fn load_all() -> Vec<AppEntry> {
    let mut dirs = vec![
        PathBuf::from("/usr/share/applications"),
        PathBuf::from("/usr/local/share/applications"),
    ];
    if let Some(data) = dirs::data_dir() {
        dirs.push(data.join("applications"));
    }
    if let Some(local) = dirs::data_local_dir() {
        dirs.push(local.join("applications"));
    }

    let mut seen = std::collections::HashSet::new();
    let mut apps = Vec::new();
    for dir in dirs {
        let Ok(entries) = fs::read_dir(dir) else { continue };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|e| e.to_str()) != Some("desktop") {
                continue;
            }
            let Some(app) = parse_file(&path) else { continue };
            if !seen.insert(app.id.clone()) {
                continue;
            }
            apps.push(app);
        }
    }
    apps
}

fn parse_file(path: &Path) -> Option<AppEntry> {
    let text = fs::read_to_string(path).ok()?;
    let mut in_entry = false;
    let mut fields: HashMap<String, String> = HashMap::new();
    for line in text.lines() {
        let line = line.trim();
        if line.starts_with('[') {
            in_entry = line == "[Desktop Entry]";
            continue;
        }
        if !in_entry || line.starts_with('#') {
            continue;
        }
        if let Some((key, value)) = line.split_once('=') {
            fields.entry(key.trim().to_string()).or_insert_with(|| value.trim().to_string());
        }
    }
    let name = fields.get("Name")?.clone();
    let exec = fields.get("Exec")?.clone();
    if fields.get("NoDisplay").is_some_and(|v| v == "true")
        || fields.get("Hidden").is_some_and(|v| v == "true")
    {
        return None;
    }
    if let Some(try_exec) = fields.get("TryExec") {
        if !try_exec.is_empty()
            && crate::util::which(try_exec).is_none()
            && !Path::new(try_exec).exists()
        {
            return None;
        }
    }
    let id = path.file_name()?.to_string_lossy().to_string();
    Some(AppEntry {
        id,
        name,
        exec: clean_exec(&exec),
        icon: fields.get("Icon").cloned(),
        terminal: fields.get("Terminal").is_some_and(|v| v == "true"),
        description: fields
            .get("Comment")
            .cloned()
            .unwrap_or_else(|| "Application".to_string()),
    })
}

fn clean_exec(exec: &str) -> String {
    exec.replace("%%", "%")
        .split_whitespace()
        .filter(|part| {
            !matches!(
                *part,
                "%f" | "%F" | "%u" | "%U" | "%i" | "%c" | "%k" | "%d" | "%D" | "%n" | "%v"
            )
        })
        .collect::<Vec<_>>()
        .join(" ")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_field_codes() {
        assert_eq!(clean_exec("firefox %U --new-window"), "firefox --new-window");
    }
}
