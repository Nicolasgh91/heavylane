//! TOML 1.0, sin fechas: ninguna clave de Heavylane las usa.

use std::collections::BTreeMap;

use crate::error::{Error, Result};

const MAX_DEPTH: usize = 64;

#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Str(String),
    Int(i64),
    Float(f64),
    Bool(bool),
    Array(Vec<Value>),
    Table(Table),
    /// Viene de `[[nombre]]`: se le pueden sumar elementos.
    Tables(Vec<Table>),
}

impl Value {
    /// Los elementos, vengan de `[…]` o de `[[nombre]]`.
    #[must_use]
    pub fn items(&self) -> Option<Vec<Self>> {
        match self {
            Self::Array(items) => Some(items.clone()),
            Self::Tables(tables) => Some(tables.iter().cloned().map(Self::Table).collect()),
            _ => None,
        }
    }
}

/// Cómo nació una tabla. De eso depende si se la puede volver a abrir.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
enum Origin {
    /// Apareció en el camino de otra: `a` en `[a.b]`.
    #[default]
    Implicit,
    Header,
    Dotted,
    Inline,
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct Table {
    pub entries: BTreeMap<String, Value>,
    origin: Origin,
}

/// Lee un documento entero.
pub fn parse(text: &str) -> Result<Table> {
    let text = text.replace("\r\n", "\n");
    let mut parser = Parser { text: &text, at: 0 };
    let mut root = Table { origin: Origin::Header, ..Table::default() };
    let mut section: Vec<String> = Vec::new();
    loop {
        parser.blank()?;
        match parser.peek() {
            None => return Ok(root),
            Some(b'[') => section = parser.header(&mut root)?,
            Some(_) => {
                let key = parser.key()?;
                parser.expect(b'=')?;
                parser.space();
                let value = parser.value(0)?;
                insert(open(&mut root, &section)?, &key, value)?;
            }
        }
        parser.end_of_line()?;
    }
}

fn duplicate(name: &str) -> Error {
    Error::new(format!("key already defined: {name}"))
}

/// Baja por un camino de encabezado. Lo que falta nace implícito.
fn open<'t>(mut table: &'t mut Table, path: &[String]) -> Result<&'t mut Table> {
    for name in path {
        let next = table.entries.entry(name.clone()).or_insert_with(|| Value::Table(Table::default()));
        table = match next {
            Value::Table(inner) if inner.origin != Origin::Inline => inner,
            Value::Tables(tables) => tables.last_mut().ok_or_else(|| duplicate(name))?,
            _ => return Err(duplicate(name)),
        };
    }
    Ok(table)
}

/// Pone `a.b.c = valor` adentro de una tabla.
fn insert(mut table: &mut Table, key: &[String], value: Value) -> Result<()> {
    let Some((last, path)) = key.split_last() else {
        return Err(Error::new("empty key"));
    };
    for name in path {
        let next = table.entries.entry(name.clone()).or_insert_with(|| Value::Table(Table::default()));
        table = match next {
            Value::Table(inner) if matches!(inner.origin, Origin::Implicit | Origin::Dotted) => inner,
            _ => return Err(duplicate(name)),
        };
        table.origin = Origin::Dotted;
    }
    if table.entries.contains_key(last) {
        return Err(duplicate(last));
    }
    table.entries.insert(last.clone(), value);
    Ok(())
}

fn close(value: &mut Value) {
    if let Value::Table(table) = value {
        table.origin = Origin::Inline;
        table.entries.values_mut().for_each(close);
    }
}

struct Parser<'a> {
    text: &'a str,
    at: usize,
}

