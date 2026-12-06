use std::ffi::OsStr;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// Find an executable in PATH.
pub fn which(name: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path)
        .map(|dir| dir.join(name))
        .find(|candidate| is_executable(candidate))
}

pub fn is_executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(path)
        .map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
        .unwrap_or(false)
}

/// Spawn a detached command whose output is discarded.
pub fn spawn_detached(argv: &[String]) -> anyhow::Result<()> {
    if argv.is_empty() {
        return Ok(());
    }
    Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()?;
    Ok(())
}

/// Open a URI with the user's default handler (or an explicit browser template).
pub fn open_uri(uri: &str, browser: &[String]) -> anyhow::Result<()> {
    if browser.is_empty() {
        crate::util::spawn_detached(&["xdg-open".into(), uri.into()])
    } else {
        let mut argv = browser.to_vec();
        let mut expanded = Vec::with_capacity(argv.len());
        for arg in argv.drain(..) {
            expanded.push(arg.replace("{url}", uri));
        }
        crate::util::spawn_detached(&expanded)
    }
}

pub fn display_path(path: &Path) -> String {
    if let Some(home) = dirs::home_dir() {
        if let Ok(rel) = path.strip_prefix(&home) {
            return format!("~/{}", rel.to_string_lossy());
        }
    }
    path.to_string_lossy().to_string()
}

pub fn file_name(path: &Path) -> String {
    path.file_name()
        .unwrap_or_else(|| OsStr::new("/"))
        .to_string_lossy()
        .to_string()
}
