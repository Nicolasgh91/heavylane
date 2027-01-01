//! Reglas como datos. Las de fábrica viajan adentro del binario.

use crate::config::HeavyRule;
use crate::encoding::toml::{self, Table, Value};
use crate::error::{Error, Result};

const DEFAULT: &str = include_str!("default_rules.toml");

/// Coincide por cómo empieza el comando, o por su nombre y un argumento.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Matcher {
    Prefix(Vec<String>),
    Argument { command: String, argument: String },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Rule {
    pub id: String,
    pub matcher: Matcher,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Rules {
    /// Programas que corren a otro: `timeout 300 pytest` es `pytest`.
    pub wrappers: Vec<String>,
    pub items: Vec<Rule>,
}

impl Rules {
    /// Las de fábrica y, después, las del usuario.
    pub fn load(extra: &[HeavyRule]) -> Result<Self> {
        let mut rules = parse(DEFAULT)?;
        for (index, rule) in extra.iter().enumerate() {
            rules.items.push(Rule { id: format!("config-{index}"), matcher: matcher(rule.clone())? });
        }
        Ok(rules)
    }
}

fn matcher(rule: HeavyRule) -> Result<Matcher> {
    match rule {
        HeavyRule { argv, .. } if !argv.is_empty() => Ok(Matcher::Prefix(argv)),
        HeavyRule { command: Some(command), any_arg: Some(argument), .. }
            if !command.is_empty() && !argument.is_empty() =>
        {
            Ok(Matcher::Argument { command, argument })
        }
        _ => Err(Error::new("rule needs argv or command plus any_arg")),
    }
}

fn parse(text: &str) -> Result<Rules> {
    let root = toml::parse(text)?;
    let mut rules = Rules::default();
    if let Some(wrappers) = root.entries.get("wrappers") {
        rules.wrappers = strings(wrappers).ok_or_else(|| Error::new("wrappers must be a list of strings"))?;
    }
    for item in root.entries.get("rule").and_then(Value::items).unwrap_or_default() {
        let Value::Table(table) = item else {
            return Err(Error::new("rule must be a table"));
        };
        let id = string(&table, "id")?.filter(|id| !id.is_empty()).ok_or_else(|| Error::new("rule needs an id"))?;
        let argv = match table.entries.get("argv") {
            Some(value) => strings(value).ok_or_else(|| Error::new("rule argv must be a list of strings"))?,
            None => Vec::new(),
        };
        let rule = HeavyRule { argv, command: string(&table, "command")?, any_arg: string(&table, "any_arg")? };
        rules.items.push(Rule { id, matcher: matcher(rule)? });
    }
    Ok(rules)
}

fn strings(value: &Value) -> Option<Vec<String>> {
    value.items()?.into_iter().map(|item| if let Value::Str(text) = item { Some(text) } else { None }).collect()
}

fn string(table: &Table, key: &str) -> Result<Option<String>> {
    match table.entries.get(key) {
        None => Ok(None),
        Some(Value::Str(text)) => Ok(Some(text.clone())),
        Some(_) => Err(Error::new(format!("rule {key} must be a string"))),
    }
}

#[cfg(test)]
mod tests {
    use super::{Rules, parse};
    use crate::config::HeavyRule;

    #[test]
    fn factory_rules_load() {
        let rules = Rules::load(&[]).expect("las de fábrica");
        assert!(rules.wrappers.contains(&"timeout".to_owned()));
        assert!(rules.items.iter().any(|rule| rule.id == "pytest"));
    }

    #[test]
    fn a_rule_has_to_match_something() {
        for text in [
            "wrappers = 'env'",
            "rule = ['x']",
            "[[rule]]\nid = ''",
            "[[rule]]\nargv = ['a']",
            "[[rule]]\nid = 'a'",
            "[[rule]]\nid = 'a'\nargv = [1]",
            "[[rule]]\nid = 'a'\ncommand = 1\nany_arg = 'x'",
            "[[rule]]\nid = 'a'\ncommand = 'x'",
        ] {
            assert!(parse(text).is_err(), "{text:?}");
        }
        assert!(Rules::load(&[HeavyRule::default()]).is_err());
    }
}
