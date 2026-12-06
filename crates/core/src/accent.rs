//! Port of accent.py: pick the wallpaper accent from kitty's wallust colours.
use std::{collections::HashMap, fs, path::{Path, PathBuf}};

pub type Rgb = (u8, u8, u8);
pub const DEFAULT: Rgb = (168, 184, 230);

pub fn kitty_path() -> PathBuf {
    crate::home().join(".config/kitty/colors.conf")
}

fn parse(path: &Path) -> HashMap<String, String> {
    let mut cols = HashMap::new();
    let Ok(text) = fs::read_to_string(path) else { return cols };
    for line in text.lines() {
        let mut it = line.split_whitespace();
        let (Some(name), Some(val)) = (it.next(), it.next()) else { continue };
        let digits = name.strip_prefix("color").unwrap_or("");
        if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
            continue;
        }
        if let Some(hex) = val.strip_prefix('#') {
            if hex.len() >= 6 && hex.bytes().take(6).all(|b| b.is_ascii_hexdigit()) {
                cols.insert(name.to_string(), hex[..6].to_string());
            }
        }
    }
    cols
}

fn hex_to_rgb(h: &str) -> Option<Rgb> {
    if h.len() != 6 {
        return None;
    }
    let p = |i: usize| u8::from_str_radix(&h[i..i + 2], 16).ok();
    Some((p(0)?, p(2)?, p(4)?))
}

fn manual() -> Option<Rgb> {
    let text = fs::read_to_string(crate::home().join(".config/glass/settings.json")).ok()?;
    let v: serde_json::Value = serde_json::from_str(&text).ok()?;
    if v.get("accent_mode")?.as_str()? != "manual" {
        return None;
    }
    hex_to_rgb(v.get("accent")?.as_str()?.trim_start_matches('#'))
}

fn rgb_to_hls(r: f64, g: f64, b: f64) -> (f64, f64, f64) {
    let maxc = r.max(g).max(b);
    let minc = r.min(g).min(b);
    let sumc = maxc + minc;
    let rangec = maxc - minc;
    let l = sumc / 2.0;
    if minc == maxc {
        return (0.0, l, 0.0);
    }
    let s = if l <= 0.5 { rangec / sumc } else { rangec / (2.0 - maxc - minc) };
    let (rc, gc, bc) = ((maxc - r) / rangec, (maxc - g) / rangec, (maxc - b) / rangec);
    let h = if r == maxc { bc - gc } else if g == maxc { 2.0 + rc - bc } else { 4.0 + gc - rc };
    ((h / 6.0).rem_euclid(1.0), l, s)
}

fn hls_to_rgb(h: f64, l: f64, s: f64) -> (f64, f64, f64) {
    if s == 0.0 {
        return (l, l, l);
    }
    let m2 = if l <= 0.5 { l * (1.0 + s) } else { l + s - l * s };
    let m1 = 2.0 * l - m2;
    let v = |hue: f64| {
        let hue = hue.rem_euclid(1.0);
        if hue < 1.0 / 6.0 {
            m1 + (m2 - m1) * hue * 6.0
        } else if hue < 0.5 {
            m2
        } else if hue < 2.0 / 3.0 {
            m1 + (m2 - m1) * (2.0 / 3.0 - hue) * 6.0
        } else {
            m1
        }
    };
    (v(h + 1.0 / 3.0), v(h), v(h - 1.0 / 3.0))
}

/// Most colourful palette entry, softened so it never shouts.
pub fn compute(path: &Path) -> Rgb {
    if let Some(m) = manual() {
        return m;
    }
    let cols = parse(path);
    let mut best: Option<(f64, f64, f64)> = None;
    for i in [1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14] {
        let Some(rgb) = cols.get(&format!("color{i}")).and_then(|h| hex_to_rgb(h)) else { continue };
        let (hue, light, sat) = rgb_to_hls(rgb.0 as f64 / 255.0, rgb.1 as f64 / 255.0, rgb.2 as f64 / 255.0);
        let score = sat * (1.0 - (light - 0.5).abs());
        if best.map_or(true, |b| score > b.0) {
            best = Some((score, hue, sat));
        }
    }
    let Some((_, hue, mut sat)) = best else { return DEFAULT };
    sat = sat.min(0.55);
    if sat > 0.20 {
        sat = sat.max(0.35);
    }
    let (r, g, b) = hls_to_rgb(hue, 0.70, sat);
    let q = |v: f64| (v * 255.0).round().clamp(0.0, 255.0) as u8;
    (q(r), q(g), q(b))
}

pub fn defines(rgb: Rgb) -> String {
    let (r, g, b) = rgb;
    format!(
        "@define-color glass_accent rgb({r},{g},{b});\n\
         @define-color glass_accent_soft rgba({r},{g},{b},0.28);\n\
         @define-color glass_accent_mid rgba({r},{g},{b},0.55);\n"
    )
}
