//! Small, dependency-free fuzzy matcher tuned for launcher queries.
//!
//! Each query term must appear as a subsequence of the candidate text.
//! Matches at word boundaries, consecutive runs, and the start of the string
//! are rewarded; large gaps are penalised.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Match {
    pub score: i64,
    /// Character (not byte) indices of matched characters in `text`.
    pub positions: Vec<usize>,
}

pub fn fuzzy(query: &str, text: &str) -> Option<Match> {
    let terms: Vec<String> = query.split_whitespace().map(|s| s.to_lowercase()).collect();
    if terms.is_empty() {
        return Some(Match { score: 0, positions: Vec::new() });
    }
    let lowered = text.to_lowercase();
    let chars: Vec<char> = lowered.chars().collect();
    let original: Vec<char> = text.chars().collect();
    let mut total = 0i64;
    let mut positions = Vec::new();

    for term in terms {
        let term_chars: Vec<char> = term.chars().collect();
        let mut cursor = 0usize;
        let mut last: Option<usize> = None;
        let mut score = 0i64;
        let mut found = Vec::new();
        for (i, ch) in term_chars.iter().enumerate() {
            let mut hit = None;
            while cursor < chars.len() {
                if chars[cursor] == *ch {
                    hit = Some(cursor);
                    cursor += 1;
                    break;
                }
                cursor += 1;
            }
            let idx = hit?;
            found.push(idx);
            score += 2;
            if idx == 0 {
                score += 14;
            }
            if is_boundary(&original, idx) {
                score += 8;
            }
            if let Some(prev) = last {
                if idx == prev + 1 {
                    score += 7;
                } else {
                    score -= (idx - prev - 1).min(4) as i64;
                }
            }
            let _ = i;
            last = Some(idx);
        }
        // Prefer compact matches in shorter text.
        score -= (chars.len() / 24).min(6) as i64;
        total += score;
        positions.extend(found);
    }
    positions.sort_unstable();
    positions.dedup();
    Some(Match { score: total, positions })
}

fn is_boundary(text: &[char], idx: usize) -> bool {
    if idx == 0 {
        return true;
    }
    let prev = text[idx - 1];
    let cur = text.get(idx).copied().unwrap_or(' ');
    !prev.is_alphanumeric() || (prev.is_lowercase() && cur.is_uppercase())
}

/// Escape a string for Pango markup and bold the matched characters.
pub fn highlight(text: &str, positions: &[usize]) -> String {
    let mut out = String::new();
    let mut pos = positions.iter().copied().peekable();
    for (i, ch) in text.chars().enumerate() {
        let bold = pos.peek().is_some_and(|p| *p == i);
        if bold {
            pos.next();
        }
        let escaped = match ch {
            '&' => "&amp;",
            '<' => "&lt;",
            '>' => "&gt;",
            '"' => "&quot;",
            _ => {
                if bold {
                    out.push_str("<b>");
                    out.push(ch);
                    out.push_str("</b>");
                } else {
                    out.push(ch);
                }
                continue;
            }
        };
        if bold {
            out.push_str("<b>");
            out.push_str(escaped);
            out.push_str("</b>");
        } else {
            out.push_str(escaped);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn subsequence_matching() {
        let m = fuzzy("fct", "factory.rs").expect("should match");
        assert_eq!(m.score > 0, true);
        assert_eq!(m.positions, vec![0, 2, 3]);
    }

    #[test]
    fn case_insensitive_and_boundary_bonus() {
        let a = fuzzy("gtk", "GTK Window").unwrap().score;
        let b = fuzzy("gtk", "agoatking").unwrap().score;
        assert!(a > b);
    }

    #[test]
    fn multi_term_must_all_match() {
        assert!(fuzzy("foo bar", "bar baz foo").is_some());
        assert!(fuzzy("foo xyz", "bar baz foo").is_none());
    }

    #[test]
    fn highlight_escapes_markup() {
        assert_eq!(highlight("a<b", &[0]), "<b>a</b>&lt;b");
    }
}
