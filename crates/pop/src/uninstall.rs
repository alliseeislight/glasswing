//! Find what owns an app, preview a complete removal, and do it (pacman / Flatpak / local shortcut).
//! Nothing here touches a package unless the user confirmed in the launcher first.
use glasswing_core::{home, proc};
use std::{fs, path::{Path, PathBuf}};

/// Packages that make up the desktop itself: never removable from the launcher.
const PROTECTED_PKGS: &[&str] = &[
    "hyprland", "waybar", "swaync", "hyprlock", "hypridle", "sddm", "networkmanager", "pipewire", "wireplumber",
    "xdg-desktop-portal-hyprland", "polkit-gnome", "pacman", "base", "linux", "linux-firmware", "systemd", "glibc",
    "bash", "fish", "gtk4", "gtk4-layer-shell", "glasswing",
];

/// Folder names that are never deleted as "app data" (shell and system config).
const PROTECTED_DIRS: &[&str] = &[
    "glass", "glasswing", "hypr", "waybar", "swaync", "wlogout", "wallust", "waypaper", "systemd", "dconf", "pulse",
    "pipewire", "gnupg", "ssh", "fish", "bash", "git", "gtk-3.0", "gtk-4.0", "environment.d", "autostart", "menus",
];

#[derive(Debug, PartialEq, Clone)]
pub enum Source {
    Pacman(String),
    Flatpak { id: String, system: bool },
    Local(PathBuf),
    Unknown,
}

impl Source {
    pub fn label(&self) -> String {
        match self {
            Source::Pacman(p) => format!("{p} (pacman)"),
            Source::Flatpak { id, .. } => format!("{id} (Flatpak)"),
            Source::Local(_) => "a shortcut in your home folder".into(),
            Source::Unknown => "unknown".into(),
        }
    }
}

#[derive(Debug, Clone)]
pub struct Plan {
    pub source: Source,
    /// other packages that go with it (dependencies nothing else needs)
    pub also: Vec<String>,
    /// the app's own settings / cache / data folders that exist right now
    pub leftovers: Vec<PathBuf>,
    /// why it can't be removed (None = go ahead)
    pub blocked: Option<String>,
}

pub fn valid_name(n: &str) -> bool {
    n.len() >= 3
        && !n.starts_with('.')
        && n.chars().all(|c| c.is_ascii_alphanumeric() || "._+@-".contains(c))
        && !PROTECTED_DIRS.contains(&n.to_lowercase().as_str())
}

fn data_bases() -> Vec<PathBuf> {
    let h = home();
    vec![h.join(".config"), h.join(".local/share"), h.join(".cache"), h.join(".local/state")]
}

/// Existing folders named exactly like the app (symlinks are never followed or listed).
pub fn leftovers(names: &[String], bases: &[PathBuf]) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = Vec::new();
    for base in bases {
        for n in names.iter().filter(|n| valid_name(n)) {
            let p = base.join(n);
            if fs::symlink_metadata(&p).map_or(false, |m| m.is_dir()) && !out.contains(&p) {
                out.push(p);
            }
        }
    }
    out
}

pub fn detect(file: Option<&Path>, desktop_id: &str) -> Source {
    let Some(file) = file else { return Source::Unknown };
    let s = file.to_string_lossy();
    if s.contains("/flatpak/exports/") {
        return Source::Flatpak { id: desktop_id.trim_end_matches(".desktop").to_string(), system: s.starts_with("/var/lib/flatpak") };
    }
    if file.starts_with(home().join(".local/share/applications")) {
        return Source::Local(file.to_path_buf());
    }
    match proc::run(&["pacman", "-Qo", "-q", &s]).lines().next().map(str::trim) {
        Some(pkg) if !pkg.is_empty() => Source::Pacman(pkg.to_string()),
        _ => Source::Unknown,
    }
}

pub fn plan(file: Option<&Path>, desktop_id: &str, wm_class: Option<&str>) -> Plan {
    let source = detect(file, desktop_id);
    let id_base = desktop_id.trim_end_matches(".desktop").to_string();
    let mut plan = Plan { source: source.clone(), also: vec![], leftovers: vec![], blocked: None };
    match &source {
        Source::Pacman(pkg) => {
            if PROTECTED_PKGS.contains(&pkg.as_str()) {
                plan.blocked = Some(format!("{pkg} is part of your desktop, so it can't be removed from here."));
                return plan;
            }
            let (code, out) = proc::run_rc(&["pacman", "-Rns", "--print", "--print-format", "%n", pkg], 30);
            if code != 0 {
                let why = out.lines().map(str::trim).find(|l| l.contains("error") || l.contains("required")).unwrap_or("pacman refused");
                plan.blocked = Some(format!("Other packages still need it ({why})."));
                return plan;
            }
            plan.also = out.lines().map(str::trim).filter(|l| !l.is_empty() && l != pkg).map(String::from).collect();
            let mut names = vec![pkg.clone(), id_base];
            names.extend(wm_class.map(|w| w.to_lowercase()));
            plan.leftovers = leftovers(&names, &data_bases());
        }
        Source::Flatpak { id, .. } => {
            let p = home().join(".var/app").join(id);
            if p.is_dir() {
                plan.leftovers.push(p);
            }
        }
        Source::Local(_) => {}
        Source::Unknown => {
            plan.blocked = Some("I can't tell how this app was installed, so I won't touch it.".into());
        }
    }
    plan
}

