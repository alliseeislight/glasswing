use anyhow::{Context, Result};
use std::fs;
use std::path::PathBuf;

pub fn config_dir() -> PathBuf {
    dirs::config_dir()
        .unwrap_or_else(|| dirs::home_dir().unwrap_or_default().join(".config"))
        .join("lucent")
}

pub fn data_dir() -> PathBuf {
    dirs::data_local_dir()
        .unwrap_or_else(|| dirs::home_dir().unwrap_or_default().join(".local/share"))
        .join("lucent")
}

/// Runtime socket path. Kept private to the user via XDG_RUNTIME_DIR when available.
pub fn socket_path() -> PathBuf {
    let runtime = dirs::runtime_dir().unwrap_or_else(|| std::env::temp_dir());
    runtime.join(format!("lucent-{}.sock", libc_getuid()))
}

fn libc_getuid() -> u32 {
    // `id -u` is only called once at startup; avoid pulling in libc for this.
    std::process::Command::new("id")
        .arg("-u")
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .and_then(|s| s.trim().parse().ok())
        .unwrap_or(1000)
}

pub fn ensure_dirs() -> Result<()> {
    for dir in [config_dir(), data_dir()] {
        fs::create_dir_all(&dir)
            .with_context(|| format!("creating {}", dir.display()))?;
    }
    Ok(())
}
