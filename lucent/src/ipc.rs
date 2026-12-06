//! Single-instance control over a Unix socket.

use anyhow::{Context, Result};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::sync::mpsc::{channel, Receiver, Sender};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Command {
    Toggle,
    Show,
    Hide,
    Quit,
}

impl Command {
    fn as_str(self) -> &'static str {
        match self {
            Command::Toggle => "toggle",
            Command::Show => "show",
            Command::Hide => "hide",
            Command::Quit => "quit",
        }
    }
    fn parse(line: &str) -> Option<Self> {
        match line.trim() {
            "toggle" => Some(Command::Toggle),
            "show" => Some(Command::Show),
            "hide" => Some(Command::Hide),
            "quit" => Some(Command::Quit),
            _ => None,
        }
    }
}

/// Start listening. Returns `None` if another instance already owns the socket.
pub fn listen() -> Result<Option<Receiver<Command>>> {
    let path = crate::paths::socket_path();
    let listener = match UnixListener::bind(&path) {
        Ok(l) => l,
        Err(e) if e.kind() == std::io::ErrorKind::AddrInUse => {
            // A live instance owns this socket; a stale file is safe to remove.
            if UnixStream::connect(&path).is_ok() {
                return Ok(None);
            }
            let _ = std::fs::remove_file(&path);
            UnixListener::bind(&path)
                .with_context(|| format!("re-binding stale socket {}", path.display()))?
        }
        Err(e) => return Err(e).with_context(|| format!("binding {}", path.display())),
    };
    let (sender, receiver): (Sender<Command>, Receiver<Command>) = channel();
    std::thread::Builder::new()
        .name("lucent-ipc".into())
        .spawn(move || {
            for stream in listener.incoming().flatten() {
                let mut reader = BufReader::new(stream);
                let mut line = String::new();
                if reader.read_line(&mut line).is_ok() {
                    if let Some(command) = Command::parse(&line) {
                        let _ = sender.send(command);
                    }
                }
            }
        })
        .context("spawning IPC thread")?;
    Ok(Some(receiver))
}

/// Send a command to the running instance.
pub fn send(command: Command) -> Result<()> {
    let path = crate::paths::socket_path();
    let mut stream = UnixStream::connect(&path)
        .with_context(|| format!("connecting to {}", path.display()))?;
    writeln!(stream, "{}", command.as_str())?;
    stream.flush()?;
    Ok(())
}
