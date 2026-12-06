//! Hyprland IPC: cursor position, client list, focus.
use std::{
    io::{Read, Write},
    os::unix::net::UnixStream,
    process::{Command, Stdio},
    sync::atomic::{AtomicUsize, Ordering},
    time::Duration,
};

#[derive(Debug, Clone)]
pub struct Client {
    pub class: String,
    pub address: String,
    pub focus: i64,
}

/// Run a command with a clean environment (no layer-shell preload, no venv).
fn run(args: &[&str]) -> Option<String> {
    let (prog, rest) = args.split_first()?;
    let out = Command::new(prog)
        .args(rest)
        .env_remove("LD_PRELOAD")
        .env_remove("VIRTUAL_ENV")
        .stdin(Stdio::null())
        .output()
        .ok()?;
    Some(String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr))
}

/// Start a program detached, ignoring all output.
pub fn fire(args: &[&str]) {
    if let Some((prog, rest)) = args.split_first() {
        let _ = Command::new(prog)
            .args(rest)
            .env_remove("LD_PRELOAD")
            .env_remove("VIRTUAL_ENV")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn();
    }
}

fn socket_cursor() -> Option<String> {
    let sig = std::env::var("HYPRLAND_INSTANCE_SIGNATURE").ok()?;
    let rt = std::env::var("XDG_RUNTIME_DIR").ok()?;
    let mut s = UnixStream::connect(format!("{rt}/hypr/{sig}/.socket.sock")).ok()?;
    s.set_read_timeout(Some(Duration::from_millis(300))).ok()?;
    s.set_write_timeout(Some(Duration::from_millis(300))).ok()?;
    s.write_all(b"/cursorpos").ok()?;
    let mut buf = [0u8; 128];
    let n = s.read(&mut buf).ok()?;
    Some(String::from_utf8_lossy(&buf[..n]).trim().to_string())
}

pub fn cursor_pos() -> Option<(i32, i32)> {
    let data = socket_cursor().or_else(|| run(&["hyprctl", "cursorpos"]))?;
    let (x, y) = data.trim().split_once(',')?;
    Some((x.trim().parse::<f64>().ok()? as i32, y.trim().parse::<f64>().ok()? as i32))
}

pub fn clients() -> Vec<Client> {
    let Some(text) = run(&["hyprctl", "clients", "-j"]) else { return vec![] };
    let Ok(serde_json::Value::Array(list)) = serde_json::from_str(&text) else { return vec![] };
    list.iter()
        .filter_map(|c| {
            let class = c.get("class")?.as_str()?.trim().to_string();
            let mapped = c.get("mapped").and_then(|v| v.as_bool()).unwrap_or(true);
            let hidden = c.get("hidden").and_then(|v| v.as_bool()).unwrap_or(false);
            if class.is_empty() || !mapped || hidden {
                return None;
            }
            Some(Client {
                class,
                address: c.get("address").and_then(|v| v.as_str()).unwrap_or("").to_string(),
                focus: c.get("focusHistoryID").and_then(|v| v.as_i64()).unwrap_or(99),
            })
        })
        .collect()
}

// Hyprland's Lua dispatch syntax differs between builds: try the likely forms, remember the winner.
const FOCUS_EXPRS: [&str; 3] = [
    "hl.dsp.focus({ window = \"address:ADDR\" })",
    "hl.dsp.window.focus({ window = \"address:ADDR\" })",
    "hl.dsp.focus_window(\"address:ADDR\")",
];
static FOCUS_OK: AtomicUsize = AtomicUsize::new(usize::MAX);

pub fn focus(address: &str) -> bool {
    let mut order: Vec<usize> = (0..FOCUS_EXPRS.len()).collect();
    let known = FOCUS_OK.load(Ordering::Relaxed);
    if known < order.len() {
        order.retain(|&i| i != known);
        order.insert(0, known);
    }
    for i in order {
        let expr = FOCUS_EXPRS[i].replace("ADDR", address);
        if let Some(out) = run(&["hyprctl", "dispatch", &expr]) {
            if out.trim().eq_ignore_ascii_case("ok") {
                FOCUS_OK.store(i, Ordering::Relaxed);
                return true;
            }
        }
    }
    eprintln!("dock: could not focus {address}");
    false
}
