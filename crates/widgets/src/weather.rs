//! wttr.in weather (port of parse_wttr / fetch_weather from widgets.py).
use glasswing_core::{home, proc::run};
use serde_json::Value;
use std::{fs, path::PathBuf};

const ICONS: &[(&[i64], &str)] = &[
    (&[113], "󰖙"),
    (&[116], "󰖕"),
    (&[119, 122], "󰖐"),
    (&[143, 248, 260], "󰖑"),
    (&[200, 386, 389, 392, 395], "󰖓"),
    (&[
        179, 182, 185, 227, 230, 281, 284, 311, 314, 317, 320, 323, 326, 329, 332, 335, 338, 350, 362, 365, 368, 371, 374,
        377,
    ], "󰖘"),
];

#[derive(Debug, PartialEq)]
pub struct Weather {
    pub city: String,
    pub temp: i32,
    pub desc: String,
    pub hi: i32,
    pub lo: i32,
    pub icon: &'static str,
}

pub fn icon_for(code: i64) -> &'static str {
    ICONS.iter().find(|(codes, _)| codes.contains(&code)).map_or("󰖗", |(_, g)| g)
}

fn num(v: &Value) -> Option<i32> {
    match v {
        Value::String(s) => s.trim().parse::<f64>().ok().map(|f| f as i32),
        Value::Number(n) => n.as_f64().map(|f| f as i32),
        _ => None,
    }
}

pub fn parse_wttr(data: &Value, units: &str) -> Option<Weather> {
    let cur = data.get("current_condition")?.get(0)?;
    let day = data.get("weather")?.get(0)?;
    let f = if units == "imperial" { "F" } else { "C" };
    let city = data
        .pointer("/nearest_area/0/areaName/0/value")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    let code = cur.get("weatherCode").and_then(num).unwrap_or(0) as i64;
    Some(Weather {
        city,
        temp: num(cur.get(format!("temp_{f}"))?)?,
        desc: cur.pointer("/weatherDesc/0/value")?.as_str()?.to_string(),
        hi: num(day.get(format!("maxtemp{f}"))?)?,
        lo: num(day.get(format!("mintemp{f}"))?)?,
        icon: icon_for(code),
    })
}

fn cache_path() -> PathBuf {
    home().join(".cache/glass/weather.json")
}

/// Live fetch (cached to disk); falls back to the last cached copy when offline.
pub fn fetch(units: &str) -> Option<Weather> {
    let url = std::env::var("GLASS_WTTR_URL").unwrap_or_else(|_| "https://wttr.in/?format=j1".into());
    let raw = run(&["curl", "-fsSL", "-m", "10", "-A", "curl/8", &url]);
    if let Ok(data) = serde_json::from_str::<Value>(&raw) {
        let path = cache_path();
        if let Some(dir) = path.parent() {
            let _ = fs::create_dir_all(dir);
        }
        let _ = fs::write(&path, &raw);
        return parse_wttr(&data, units);
    }
    let cached = fs::read_to_string(cache_path()).ok()?;
    parse_wttr(&serde_json::from_str(&cached).ok()?, units)
}

#[cfg(test)]
mod tests {
    use super::*;

    const SAMPLE: &str = r#"{"current_condition":[{"temp_C":"21","temp_F":"70","weatherCode":"116",
      "weatherDesc":[{"value":"Partly cloudy"}]}],
      "weather":[{"maxtempC":"24","mintempC":"15","maxtempF":"75","mintempF":"59"}],
      "nearest_area":[{"areaName":[{"value":"Nairobi"}]}]}"#;

    #[test]
    fn parses_metric_and_imperial() {
        let v: Value = serde_json::from_str(SAMPLE).unwrap();
        let w = parse_wttr(&v, "metric").unwrap();
        assert_eq!((w.city.as_str(), w.temp, w.hi, w.lo, w.icon), ("Nairobi", 21, 24, 15, "󰖕"));
        assert_eq!(w.desc, "Partly cloudy");
        let f = parse_wttr(&v, "imperial").unwrap();
        assert_eq!((f.temp, f.hi, f.lo), (70, 75, 59));
    }

    #[test]
    fn icons_and_bad_data() {
        assert_eq!(icon_for(113), "󰖙");
        assert_eq!(icon_for(389), "󰖓");
        assert_eq!(icon_for(326), "󰖘");
        assert_eq!(icon_for(999), "󰖗");
        assert!(parse_wttr(&serde_json::json!({}), "metric").is_none());
    }
}