impl Parser<'_> {
    fn peek(&self) -> Option<u8> {
        self.text.as_bytes().get(self.at).copied()
    }

    fn rest(&self) -> &str {
        &self.text[self.at..]
    }

    fn eat(&mut self, token: &str) -> bool {
        let found = self.rest().starts_with(token);
        if found {
            self.at += token.len();
        }
        found
    }

    fn fail<T>(&self, what: &str) -> Result<T> {
        // En bytes: un escape inválido puede dejar la posición en medio de una letra.
        let line = self.text.as_bytes()[..self.at].iter().filter(|byte| **byte == b'\n').count() + 1;
        Err(Error::new(format!("{what} at line {line}")))
    }

    fn expect(&mut self, byte: u8) -> Result<()> {
        self.space();
        if self.peek() == Some(byte) {
            self.at += 1;
            return Ok(());
        }
        self.fail(&format!("expected '{}'", char::from(byte)))
    }

    fn space(&mut self) {
        while matches!(self.peek(), Some(b' ' | b'\t')) {
            self.at += 1;
        }
    }

    fn comment(&mut self) -> Result<()> {
        if self.peek() != Some(b'#') {
            return Ok(());
        }
        while let Some(byte) = self.peek().filter(|byte| *byte != b'\n') {
            if byte != b'\t' && byte.is_ascii_control() {
                return self.fail("control character");
            }
            self.at += 1;
        }
        Ok(())
    }

    /// Espacios, saltos de línea y comentarios.
    fn blank(&mut self) -> Result<()> {
        loop {
            self.space();
            self.comment()?;
            if !self.eat("\n") {
                return Ok(());
            }
        }
    }

    fn end_of_line(&mut self) -> Result<()> {
        self.space();
        self.comment()?;
        if self.peek().is_none() || self.eat("\n") {
            return Ok(());
        }
        self.fail("expected end of line")
    }

    fn key(&mut self) -> Result<Vec<String>> {
        let mut parts = Vec::new();
        loop {
            self.space();
            parts.push(match self.peek() {
                Some(b'"') => self.basic()?,
                Some(b'\'') => self.literal()?,
                _ => {
                    let start = self.at;
                    while matches!(self.peek(), Some(b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'_' | b'-')) {
                        self.at += 1;
                    }
                    if self.at == start {
                        return self.fail("invalid key");
                    }
                    self.text[start..self.at].to_owned()
                }
            });
            self.space();
            if !self.eat(".") {
                return Ok(parts);
            }
        }
    }

    fn header(&mut self, root: &mut Table) -> Result<Vec<String>> {
        let many = self.eat("[[");
        if !many {
            self.at += 1;
        }
        let path = self.key()?;
        if !self.eat(if many { "]]" } else { "]" }) {
            return self.fail("expected ']'");
        }
        let Some((last, parents)) = path.split_last() else {
            return self.fail("empty key");
        };
        let parent = open(root, parents)?;
        if many {
            let list = parent.entries.entry(last.clone()).or_insert_with(|| Value::Tables(Vec::new()));
            let Value::Tables(tables) = list else {
                return Err(duplicate(last));
            };
            tables.push(Table { origin: Origin::Header, ..Table::default() });
        } else {
            let item = parent.entries.entry(last.clone()).or_insert_with(|| Value::Table(Table::default()));
            match item {
                Value::Table(table) if table.origin == Origin::Implicit => table.origin = Origin::Header,
                _ => return Err(duplicate(last)),
            }
        }
        Ok(path)
    }

    fn value(&mut self, depth: usize) -> Result<Value> {
        if depth > MAX_DEPTH {
            return self.fail("too many levels");
        }
        match self.peek() {
            Some(b'"') if self.eat("\"\"\"") => self.multiline(true).map(Value::Str),
            Some(b'\'') if self.eat("'''") => self.multiline(false).map(Value::Str),
            Some(b'"') => self.basic().map(Value::Str),
            Some(b'\'') => self.literal().map(Value::Str),
            Some(b'[') => self.array(depth),
            Some(b'{') => self.inline(depth),
            _ => self.scalar(),
        }
    }

    fn array(&mut self, depth: usize) -> Result<Value> {
        self.at += 1;
        let mut items = Vec::new();
        loop {
            self.blank()?;
            if self.eat("]") {
                return Ok(Value::Array(items));
            }
            let mut item = self.value(depth + 1)?;
            close(&mut item);
            items.push(item);
            self.blank()?;
            if !self.eat(",") {
                if self.eat("]") {
                    return Ok(Value::Array(items));
                }
                return self.fail("expected ',' or ']'");
            }
        }
    }

    fn inline(&mut self, depth: usize) -> Result<Value> {
        self.at += 1;
        let mut table = Table::default();
        self.space();
        if !self.eat("}") {
            loop {
                let key = self.key()?;
                self.expect(b'=')?;
                self.space();
                let value = self.value(depth + 1)?;
                insert(&mut table, &key, value)?;
                self.space();
                if self.eat("}") {
                    break;
                }
                if !self.eat(",") {
                    return self.fail("expected ',' or '}'");
                }
            }
        }
        let mut value = Value::Table(table);
        close(&mut value);
        Ok(value)
    }

    fn scalar(&mut self) -> Result<Value> {
        let start = self.at;
        while matches!(self.peek(), Some(byte) if byte.is_ascii_alphanumeric() || b"+-_.:".contains(&byte)) {
            self.at += 1;
        }
        let word = &self.text[start..self.at];
        let value = match word {
            "true" => Some(Value::Bool(true)),
            "false" => Some(Value::Bool(false)),
            _ => number(word),
        };
        match value {
            Some(value) => Ok(value),
            None => self.fail("invalid value"),
        }
    }

    fn literal(&mut self) -> Result<String> {
        self.at += 1;
        let start = self.at;
        while let Some(byte) = self.peek() {
            if byte == b'\'' {
                self.at += 1;
                return Ok(self.text[start..self.at - 1].to_owned());
            }
            if byte != b'\t' && byte.is_ascii_control() {
                break;
            }
            self.at += 1;
        }
        self.fail("unterminated string")
    }

    fn basic(&mut self) -> Result<String> {
        self.at += 1;
        let mut out = String::new();
        while let Some(char) = self.rest().chars().next() {
            if char != '\t' && char.is_ascii_control() {
                break;
            }
            self.at += char.len_utf8();
            match char {
                '"' => return Ok(out),
                '\\' => out.push(self.escape()?),
                _ => out.push(char),
            }
        }
        self.fail("unterminated string")
    }

    fn escape(&mut self) -> Result<char> {
        let Some(letter) = self.peek() else {
            return self.fail("unterminated string");
        };
        self.at += 1;
        let size = match letter {
            b'b' => return Ok('\u{8}'),
            b't' => return Ok('\t'),
            b'n' => return Ok('\n'),
            b'f' => return Ok('\u{c}'),
            b'r' => return Ok('\r'),
            b'"' => return Ok('"'),
            b'\\' => return Ok('\\'),
            b'u' => 4,
            b'U' => 8,
            _ => return self.fail("invalid escape"),
        };
        let char = self
            .text
            .get(self.at..self.at + size)
            .filter(|digits| digits.bytes().all(|byte| byte.is_ascii_hexdigit()))
            .and_then(|digits| u32::from_str_radix(digits, 16).ok())
            .and_then(char::from_u32);
        match char {
            Some(char) => {
                self.at += size;
                Ok(char)
            }
            None => self.fail("invalid escape"),
        }
    }

    /// El contenido entre tres comillas. Con `escapes` son dobles.
    fn multiline(&mut self, escapes: bool) -> Result<String> {
        let (quote, end) = if escapes { ('"', "\"\"\"") } else { ('\'', "'''") };
        let _ = self.eat("\n");
        let mut out = String::new();
        loop {
            if self.eat(end) {
                // Hasta dos comillas pegadas al cierre son parte del texto.
                for _ in 0..2 {
                    if self.rest().starts_with(quote) {
                        self.at += 1;
                        out.push(quote);
                    }
                }
                return Ok(out);
            }
            let Some(char) = self.rest().chars().next() else {
                return self.fail("unterminated string");
            };
            if char != '\t' && char != '\n' && char.is_ascii_control() {
                return self.fail("control character");
            }
            self.at += char.len_utf8();
            if !escapes || char != '\\' {
                out.push(char);
                continue;
            }
            // Una barra al final de la línea se come los espacios que siguen.
            let line = self.rest().split('\n').next().unwrap_or("");
            if line.trim_matches([' ', '\t']).is_empty() && self.rest().len() > line.len() {
                while matches!(self.peek(), Some(b' ' | b'\t' | b'\n')) {
                    self.at += 1;
                }
            } else {
                out.push(self.escape()?);
            }
        }
    }
}

