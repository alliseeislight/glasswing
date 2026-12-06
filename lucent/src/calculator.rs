//! A tiny safe expression evaluator (no `eval`, no shell).

#[derive(Debug, Clone, PartialEq)]
enum Token {
    Num(f64),
    Ident(String),
    Op(char),
    LParen,
    RParen,
    Comma,
}

fn tokenize(input: &str) -> Option<Vec<Token>> {
    let chars: Vec<char> = input.chars().collect();
    let mut i = 0;
    let mut out = Vec::new();
    while i < chars.len() {
        let c = chars[i];
        if c.is_whitespace() {
            i += 1;
        } else if c.is_ascii_digit() || c == '.' {
            let start = i;
            while i < chars.len() && (chars[i].is_ascii_digit() || chars[i] == '.') {
                i += 1;
            }
            if i < chars.len() && (chars[i] == 'e' || chars[i] == 'E') {
                let save = i;
                i += 1;
                if i < chars.len() && (chars[i] == '+' || chars[i] == '-') {
                    i += 1;
                }
                let exp_start = i;
                while i < chars.len() && chars[i].is_ascii_digit() {
                    i += 1;
                }
                if i == exp_start {
                    i = save;
                }
            }
            let s: String = chars[start..i].iter().collect();
            out.push(Token::Num(s.parse().ok()?));
        } else if c.is_alphabetic() {
            let start = i;
            while i < chars.len() && (chars[i].is_alphanumeric() || chars[i] == '_') {
                i += 1;
            }
            out.push(Token::Ident(chars[start..i].iter().collect()));
        } else if "+-*/%^".contains(c) {
            out.push(Token::Op(c));
            i += 1;
        } else if c == '(' {
            out.push(Token::LParen);
            i += 1;
        } else if c == ')' {
            out.push(Token::RParen);
            i += 1;
        } else if c == ',' {
            out.push(Token::Comma);
            i += 1;
        } else if c == '×' {
            out.push(Token::Op('*'));
            i += 1;
        } else if c == '÷' {
            out.push(Token::Op('/'));
            i += 1;
        } else {
            return None;
        }
    }
    Some(out)
}

struct Parser {
    tokens: Vec<Token>,
    pos: usize,
}

impl Parser {
    fn peek(&self) -> Option<&Token> {
        self.tokens.get(self.pos)
    }
    fn take(&mut self) -> Option<Token> {
        let t = self.tokens.get(self.pos).cloned();
        if t.is_some() {
            self.pos += 1;
        }
        t
    }
    fn eat_op(&mut self, c: char) -> bool {
        if matches!(self.peek(), Some(Token::Op(x)) if *x == c) {
            self.pos += 1;
            true
        } else {
            false
        }
    }
    fn expr(&mut self) -> Option<f64> {
        let mut v = self.term()?;
        loop {
            if self.eat_op('+') {
                v += self.term()?;
            } else if self.eat_op('-') {
                v -= self.term()?;
            } else {
                return Some(v);
            }
        }
    }
    fn term(&mut self) -> Option<f64> {
        let mut v = self.unary()?;
        loop {
            if self.eat_op('*') {
                v *= self.unary()?;
            } else if self.eat_op('/') {
                let rhs = self.unary()?;
                if rhs == 0.0 {
                    return None;
                }
                v /= rhs;
            } else if self.eat_op('%') {
                let rhs = self.unary()?;
                if rhs == 0.0 {
                    return None;
                }
                v %= rhs;
            } else {
                return Some(v);
            }
        }
    }
    fn unary(&mut self) -> Option<f64> {
        if self.eat_op('-') {
            return Some(-self.unary()?);
        }
        if self.eat_op('+') {
            return self.unary();
        }
        self.power()
    }
    fn power(&mut self) -> Option<f64> {
        let base = self.primary()?;
        if self.eat_op('^') {
            Some(base.powf(self.unary()?))
        } else {
            Some(base)
        }
    }
    fn primary(&mut self) -> Option<f64> {
        match self.take()? {
            Token::Num(n) => Some(n),
            Token::Ident(name) => match name.to_lowercase().as_str() {
                "pi" | "π" => Some(std::f64::consts::PI),
                "e" => Some(std::f64::consts::E),
                "tau" => Some(std::f64::consts::TAU),
                func => {
                    if !matches!(self.take(), Some(Token::LParen)) {
                        return None;
                    }
                    let a = self.expr()?;
                    let b = if matches!(self.peek(), Some(Token::Comma)) {
                        self.pos += 1;
                        Some(self.expr()?)
                    } else {
                        None
                    };
                    if !matches!(self.take(), Some(Token::RParen)) {
                        return None;
                    }
                    match (func, b) {
                        ("sqrt", _) => Some(a.sqrt()),
                        ("cbrt", _) => Some(a.cbrt()),
                        ("abs", _) => Some(a.abs()),
                        ("sin", _) => Some(a.sin()),
                        ("cos", _) => Some(a.cos()),
                        ("tan", _) => Some(a.tan()),
                        ("ln", _) => Some(a.ln()),
                        ("log", _) => Some(a.log10()),
                        ("log10", _) => Some(a.log10()),
                        ("exp", _) => Some(a.exp()),
                        ("floor", _) => Some(a.floor()),
                        ("ceil", _) => Some(a.ceil()),
                        ("round", _) => Some(a.round()),
                        ("min", Some(b)) => Some(a.min(b)),
                        ("max", Some(b)) => Some(a.max(b)),
                        ("pow", Some(b)) => Some(a.powf(b)),
                        _ => None,
                    }
                }
            },
            Token::LParen => {
                let v = self.expr()?;
                if matches!(self.take(), Some(Token::RParen)) {
                    Some(v)
                } else {
                    None
                }
            }
            _ => None,
        }
    }
}

