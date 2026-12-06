//! Parse shell history files into a deduplicated, most-recent-first list.

use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

#[derive(Debug, Clone)]
pub struct HistoryEntry {
    pub command: String,
    pub when: i64,
}

pub fn load() -> Vec<HistoryEntry> {
    let home = dirs::home_dir().unwrap_or_default();
    let mut seen: HashMap<String, i64> = HashMap::new();

    let mut files: Vec<(PathBuf, HistoryKind)> = vec![
        (home.join(".zsh_history"), HistoryKind::Zsh),
        (home.join(".bash_history"), HistoryKind::Bash),
        (
            home.join(".local/share/fish/fish_history"),
            HistoryKind::Fish,
        ),
    ];
    if let Some(data) = dirs::data_local_dir() {
        files.push((data.join("fish/fish_history"), HistoryKind::Fish));
    }

    for (path, kind) in files {
        let Ok(text) = fs::read_to_string(&path) else { continue };
        for (command, when) in parse(&text, kind) {
            let command = command.trim().to_string();
            if command.is_empty() || command.starts_with('#') {
                continue;
            }
            let entry = seen.entry(command).or_insert(when);
            if when > *entry {
                *entry = when;
            }
        }
    }

    let mut entries: Vec<HistoryEntry> = seen
        .into_iter()
        .map(|(command, when)| HistoryEntry { command, when })
        .collect();
    entries.sort_by(|a, b| b.when.cmp(&a.when));
    entries.truncate(5000);
    entries
}

#[derive(Debug, Clone, Copy)]
enum HistoryKind {
    Zsh,
    Bash,
    Fish,
}

fn parse(text: &str, kind: HistoryKind) -> Vec<(String, i64)> {
    match kind {
        HistoryKind::Zsh => parse_zsh(text),
        HistoryKind::Bash => parse_bash(text),
        HistoryKind::Fish => parse_fish(text),
    }
}

fn parse_zsh(text: &str) -> Vec<(String, i64)> {
    let mut out = Vec::new();
    let mut pending: Option<(i64, String)> = None;
    for line in text.lines() {
        if let Some((when, mut cmd)) = pending.take() {
            cmd.push('\n');
            cmd.push_str(line);
            if line.ends_with('\\') {
                cmd.pop();
                pending = Some((when, cmd));
            } else {
                out.push((cmd, when));
            }
            continue;
        }
        if let Some(rest) = line.strip_prefix(": ") {
            if let Some((epoch, command)) = rest.split_once(';') {
                let when = epoch
                    .split(':')
                    .next()
                    .and_then(|s| s.parse().ok())
                    .unwrap_or(0);
                if command.ends_with('\\') {
                    pending = Some((when, command.trim_end_matches('\\').to_string()));
                } else {
                    out.push((command.to_string(), when));
                }
            }
        } else if line.starts_with(':') {
            continue;
        } else {
            out.push((line.to_string(), 0));
        }
    }
    if let Some((when, cmd)) = pending {
        out.push((cmd, when));
    }
    out
}

fn parse_bash(text: &str) -> Vec<(String, i64)> {
    let mut out = Vec::new();
    let mut when = 0i64;
    for line in text.lines() {
        if let Some(epoch) = line.strip_prefix('#') {
            if let Ok(t) = epoch.parse::<i64>() {
                when = t;
            }
            continue;
        }
        out.push((line.to_string(), when));
    }
    out
}

fn parse_fish(text: &str) -> Vec<(String, i64)> {
    let mut out = Vec::new();
    let mut command: Option<String> = None;
    let mut when = 0i64;
    let flush = |command: &mut Option<String>, when: i64, out: &mut Vec<(String, i64)>| {
        if let Some(cmd) = command.take() {
            out.push((cmd, when));
        }
    };
    for line in text.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("- cmd: ") {
            flush(&mut command, when, &mut out);
            command = Some(unquote(rest));
            when = 0;
        } else if let Some(rest) = trimmed.strip_prefix("when: ") {
            when = rest.parse().unwrap_or(0);
        }
    }
    flush(&mut command, when, &mut out);
    out
}

fn unquote(s: &str) -> String {
    let s = s.trim();
    if s.len() >= 2 && ((s.starts_with('"') && s.ends_with('"')) || (s.starts_with('\'') && s.ends_with('\''))) {
        s[1..s.len() - 1].replace("\\n", "\n").replace("\\\"", "\"")
    } else {
        s.to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn zsh_extended_history() {
        let text = ": 1700000000:0;ls -la\n: 1700000001:0;echo hello\\\n world\n";
        let parsed = parse(text, HistoryKind::Zsh);
        assert_eq!(parsed[0].0, "ls -la");
        assert_eq!(parsed[1].0, "echo hello\n world");
    }

    #[test]
    fn bash_history() {
        let parsed = parse("#1700000000\necho hi\n", HistoryKind::Bash);
        assert_eq!(parsed, vec![("echo hi".into(), 1700000000)]);
    }

    #[test]
    fn fish_history() {
        let text = "- cmd: echo hi\n  when: 1700000000\n- cmd: ls\n  when: 1700000002\n";
        let parsed = parse(text, HistoryKind::Fish);
        assert_eq!(parsed, vec![("echo hi".into(), 1700000000), ("ls".into(), 1700000002)]);
    }
}