/// Los guiones bajos solo van entre dos dígitos.
fn without_underscores(text: &str, digit: fn(&u8) -> bool) -> Option<String> {
    let bytes = text.as_bytes();
    for (index, byte) in bytes.iter().enumerate() {
        if *byte == b'_' {
            let before = index.checked_sub(1).and_then(|at| bytes.get(at));
            let after = bytes.get(index + 1);
            if !before.is_some_and(digit) || !after.is_some_and(digit) {
                return None;
            }
        }
    }
    Some(text.replace('_', ""))
}

fn number(word: &str) -> Option<Value> {
    for (prefix, radix) in [("0x", 16), ("0o", 8), ("0b", 2)] {
        if let Some(digits) = word.strip_prefix(prefix) {
            let digits = without_underscores(digits, u8::is_ascii_hexdigit)?;
            if digits.starts_with(['+', '-']) {
                return None;
            }
            return i64::from_str_radix(&digits, radix).ok().map(Value::Int);
        }
    }
    let unsigned = word.strip_prefix(['+', '-']).unwrap_or(word);
    match unsigned {
        "inf" if word.starts_with('-') => return Some(Value::Float(f64::NEG_INFINITY)),
        "inf" => return Some(Value::Float(f64::INFINITY)),
        "nan" => return Some(Value::Float(f64::NAN)),
        _ => {}
    }
    let clean = without_underscores(unsigned, u8::is_ascii_digit)?;
    let (mantissa, exponent) = match clean.split_once(['e', 'E']) {
        Some((mantissa, exponent)) => (mantissa, Some(exponent)),
        None => (clean.as_str(), None),
    };
    let (whole, fraction) = match mantissa.split_once('.') {
        Some((whole, fraction)) => (whole, Some(fraction)),
        None => (mantissa, None),
    };
    let digits = |text: &str| !text.is_empty() && text.bytes().all(|byte| byte.is_ascii_digit());
    if !digits(whole) || (whole.len() > 1 && whole.starts_with('0')) || !fraction.is_none_or(digits) {
        return None;
    }
    if !exponent.is_none_or(|text| digits(text.strip_prefix(['+', '-']).unwrap_or(text))) {
        return None;
    }
    let signed = if word.starts_with('-') { format!("-{clean}") } else { clean.clone() };
    if fraction.is_none() && exponent.is_none() {
        signed.parse().ok().map(Value::Int)
    } else {
        signed.parse().ok().map(Value::Float)
    }
}