fn last_lines(out: &str, n: usize) -> String {
    let v: Vec<&str> = out.lines().map(str::trim).filter(|l| !l.is_empty()).collect();
    v[v.len().saturating_sub(n)..].join("\n")
}

/// Remove the app; `delete_data` also deletes its settings/cache folders.
pub fn execute(plan: &Plan, delete_data: bool) -> Result<String, String> {
    match &plan.source {
        Source::Pacman(pkg) => {
            let (code, out) = proc::run_rc(&["pkexec", "pacman", "-Rns", "--noconfirm", pkg], 900);
            if code == 126 || code == 127 {
                return Err("Cancelled: no permission was given.".into());
            }
            if code != 0 {
                return Err(last_lines(&out, 3));
            }
            if delete_data {
                for p in &plan.leftovers {
                    if fs::symlink_metadata(p).map_or(false, |m| m.is_dir()) {
                        let _ = fs::remove_dir_all(p);
                    }
                }
            }
            Ok(format!("Removed {pkg}"))
        }
        Source::Flatpak { id, .. } => {
            let mut args = vec!["flatpak", "uninstall", "-y"];
            if delete_data {
                args.push("--delete-data");
            }
            args.push(id);
            let (code, out) = proc::run_rc(&args, 900);
            if code != 0 {
                return Err(last_lines(&out, 3));
            }
            let _ = proc::run_rc(&["flatpak", "uninstall", "-y", "--unused"], 300);
            Ok(format!("Removed {id}"))
        }
        Source::Local(f) => fs::remove_file(f).map(|_| "Removed the shortcut".to_string()).map_err(|e| e.to_string()),
        Source::Unknown => Err("Not removable".into()),
    }
}

/// Packages installed as dependencies that nothing needs any more.
pub fn orphans() -> Vec<String> {
    proc::run(&["pacman", "-Qdtq"]).lines().map(str::trim).filter(|l| !l.is_empty()).map(String::from).collect()
}

pub fn remove_orphans(list: &[String]) -> Result<String, String> {
    let mut args = vec!["pkexec", "pacman", "-Rns", "--noconfirm"];
    args.extend(list.iter().map(String::as_str));
    let (code, out) = proc::run_rc(&args, 900);
    if code == 126 || code == 127 {
        return Err("Cancelled: no permission was given.".into());
    }
    if code != 0 {
        return Err(last_lines(&out, 3));
    }
    Ok(format!("Removed {} unused package{}", list.len(), if list.len() == 1 { "" } else { "s" }))
}

// ---------------------------------------------------------------- app info
pub fn parse_kv(text: &str) -> Vec<(String, String)> {
    text.lines()
        .filter_map(|l| {
            if l.starts_with(' ') {
                return None; // continuation line of the previous value
            }
            let (k, v) = l.split_once(':')?;
            let (k, v) = (k.trim(), v.trim());
            (!k.is_empty() && !v.is_empty() && v != "None").then(|| (k.to_string(), v.to_string()))
        })
        .collect()
}

