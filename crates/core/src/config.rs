//! Port of shell_cfg.py: ~/.config/glass/shell.json (unknown keys are preserved).
use serde_json::{json, Value};
use std::{fs, path::PathBuf};

pub fn path() -> PathBuf {
    crate::home().join(".config/glass/shell.json")
}

fn defaults() -> Value {
    json!({
        "dock": { "enabled": true, "pinned": [], "icon_size": 44, "exclusive": true,
                  "position": "bottom", "autohide": true, "hide_delay": 5 },
        "widgets": { "enabled": true, "units": "metric", "photo_dir": "~/Pictures/widgets",
                     "margin_top": 56, "margin_left": 20 },
        "bar": { "enabled": true }
    })
}

pub fn load() -> Value {
    let mut cfg = defaults();
    let user = fs::read_to_string(path()).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok());
    if let Some(Value::Object(user)) = user {
        for (sect, vals) in user {
            match (cfg.get_mut(&sect), &vals) {
                (Some(Value::Object(dst)), Value::Object(src)) => {
                    for (k, v) in src {
                        dst.insert(k.clone(), v.clone());
                    }
                }
                _ => {
                    cfg[&sect] = vals;
                }
            }
        }
    }
    cfg
}

pub fn save(cfg: &Value) -> std::io::Result<()> {
    let p = path();
    if let Some(dir) = p.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = p.with_extension("json.tmp");
    fs::write(&tmp, serde_json::to_string_pretty(cfg).unwrap_or_default() + "\n")?;
    fs::rename(tmp, p)
}

const CANDIDATES: &[&str] = &[
    "zen.desktop", "zen-browser.desktop", "firefox.desktop", "org.mozilla.firefox.desktop",
    "kitty.desktop", "org.gnome.Nautilus.desktop", "nautilus.desktop", "thunar.desktop",
    "spotify.desktop", "spotify-launcher.desktop", "code.desktop", "visual-studio-code.desktop",
    "discord.desktop", "vesktop.desktop", "obsidian.desktop", "steam.desktop",
];

pub fn default_pinned(existing: &[String], limit: usize) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for c in CANDIDATES {
        if existing.iter().any(|e| e == c) && !out.iter().any(|o| o == c) {
            out.push((*c).to_string());
        }
        if out.len() >= limit {
            break;
        }
    }
    out
}