#[cfg(test)]
mod tests {
    use super::{Value, parse};

    #[test]
    fn reads_a_full_config() {
        let text = "version = 1 # uno\n[scheduler]\nslots = 1_0\n[[hook.heavy]]\nargv = [\n 'a', \"b\\n\", # c\n]\n\
                    [[hook.heavy]]\ncommand = \"\"\"\nx\\\n   y\"\"\"\n";
        let table = parse(text).expect("válido");
        let Some(Value::Table(hook)) = table.entries.get("hook") else { panic!("falta hook") };
        let heavy = hook.entries["heavy"].items().expect("lista");
        assert_eq!(heavy.len(), 2);
        let Value::Table(second) = &heavy[1] else { panic!("no es tabla") };
        assert_eq!(second.entries["command"], Value::Str("xy".into()));
    }

    #[test]
    fn rejects_what_is_not_toml() {
        for text in [
            "a",
            "a =",
            "a = 1 b = 2",
            "a = 1\na = 2",
            "[a]\n[a]",
            "a = 01",
            "a = 1__0",
            "a = _1",
            "a = 'x",
            "a = \"\\q\"",
            "a = [1 2]",
            "a = {b = 1,}",
            "a = {b = 1}\n[a.c]",
            "a.b = 1\n[a]",
            "a = 1\n[[a]]",
            "a = []\n[[a]]",
            "= 1",
            "[a\nb = 1",
            "a = 1979-05-27",
            "a = 1\rb = 2",
            "a = \"\u{1}\"",
            "a = {b = 1}\na.c = 2",
        ] {
            assert!(parse(text).is_err(), "{text:?}");
        }
    }

    #[test]
    fn a_bad_escape_before_a_wide_letter_is_an_error() {
        for text in ["a = \"\\😀\"", "a = \"\"\"\\😀\"\"\"", "a = \"\\u00😀\""] {
            assert!(parse(text).is_err(), "{text:?}");
        }
    }

    #[test]
    fn depth_is_bounded() {
        assert!(parse(&format!("a = {}", "[".repeat(100_000))).is_err());
    }
}
