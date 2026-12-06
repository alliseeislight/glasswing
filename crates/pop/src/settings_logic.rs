//! Pure logic for the settings window (port of the relevant parts of settings_logic.py).
use serde_json::Value;
use std::{fs, path::{Path, PathBuf}, sync::OnceLock, time::{SystemTime, UNIX_EPOCH}};

pub fn home() -> PathBuf {
    glasswing_core::home()
}
pub fn hypr_dir() -> PathBuf {
    home().join(".config/hypr")
}
pub fn settings_path() -> PathBuf {
    home().join(".config/glass/settings.json")
}

// ---------------------------------------------------------------- files
pub fn read(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_default()
}

pub fn write_atomic(path: &Path, text: &str) -> std::io::Result<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = PathBuf::from(format!("{}.tmp", path.display()));
    fs::write(&tmp, text)?;
    fs::rename(tmp, path)
}

/// One backup per session of any file we are about to rewrite.
pub fn backup_once(path: &Path) {
    static STAMP: OnceLock<u64> = OnceLock::new();
    let stamp = STAMP.get_or_init(|| SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0));
    let bak = PathBuf::from(format!("{}.pre-settings-{stamp}", path.display()));
    if path.exists() && !bak.exists() {
        let _ = fs::copy(path, bak);
    }
}

pub fn load_settings() -> Value {
    match serde_json::from_str::<Value>(&read(&settings_path())) {
        Ok(v @ Value::Object(_)) => v,
        _ => Value::Object(Default::default()),
    }
}

pub fn save_settings(v: &Value) -> std::io::Result<()> {
    write_atomic(&settings_path(), &(serde_json::to_string_pretty(v).unwrap_or_default() + "\n"))
}

// ---------------------------------------------------------------- hyprland lua parsing
/// Index just past the `)` that closes the first `(` at or after `start`.
fn call_end(t: &[u8], start: usize) -> Option<usize> {
    let n = t.len();
    let mut i = start + t[start..].iter().position(|&c| c == b'(')?;
    let mut depth = 0i32;
    while i < n {
        let c = t[i];
        if t[i..].starts_with(b"--") {
            i += t[i..].iter().position(|&c| c == b'\n')?;
            continue;
        }
        if c == b'"' || c == b'\'' {
            i += 1;
            while i < n && t[i] != c {
                if t[i] == b'\\' {
                    i += 1;
                }
                i += 1;
            }
        } else if t[i..].starts_with(b"[[") {
            i += t[i..].windows(2).position(|w| w == b"]]")? + 1;
        } else if c == b'(' {
            depth += 1;
        } else if c == b')' {
            depth -= 1;
            if depth == 0 {
                return Some(i + 1);
            }
        }
        i += 1;
    }
    None
}

fn find_seq(c: &[char], from: usize, seq: [char; 2]) -> Option<usize> {
    (from..c.len().saturating_sub(1)).find(|&k| c[k] == seq[0] && c[k + 1] == seq[1])
}

fn split_args(inner: &str) -> Vec<String> {
    let c: Vec<char> = inner.chars().collect();
    let n = c.len();
    let (mut args, mut cur, mut depth, mut i) = (Vec::new(), String::new(), 0i32, 0usize);
    while i < n {
        let ch = c[i];
        if ch == '"' || ch == '\'' {
            cur.push(ch);
            i += 1;
            while i < n && c[i] != ch {
                if c[i] == '\\' {
                    cur.push(c[i]);
                    i += 1;
                }
                if i < n {
                    cur.push(c[i]);
                }
                i += 1;
            }
            cur.push(ch);
        } else if ch == '[' && i + 1 < n && c[i + 1] == '[' {
            let j = find_seq(&c, i, [']', ']']).unwrap_or(n.saturating_sub(2));
            cur.extend(&c[i..(j + 2).min(n)]);
            i = j + 1;
        } else if matches!(ch, '(' | '[' | '{') {
            depth += 1;
            cur.push(ch);
        } else if matches!(ch, ')' | ']' | '}') {
            depth -= 1;
            cur.push(ch);
        } else if ch == ',' && depth == 0 {
            args.push(cur.trim().to_string());
            cur.clear();
        } else {
            cur.push(ch);
        }
        i += 1;
    }
    let tail = cur.trim();
    if !tail.is_empty() {
        args.push(tail.to_string());
    }
    args
}