pub fn evaluate(expression: &str) -> Option<f64> {
    let tokens = tokenize(expression)?;
    if tokens.is_empty() {
        return None;
    }
    let mut parser = Parser { tokens, pos: 0 };
    let value = parser.expr()?;
    if parser.pos != parser.tokens.len() || !value.is_finite() {
        return None;
    }
    Some(value)
}

/// Decide whether a query looks like a calculation and return the expression.
pub fn expression(query: &str) -> Option<String> {
    let q = query.trim();
    let explicit = q.starts_with('=');
    let body = if explicit { q.trim_start_matches('=').trim() } else { q };
    if body.is_empty() {
        return None;
    }
    let has_digit = body.chars().any(|c| c.is_ascii_digit());
    let has_op = body.chars().any(|c| "+-*/%^×÷()".contains(c))
        || ["sqrt", "sin", "cos", "tan", "ln", "log", "pi", "abs"].iter().any(|f| body.to_lowercase().contains(f));
    if !has_digit || (!explicit && !has_op) {
        return None;
    }
    evaluate(body)?;
    Some(body.to_string())
}

pub fn format_result(value: f64) -> String {
    if value == 0.0 {
        return "0".to_string();
    }
    let abs = value.abs();
    if abs >= 1e12 || abs < 1e-6 {
        let s = format!("{value:.6e}");
        return s.replace("e+", "e").replace("e-0", "e-");
    }
    let s = format!("{value:.10}");
    let trimmed = s.trim_end_matches('0').trim_end_matches('.');
    trimmed.to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arithmetic() {
        assert_eq!(evaluate("2 + 3 * 4"), Some(14.0));
        assert_eq!(evaluate("(2 + 3) * 4"), Some(20.0));
        assert_eq!(evaluate("2^3^2"), Some(512.0));
        assert_eq!(evaluate("-3 + 5"), Some(2.0));
        assert_eq!(evaluate("10 % 3"), Some(1.0));
    }

    #[test]
    fn functions_and_constants() {
        assert_eq!(evaluate("sqrt(16)"), Some(4.0));
        assert!(evaluate("sin(pi/2)").unwrap() - 1.0 < 1e-9);
        assert_eq!(evaluate("max(3, 7)"), Some(7.0));
    }

    #[test]
    fn invalid_expressions() {
        assert_eq!(evaluate("1 / 0"), None);
        assert_eq!(evaluate("2 +"), None);
        assert_eq!(evaluate("hello"), None);
    }

    #[test]
    fn detection() {
        assert_eq!(expression("12*34").as_deref(), Some("12*34"));
        assert_eq!(expression("= 2+2").as_deref(), Some("2+2"));
        assert_eq!(expression("firefox"), None);
    }

    #[test]
    fn formatting() {
        assert_eq!(format_result(408.0), "408");
        assert_eq!(format_result(0.5), "0.5");
    }
}
