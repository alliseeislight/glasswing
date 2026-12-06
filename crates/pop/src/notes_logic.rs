//! Notes data logic (port of notes_logic.py). No GTK in here, so it is unit-tested.
use serde_json::{json, Value};
use std::{fs, path::PathBuf, time::{SystemTime, UNIX_EPOCH}};

pub const MAX_NOTES: usize = 8;
pub const AUTOSAVE_MS: u64 = 600;

#[derive(Clone, Debug, PartialEq)]
pub struct Note {
    pub title: String,
    pub text: String,
    pub updated: i64,
}

pub fn data_file() -> PathBuf {
    glasswing_core::home().join(".local/share/glass/notes.json")
}

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

pub fn default_notes() -> Vec<Note> {
    vec![Note { title: "Note 1".into(), text: String::new(), updated: now() }]
}

fn parse(text: &str) -> Vec<Note> {
    let Ok(Value::Array(list)) = serde_json::from_str::<Value>(text) else { return default_notes() };
    let out: Vec<Note> = list
        .iter()
        .take(MAX_NOTES)
        .filter_map(|n| {
            let n = n.as_object()?;
            let title = n.get("title").and_then(|v| v.as_str()).unwrap_or("").trim();
            Some(Note {
                title: if title.is_empty() { "Untitled".into() } else { title.into() },
                text: n.get("text").and_then(|v| v.as_str()).unwrap_or("").into(),
                updated: n.get("updated").and_then(|v| v.as_i64()).unwrap_or(0),
            })
        })
        .collect();
    if out.is_empty() { default_notes() } else { out }
}

pub fn load_notes() -> Vec<Note> {
    fs::read_to_string(data_file()).map(|t| parse(&t)).unwrap_or_else(|_| default_notes())
}

pub fn save_notes(notes: &[Note]) -> std::io::Result<()> {
    let path = data_file();
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let list: Vec<Value> = notes.iter().map(|n| json!({"title": n.title, "text": n.text, "updated": n.updated})).collect();
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, serde_json::to_string_pretty(&list).unwrap_or_default() + "\n")?;
    fs::rename(tmp, path)
}

/// Display title, truncated for tab chips.
pub fn title_of(n: &Note) -> String {
    let t = n.title.trim();
    let t = if t.is_empty() { "Untitled" } else { t };
    if t.chars().count() > 28 { t.chars().take(28).collect::<String>() + "…" } else { t.to_string() }
}

/// (words, chars)
pub fn counts(text: &str) -> (usize, usize) {
    (text.split_whitespace().count(), text.chars().count())
}

/// Add a note (keeping only the newest MAX_NOTES); returns the new list and the new note's index.
pub fn add_note(mut notes: Vec<Note>, title: &str, text: &str) -> (Vec<Note>, usize) {
    notes.push(Note { title: title.into(), text: text.into(), updated: now() });
    if notes.len() > MAX_NOTES {
        notes.drain(..notes.len() - MAX_NOTES);
    }
    let last = notes.len() - 1;
    (notes, last)
}

/// Delete the note at `idx`. The last remaining note is never deleted (it is reset instead).
pub fn delete_note(mut notes: Vec<Note>, idx: usize) -> Vec<Note> {
    if notes.len() <= 1 {
        return default_notes();
    }
    if idx < notes.len() {
        notes.remove(idx);
    }
    notes
}

pub fn update_note(mut notes: Vec<Note>, idx: usize, title: Option<&str>, text: Option<&str>) -> Vec<Note> {
    if let Some(n) = notes.get_mut(idx) {
        if let Some(t) = title {
            let t = t.trim();
            n.title = if t.is_empty() { "Untitled".into() } else { t.into() };
        }
        if let Some(t) = text {
            n.text = t.into();
        }
        n.updated = now();
    }
    notes
}

#[allow(dead_code)] // kept (and tested) for a future drag-to-reorder
pub fn reorder_notes(mut notes: Vec<Note>, from: usize, to: usize) -> Vec<Note> {
    if from < notes.len() && to < notes.len() && from != to {
        let n = notes.remove(from);
        notes.insert(to, n);
    }
    notes
}

#[cfg(test)]
mod tests {
    use super::*;

    fn n(t: &str) -> Note {
        Note { title: t.into(), text: String::new(), updated: 0 }
    }

    #[test]
    fn add_update_delete() {
        let notes = default_notes();
        assert_eq!(notes[0].title, "Note 1");
        let (notes, idx) = add_note(notes, "Hello", "World");
        assert_eq!((notes.len(), idx), (2, 1));
        let notes = update_note(notes, 0, None, Some("Updated"));
        assert_eq!(notes[0].text, "Updated");
        assert_eq!(delete_note(notes, 0).len(), 1);
    }

    #[test]
    fn max_notes_and_last_note() {
        let mut notes = default_notes();
        for i in 0..12 {
            notes = add_note(notes, &format!("Note {i}"), "x").0;
        }
        assert_eq!(notes.len(), MAX_NOTES);
        assert_eq!(notes.last().unwrap().title, "Note 11");
        assert_eq!(delete_note(vec![n("only")], 0)[0].title, "Note 1");
    }

    #[test]
    fn reorder_counts_titles() {
        let notes = reorder_notes(vec![n("N0"), n("N1"), n("N2")], 0, 2);
        assert_eq!(notes[2].title, "N0");
        assert_eq!(counts("hello world"), (2, 11));
        assert_eq!(title_of(&n(&"a".repeat(40))).chars().count(), 29);
        assert_eq!(title_of(&n("  ")), "Untitled");
    }

    #[test]
    fn parses_python_written_file() {
        let t = r#"[{"title": " Shopping ", "text": "milk", "updated": 5}, 7, {"text": "x"}]"#;
        let notes = parse(t);
        assert_eq!(notes.len(), 2);
        assert_eq!(notes[0], Note { title: "Shopping".into(), text: "milk".into(), updated: 5 });
        assert_eq!(notes[1].title, "Untitled");
        assert_eq!(parse("not json")[0].title, "Note 1");
    }
}