/// A few friendly rows for the App info page.
pub fn info_rows(source: &Source) -> Vec<(String, String)> {
    let (text, keys): (String, &[(&str, &str)]) = match source {
        Source::Pacman(pkg) => (
            proc::run(&["pacman", "-Qi", pkg]),
            &[("Version", "Version"), ("Installed Size", "Size"), ("Install Date", "Installed"), ("URL", "Website"), ("Required By", "Needed by"), ("Licenses", "License")],
        ),
        Source::Flatpak { id, .. } => (proc::run(&["flatpak", "info", id]), &[("Version", "Version"), ("Origin", "From"), ("Installed", "Size"), ("Date", "Updated")]),
        _ => (String::new(), &[]),
    };
    let kv = parse_kv(&text);
    let mut rows = vec![("Installed by".to_string(), source.label())];
    for (k, label) in keys {
        if let Some((_, v)) = kv.iter().find(|(kk, _)| kk == k) {
            rows.push((label.to_string(), v.clone()));
        }
    }
    rows
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_are_checked() {
        assert!(valid_name("discord") && valid_name("google-chrome") && valid_name("obsidian"));
        assert!(!valid_name("ab") && !valid_name(".config") && !valid_name("../etc") && !valid_name("a/b"));
        assert!(!valid_name("hypr") && !valid_name("Glass") && !valid_name("waybar") && !valid_name("ssh"));
    }

    #[test]
    fn leftovers_only_real_dirs_never_symlinks() {
        let tmp = std::env::temp_dir().join(format!("gw-left-{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(tmp.join("cfg/discord")).unwrap();
        fs::create_dir_all(tmp.join("cfg/hypr")).unwrap();
        fs::create_dir_all(tmp.join("elsewhere")).unwrap();
        std::os::unix::fs::symlink(tmp.join("elsewhere"), tmp.join("cfg/linked")).unwrap();
        let names: Vec<String> = ["discord", "hypr", "linked", "missing", "discord"].iter().map(|s| s.to_string()).collect();
        let found = leftovers(&names, &[tmp.join("cfg")]);
        assert_eq!(found, vec![tmp.join("cfg/discord")]);
        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn detects_flatpak_and_local_by_path() {
        let fp = detect(Some(Path::new("/var/lib/flatpak/exports/share/applications/org.gimp.GIMP.desktop")), "org.gimp.GIMP.desktop");
        assert_eq!(fp, Source::Flatpak { id: "org.gimp.GIMP".into(), system: true });
        let user = home().join(".local/share/flatpak/exports/share/applications/com.x.Y.desktop");
        assert_eq!(detect(Some(&user), "com.x.Y.desktop"), Source::Flatpak { id: "com.x.Y".into(), system: false });
        assert_eq!(detect(None, "x.desktop"), Source::Unknown);
    }

    #[test]
    fn parses_pacman_qi() {
        let sample = "Name            : discord\nVersion         : 0.0.70-1\nDescription     : All-in-one chat\nInstalled Size  : 215.69 MiB\nRequired By     : None\nOptional Deps   : a\n                  b\n";
        let kv = parse_kv(sample);
        assert!(kv.contains(&("Version".to_string(), "0.0.70-1".to_string())));
        assert!(kv.contains(&("Installed Size".to_string(), "215.69 MiB".to_string())));
        assert!(!kv.iter().any(|(k, _)| k == "Required By")); // "None" is dropped
        assert_eq!(kv.iter().filter(|(k, _)| k == "Optional Deps").count(), 1);
    }

    #[test]
    fn removal_runs_the_right_command_and_respects_the_data_switch() {
        use std::os::unix::fs::PermissionsExt;
        let tmp = std::env::temp_dir().join(format!("gw-exec-{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(tmp.join("bin")).unwrap();
        fs::create_dir_all(tmp.join("data/discord")).unwrap();
        let log = tmp.join("args.txt");
        // fake pkexec: record the arguments, succeed unless FAIL exists
        let script = format!("#!/bin/sh\necho \"$@\" >> {}\n[ -e {} ] && echo 'error: nope' && exit 1\nexit 0\n", log.display(), tmp.join("FAIL").display());
        fs::write(tmp.join("bin/pkexec"), script).unwrap();
        fs::set_permissions(tmp.join("bin/pkexec"), fs::Permissions::from_mode(0o755)).unwrap();
        std::env::set_var("PATH", format!("{}:{}", tmp.join("bin").display(), std::env::var("PATH").unwrap_or_default()));

        let plan = Plan { source: Source::Pacman("discord".into()), also: vec![], leftovers: vec![tmp.join("data/discord")], blocked: None };
        // switch off: package removed, data kept
        assert_eq!(execute(&plan, false), Ok("Removed discord".to_string()));
        assert!(tmp.join("data/discord").exists());
        assert_eq!(fs::read_to_string(&log).unwrap().trim(), "pacman -Rns --noconfirm discord");
        // switch on: data folder deleted too
        assert!(execute(&plan, true).is_ok());
        assert!(!tmp.join("data/discord").exists());
        // a failed removal returns the error and deletes nothing
        fs::create_dir_all(tmp.join("data/discord")).unwrap();
        fs::write(tmp.join("FAIL"), "").unwrap();
        assert!(execute(&plan, true).unwrap_err().contains("nope"));
        assert!(tmp.join("data/discord").exists());
        // unknown / blocked sources are never executed
        let unknown = Plan { source: Source::Unknown, also: vec![], leftovers: vec![], blocked: Some("x".into()) };
        assert!(execute(&unknown, true).is_err());
        let _ = fs::remove_dir_all(&tmp);
    }
}
