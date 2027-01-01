//! Muestra cómo lee Heavylane cada formato. Lo usa `tests/contract/test_formats.py`
//! para comparar contra Python.
//!
//! Cada línea de entrada es `<formato> <datos en hexadecimal>`.

use std::fmt::Write as _;
use std::io::{BufRead, Write, stdin, stdout};

use heavylane::encoding::{json, sha256, toml};

fn tagged(out: &mut String, tag: &str, value: &str) {
    let _ = write!(out, "[\"{tag}\",{value}]");
}

fn text(value: &str) -> String {
    let mut out = String::new();
    json::write_string(&mut out, value);
    out
}

fn list<T>(items: impl Iterator<Item = T>, show: impl Fn(&mut String, T)) -> String {
    let mut parts = Vec::new();
    for item in items {
        let mut part = String::new();
        show(&mut part, item);
        parts.push(part);
    }
    parts.join(",")
}

fn show_json(out: &mut String, value: &json::Value) {
    use json::Value;
    match value {
        Value::Null => tagged(out, "n", "0"),
        Value::Bool(flag) => tagged(out, "b", &flag.to_string()),
        Value::Int(number) => tagged(out, "i", &number.to_string()),
        Value::Float(number) => tagged(out, "f", &text(&format!("{number:?}"))),
        Value::Str(value) => tagged(out, "s", &text(value)),
        Value::Array(items) => tagged(out, "a", &format!("[{}]", list(items.iter(), show_json))),
        Value::Object(object) => {
            let fields = list(object.iter(), |out, (key, value)| {
                let _ = write!(out, "{}:", text(key));
                show_json(out, value);
            });
            tagged(out, "t", &format!("{{{fields}}}"));
        }
    }
}

fn show_table(out: &mut String, table: &toml::Table) {
    let fields = list(table.entries.iter(), |out, (key, value)| {
        let _ = write!(out, "{}:", text(key));
        show_toml(out, value);
    });
    tagged(out, "t", &format!("{{{fields}}}"));
}

fn show_toml(out: &mut String, value: &toml::Value) {
    use toml::Value;
    match value {
        Value::Bool(flag) => tagged(out, "b", &flag.to_string()),
        Value::Int(number) => tagged(out, "i", &number.to_string()),
        Value::Float(number) => tagged(out, "f", &text(&format!("{number:?}"))),
        Value::Str(value) => tagged(out, "s", &text(value)),
        Value::Array(items) => tagged(out, "a", &format!("[{}]", list(items.iter(), show_toml))),
        Value::Tables(tables) => tagged(out, "a", &format!("[{}]", list(tables.iter(), show_table))),
        Value::Table(table) => show_table(out, table),
    }
}

fn answer(format: &str, data: &[u8]) -> Option<String> {
    let mut out = String::new();
    match format {
        "sha256" => out = text(&sha256::hex(data)),
        "json" => show_json(&mut out, &json::parse(data)?),
        "toml" => show_table(&mut out, &toml::parse(std::str::from_utf8(data).ok()?).ok()?),
        _ => return None,
    }
    Some(out)
}

fn main() -> std::io::Result<()> {
    let mut out = stdout().lock();
    for line in stdin().lock().lines() {
        let line = line?;
        let (format, hex) = line.split_once(' ').unwrap_or((&line, ""));
        let data: Vec<u8> =
            (0..hex.len() / 2).filter_map(|at| u8::from_str_radix(hex.get(at * 2..at * 2 + 2)?, 16).ok()).collect();
        writeln!(out, "{}", answer(format, &data).unwrap_or_else(|| "null".to_owned()))?;
    }
    Ok(())
}
