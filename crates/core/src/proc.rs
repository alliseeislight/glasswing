//! Small process helpers (ports of run/fire from glass.py).
use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::time::Duration;

fn cmd(args: &[&str]) -> Option<Command> {
    let (prog, rest) = args.split_first()?;
    let mut c = Command::new(prog);
    c.args(rest).env_remove("LD_PRELOAD").env_remove("VIRTUAL_ENV").stdin(Stdio::null());
    Some(c)
}

/// Run and return stdout ("" on any failure).
pub fn run(args: &[&str]) -> String {
    cmd(args)
        .and_then(|mut c| c.stderr(Stdio::null()).output().ok())
        .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        .unwrap_or_default()
}

/// Start detached, ignore output.
pub fn fire(args: &[&str]) {
    if let Some(mut c) = cmd(args) {
        let _ = c.stdout(Stdio::null()).stderr(Stdio::null()).spawn();
    }
}

/// Run with a timeout; returns (exit code, stdout+stderr). Code 1 and "timeout" if it had to be killed.
pub fn run_rc(args: &[&str], secs: u64) -> (i32, String) {
    let Some(mut c) = cmd(args) else { return (1, String::new()) };
    let Ok(mut child) = c.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() else {
        return (1, "could not start".into());
    };
    let (mut out, mut err) = (child.stdout.take(), child.stderr.take());
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut s = String::new();
        if let Some(o) = out.as_mut() {
            let _ = o.read_to_string(&mut s);
        }
        if let Some(e) = err.as_mut() {
            let _ = e.read_to_string(&mut s);
        }
        let _ = tx.send(s);
    });
    match rx.recv_timeout(Duration::from_secs(secs)) {
        Ok(text) => (child.wait().ok().and_then(|s| s.code()).unwrap_or(1), text),
        Err(_) => {
            let _ = child.kill();
            let _ = child.wait();
            (1, "timeout".into())
        }
    }
}

/// Feed `input` to a program and return its stdout.
pub fn run_input(args: &[&str], input: &[u8]) -> Vec<u8> {
    let Some(mut c) = cmd(args) else { return vec![] };
    let Ok(mut child) = c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() else {
        return vec![];
    };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(input);
    }
    child.wait_with_output().map(|o| o.stdout).unwrap_or_default()
}

/// Feed `input` to a program that may fork into the background (wl-copy); don't wait on its output pipes.
pub fn feed(args: &[&str], input: &[u8]) {
    let Some(mut c) = cmd(args) else { return };
    let Ok(mut child) = c.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null()).spawn() else { return };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(input);
    }
    let _ = child.wait();
}

/// Is `cmd` an executable on PATH?
pub fn which(cmd: &str) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::env::var_os("PATH").map_or(false, |paths| {
        std::env::split_paths(&paths).any(|d| {
            std::fs::metadata(d.join(cmd)).map_or(false, |m| m.is_file() && m.permissions().mode() & 0o111 != 0)
        })
    })
}