fn pretty_keys(expr: &str) -> String {
    let mut out = String::new();
    for p in expr.split("..").map(str::trim) {
        if p == "M" {
            out += "SUPER";
        } else if p.chars().count() >= 2 && (p.starts_with('"') || p.starts_with('\'')) {
            out += &p[1..p.len() - 1];
        } else if !p.is_empty() {
            out += &format!("<{p}>");
        }
    }
    out.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn tidy(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ").replace("os.getenv(\"HOME\") .. \"", "\"~").replace("hl.dsp.", "")
}

/// The word after the first "popup.sh " that is followed by at least one word character.
fn popup_word(a: &str) -> Option<String> {
    let mut from = 0;
    while let Some(p) = a[from..].find("popup.sh ") {
        let rest = &a[from + p + 9..];
        let w: String = rest.chars().take_while(|c| c.is_alphanumeric() || *c == '_').collect();
        if !w.is_empty() {
            return Some(w);
        }
        from += p + 9;
    }
    None
}

fn pretty_action(arg: &str) -> String {
    let mut a = tidy(arg);
    if a.starts_with("exec_cmd(") && a.ends_with(')') {
        let mut inner = a["exec_cmd(".len()..a.len() - 1].trim().to_string();
        if let Some(rest) = inner.strip_prefix("[[") {
            inner = rest.strip_suffix("]]").unwrap_or(rest).to_string();
        } else if inner.len() >= 2 && inner.starts_with('"') && inner.ends_with('"') {
            inner = inner[1..inner.len() - 1].to_string();
        }
        a = format!("run: {}", inner.trim());
        if let Some(w) = popup_word(&a) {
            a = if w != "daemon" { format!("open the {w} popup") } else { "start the popup daemon".into() };
        }
    } else if a.starts_with("function") {
        let body = a.strip_prefix("function()").unwrap_or(&a);
        let body = body.strip_suffix("end").unwrap_or(body);
        a = format!("script: {}", body.trim());
    }
    if a.chars().count() <= 84 { a } else { a.chars().take(83).collect::<String>() + "…" }
}

/// (keys, action) for every active `hl.bind(...)`.
pub fn parse_binds(text: &str) -> Vec<(String, String)> {
    let t = text.as_bytes();
    let mut res = Vec::new();
    let mut from = 0;
    while let Some(p) = text[from..].find("hl.bind(") {
        let start = from + p;
        let end_of_match = start + "hl.bind(".len();
        from = end_of_match;
        let line_start = text[..start].rfind('\n').map_or(0, |i| i + 1);
        if text[line_start..start].trim_start().starts_with("--") {
            continue;
        }
        let Some(e) = call_end(t, start) else { continue };
        let args = split_args(&text[end_of_match..e - 1]);
        if args.len() >= 2 {
            res.push((pretty_keys(&args[0]), pretty_action(&args[1])));
        }
    }
    res
}

#[derive(Debug, PartialEq)]
pub struct AutoItem {
    pub idx: usize,
    pub enabled: bool,
    pub text: String,
    pub protected: bool,
}

/// (indent, commented, call, inner) for a `hl.exec_cmd(...)` line.
fn auto_line(line: &str) -> Option<(String, bool, String, String)> {
    let rest = line.trim_start();
    let indent = &line[..line.len() - rest.len()];
    let (commented, rest) = match rest.strip_prefix("--") {
        Some(r) => (true, r.trim_start()),
        None => (false, rest),
    };
    let rest = rest.trim_end();
    let inner = rest.strip_prefix("hl.exec_cmd(")?.strip_suffix(')')?;
    Some((indent.to_string(), commented, rest.to_string(), inner.to_string()))
}

pub fn parse_autostart(text: &str) -> Vec<AutoItem> {
    text.split('\n')
        .enumerate()
        .filter_map(|(idx, line)| {
            let (_, commented, _, inner) = auto_line(line)?;
            let inner = inner.trim();
            Some(AutoItem {
                idx,
                enabled: !commented,
                text: tidy(inner).trim_matches('"').trim().to_string(),
                protected: inner.contains("popup.sh daemon") || inner.contains("glassd"),
            })
        })
        .collect()
}

pub fn set_autostart(text: &str, idx: usize, enabled: bool) -> String {
    let mut lines: Vec<String> = text.split('\n').map(String::from).collect();
    if let Some(line) = lines.get(idx) {
        if let Some((indent, _, call, _)) = auto_line(line) {
            lines[idx] = format!("{indent}{}{call}", if enabled { "" } else { "-- " });
        }
    }
    lines.join("\n")
}

// ---------------------------------------------------------------- display + system numbers
fn fmt_g(v: f64) -> String {
    if v.fract() == 0.0 {
        format!("{}", v as i64)
    } else {
        let s = format!("{v:.6}");
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    }
}

pub fn monitors_summary(data: &Value) -> Vec<String> {
    data.as_array()
        .map(|list| {
            list.iter()
                .filter_map(|m| {
                    Some(format!(
                        "{}  {}x{}@{}Hz  scale {}",
                        m.get("name")?.as_str()?,
                        m.get("width")?.as_i64()?,
                        m.get("height")?.as_i64()?,
                        m.get("refreshRate")?.as_f64()?.round() as i64,
                        fmt_g(m.get("scale")?.as_f64()?),
                    ))
                })
                .collect()
        })
        .unwrap_or_default()
}

pub fn human_size(n: f64) -> String {
    let mut n = n;
    for unit in ["B", "KiB", "MiB", "GiB", "TiB", "PiB"] {
        if n.abs() < 1024.0 || unit == "PiB" {
            return if unit == "B" { format!("{n:.0} {unit}") } else { format!("{n:.1} {unit}") };
        }
        n /= 1024.0;
    }
    format!("{n:.1} PiB")
}

pub fn human_duration(seconds: f64) -> String {
    let s = seconds.max(0.0) as u64;
    let (days, rem) = (s / 86400, s % 86400);
    let (hours, rem) = (rem / 3600, rem % 3600);
    let minutes = rem / 60;
    if days > 0 {
        format!("{days}d {hours}h")
    } else if hours > 0 {
        format!("{hours}h {minutes}m")
    } else {
        format!("{minutes}m")
    }
}

pub struct Usage {
    pub used: f64,
    pub total: f64,
    pub extra: f64, // available (RAM) or free (disk)
    pub fraction: f64,
}

pub struct Snapshot {
    pub ram: Usage,
    pub swap: Usage,
    pub disk: Usage,
    pub load: f64,
    pub cores: usize,
    pub uptime: f64,
    pub processes: usize,
    pub temp: Option<f64>,
}

fn meminfo() -> std::collections::HashMap<String, f64> {
    read(Path::new("/proc/meminfo"))
        .lines()
        .filter_map(|l| {
            let (k, rest) = l.split_once(':')?;
            Some((k.to_string(), rest.split_whitespace().next()?.parse::<f64>().ok()? * 1024.0))
        })
        .collect()
}

fn disk_usage(path: &Path) -> Option<Usage> {
    use std::os::unix::ffi::OsStrExt;
    let c = std::ffi::CString::new(path.as_os_str().as_bytes()).ok()?;
    let mut st: libc::statvfs = unsafe { std::mem::zeroed() };
    if unsafe { libc::statvfs(c.as_ptr(), &mut st) } != 0 {
        return None;
    }
    let fr = st.f_frsize as f64;
    let total = st.f_blocks as f64 * fr;
    let used = (st.f_blocks as f64 - st.f_bfree as f64) * fr;
    Some(Usage { used, total, extra: st.f_bavail as f64 * fr, fraction: if total > 0.0 { used / total } else { 0.0 } })
}

fn thermal_c() -> Option<f64> {
    let temps: Vec<f64> = fs::read_dir("/sys/class/thermal")
        .ok()?
        .filter_map(|e| e.ok())
        .filter(|e| e.file_name().to_string_lossy().starts_with("thermal_zone"))
        .filter_map(|e| read(&e.path().join("temp")).trim().parse::<f64>().ok())
        .map(|v| v / 1000.0)
        .filter(|c| *c > 0.0 && *c < 110.0)
        .collect();
    temps.into_iter().fold(None, |m, t| Some(m.map_or(t, |m: f64| m.max(t))))
}

pub fn system_snapshot() -> Snapshot {
    let mem = meminfo();
    let g = |k: &str| mem.get(k).copied().unwrap_or(0.0);
    let total = g("MemTotal");
    let available = if g("MemAvailable") > 0.0 { g("MemAvailable") } else { g("MemFree") };
    let used = (total - available).max(0.0);
    let swap_total = g("SwapTotal");
    let swap_free = mem.get("SwapFree").copied().unwrap_or(swap_total);
    let swap_used = (swap_total - swap_free).max(0.0);
    let disk = disk_usage(&home()).or_else(|| disk_usage(Path::new("/"))).unwrap_or(Usage {
        used: 0.0,
        total: 0.0,
        extra: 0.0,
        fraction: 0.0,
    });
    let mut load = [0f64; 1];
    let load = if unsafe { libc::getloadavg(load.as_mut_ptr(), 1) } >= 1 { load[0] } else { 0.0 };
    Snapshot {
        ram: Usage { used, total, extra: available, fraction: if total > 0.0 { used / total } else { 0.0 } },
        swap: Usage {
            used: swap_used,
            total: swap_total,
            extra: swap_free,
            fraction: if swap_total > 0.0 { swap_used / swap_total } else { 0.0 },
        },
        disk,
        load,
        cores: std::thread::available_parallelism().map_or(1, |n| n.get()),
        uptime: read(Path::new("/proc/uptime")).split_whitespace().next().and_then(|v| v.parse().ok()).unwrap_or(0.0),
        processes: fs::read_dir("/proc").map_or(0, |d| {
            d.filter_map(|e| e.ok()).filter(|e| e.file_name().to_string_lossy().bytes().all(|b| b.is_ascii_digit())).count()
        }),
        temp: thermal_c(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn golden() -> Value {
        serde_json::from_str(include_str!("../tests/fixtures/golden.json")).unwrap()
    }

    #[test]
    fn binds_match_python() {
        let want: Vec<(String, String)> = golden()["binds"]
            .as_array()
            .unwrap()
            .iter()
            .map(|b| (b[0].as_str().unwrap().to_string(), b[1].as_str().unwrap().to_string()))
            .collect();
        let got = parse_binds(include_str!("../tests/fixtures/binds.lua"));
        assert_eq!(got.len(), want.len());
        for (g, w) in got.iter().zip(&want) {
            assert_eq!(g, w);
        }
    }

    #[test]
    fn autostart_matches_python() {
        let text = include_str!("../tests/fixtures/autostart.lua");
        let got = parse_autostart(text);
        let want = golden()["auto"].as_array().unwrap().clone();
        assert_eq!(got.len(), want.len());
        for (g, w) in got.iter().zip(&want) {
            assert_eq!(g.idx as i64, w["idx"].as_i64().unwrap());
            assert_eq!(g.enabled, w["enabled"].as_bool().unwrap());
            assert_eq!(g.text, w["text"].as_str().unwrap());
            assert_eq!(g.protected, w["protected"].as_bool().unwrap());
        }
    }

    #[test]
    fn autostart_toggle_roundtrip() {
        let text = include_str!("../tests/fixtures/autostart.lua");
        let item = parse_autostart(text).into_iter().find(|i| i.enabled && !i.protected).unwrap();
        let off = set_autostart(text, item.idx, false);
        assert!(!parse_autostart(&off).iter().find(|i| i.idx == item.idx).unwrap().enabled);
        assert_eq!(set_autostart(&off, item.idx, true), text);
    }

    #[test]
    fn numbers_match_python() {
        let m = serde_json::json!([
            {"name":"eDP-1","width":1920,"height":1080,"refreshRate":60.008,"scale":1.0},
            {"name":"HDMI-A-1","width":2560,"height":1440,"refreshRate":143.9,"scale":1.25}
        ]);
        assert_eq!(monitors_summary(&m), ["eDP-1  1920x1080@60Hz  scale 1", "HDMI-A-1  2560x1440@144Hz  scale 1.25"]);
        let sizes: Vec<String> = [0.0, 512.0, 1536.0, 5.0 * 1024f64.powi(3), 3.0 * 1024f64.powi(5)].iter().map(|n| human_size(*n)).collect();
        assert_eq!(sizes, ["0 B", "512 B", "1.5 KiB", "5.0 GiB", "3.0 PiB"]);
        let durs: Vec<String> = [59.0, 3700.0, 90000.0].iter().map(|s| human_duration(*s)).collect();
        assert_eq!(durs, ["0m", "1h 1m", "1d 1h"]);
    }

    #[test]
    fn snapshot_is_sane() {
        let s = system_snapshot();
        assert!(s.ram.total > 0.0 && s.ram.fraction <= 1.0 && s.cores >= 1 && s.processes > 0);
    }
}
