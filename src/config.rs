//! `~/.config/heavylane/config.toml`. Estricta: lo que no se entiende es un error.

use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

use crate::core::model::Limits;
use crate::encoding::toml::{self, Table, Value};
use crate::error::{Error, Result};
use crate::system::sys;

const WEEK: u64 = 7 * 24 * 3600;
const MAX_CONFIG_BYTES: u64 = 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OnUnknown {
    Allow,
    Ask,
    Deny,
}

/// Una regla propia: un comienzo de comando, o un comando con un argumento.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct HeavyRule {
    pub argv: Vec<String>,
    pub command: Option<String>,
    pub any_arg: Option<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Config {
    pub limits: Limits,
    pub default_reservation: Option<i64>,
    pub hook_unknown: OnUnknown,
    pub hook_max_wait: f64,
    pub hook_heavy: Vec<HeavyRule>,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            limits: Limits {
                slots: 1,
                poll_interval: 0.2,
                budget: None,
                min_available: None,
                timeout: 30.0 * 60.0,
                grace: 10.0,
            },
            default_reservation: None,
            hook_unknown: OnUnknown::Allow,
            hook_max_wait: 600.0,
            hook_heavy: Vec::new(),
        }
    }
}

pub fn home() -> Result<PathBuf> {
    std::env::home_dir()
        .filter(|path| !path.as_os_str().is_empty())
        .ok_or_else(|| Error::new("cannot find the home directory"))
}

pub fn state_dir() -> Result<PathBuf> {
    let from = |name| std::env::var_os(name).filter(|value| !value.is_empty()).map(PathBuf::from);
    if let Some(path) = from("HEAVYLANE_STATE_DIR") {
        return Ok(path);
    }
    if let Some(path) = from("XDG_STATE_HOME") {
        return Ok(path.join("heavylane"));
    }
    Ok(home()?.join(".local/state/heavylane"))
}

/// La configuración del usuario, o la de fábrica si no hay archivo.
pub fn load() -> Result<Config> {
    load_from(&home()?.join(".config/heavylane/config.toml"))
}

pub fn load_from(path: &Path) -> Result<Config> {
    let info = match fs::symlink_metadata(path) {
        Err(error) if matches!(error.kind(), io::ErrorKind::NotFound | io::ErrorKind::NotADirectory) => {
            return Ok(Config::default());
        }
        other => other.map_err(unreadable)?,
    };
    if info.is_symlink() {
        return Err(Error::new("config must not be a symlink"));
    }
    if !info.is_file() {
        return Err(Error::new("config must be a regular file"));
    }
    if info.uid() != sys::effective_uid() {
        return Err(Error::new("config is not owned by the current user"));
    }
    if info.mode() & 0o022 != 0 {
        return Err(Error::new("config must not be writable by group or others"));
    }
    if info.size() > MAX_CONFIG_BYTES {
        return Err(Error::new("config is too large"));
    }
    parse(&fs::read_to_string(path).map_err(unreadable)?, cfg!(target_os = "macos"))
}

fn unreadable(error: impl std::fmt::Display) -> Error {
    Error::new(format!("cannot read config: {error}"))
}

pub fn parse(text: &str, macos: bool) -> Result<Config> {
    let root = toml::parse(text).map_err(unreadable)?;
    let mut config = Config::default();
    only(&root, "config", &["version", "scheduler", "limits", "memory", "hook"])?;
    if root.entries.get("version").is_some_and(|version| *version != Value::Int(1)) {
        return Err(Error::new("version must be 1"));
    }
    if let Some(table) = section(&root, "scheduler", &["slots", "poll_interval"])? {
        if let Some(value) = table.entries.get("slots") {
            let Value::Int(slots) = value else {
                return Err(Error::new("slots must be an integer"));
            };
            config.limits.slots = usize::try_from(*slots)
                .ok()
                .filter(|slots| (1..=64).contains(slots))
                .ok_or_else(|| Error::new("slots out of range"))?;
        }
        read(table, "poll_interval", parse_poll_interval, &mut config.limits.poll_interval)?;
    }
    if let Some(table) = section(&root, "limits", &["timeout", "grace"])? {
        read(table, "timeout", parse_duration, &mut config.limits.timeout)?;
        read(table, "grace", parse_duration, &mut config.limits.grace)?;
    }
    if let Some(table) = section(&root, "memory", &["budget", "default_reservation", "min_available"])? {
        if macos && table.entries.contains_key("min_available") {
            return Err(Error::new("min_available is not supported on macOS"));
        }
        let size = |text: &str| parse_size(text).map(Some);
        read(table, "budget", size, &mut config.limits.budget)?;
        read(table, "default_reservation", size, &mut config.default_reservation)?;
        read(table, "min_available", size, &mut config.limits.min_available)?;
    }
    if let Some(table) = section(&root, "hook", &["unknown", "max_wait", "heavy"])? {
        let unknown = |text: &str| match text {
            "allow" => Ok(OnUnknown::Allow),
            "ask" => Ok(OnUnknown::Ask),
            "deny" => Ok(OnUnknown::Deny),
            _ => Err(Error::new("hook.unknown must be allow, ask or deny")),
        };
        read(table, "unknown", unknown, &mut config.hook_unknown)?;
        read(table, "max_wait", parse_duration, &mut config.hook_max_wait)?;
        if let Some(value) = table.entries.get("heavy") {
            config.hook_heavy = value
                .items()
                .ok_or_else(|| Error::new("hook.heavy must be an array of tables"))?
                .iter()
                .map(heavy_rule)
                .collect::<Result<_>>()?;
        }
    }
    Ok(config)
}

fn heavy_rule(value: &Value) -> Result<HeavyRule> {
    let Value::Table(table) = value else {
        return Err(Error::new("hook.heavy entries must be tables"));
    };
    only(table, "hook.heavy", &["argv", "command", "any_arg"])?;
    let mut rule = HeavyRule::default();
    if let Some(value) = table.entries.get("argv") {
        let words = value.items().and_then(|items| items.iter().map(text).collect::<Option<Vec<_>>>());
        rule.argv = words.ok_or_else(|| Error::new("hook.heavy.argv must be a list of strings"))?;
    }
    for (key, slot) in [("command", &mut rule.command), ("any_arg", &mut rule.any_arg)] {
        if let Some(value) = table.entries.get(key) {
            *slot = Some(text(value).ok_or_else(|| Error::new(format!("hook.heavy.{key} must be a string")))?);
        }
    }
    Ok(rule)
}

fn text(value: &Value) -> Option<String> {
    if let Value::Str(text) = value { Some(text.clone()) } else { None }
}

fn section<'t>(root: &'t Table, name: &str, keys: &[&str]) -> Result<Option<&'t Table>> {
    match root.entries.get(name) {
        None => Ok(None),
        Some(Value::Table(table)) => only(table, name, keys).map(|()| Some(table)),
        Some(_) => Err(Error::new(format!("{name} must be a table"))),
    }
}

fn only(table: &Table, name: &str, keys: &[&str]) -> Result<()> {
    let extra: Vec<_> = table.entries.keys().filter(|key| !keys.contains(&key.as_str())).cloned().collect();
    if extra.is_empty() {
        return Ok(());
    }
    Err(Error::new(format!("unknown key in {name}: {}", extra.join(", "))))
}

fn read<T>(table: &Table, key: &str, parse: impl Fn(&str) -> Result<T>, slot: &mut T) -> Result<()> {
    match table.entries.get(key) {
        None => {}
        Some(Value::Str(text)) => *slot = parse(text)?,
        Some(_) => return Err(Error::new(format!("{key} must be a string"))),
    }
    Ok(())
}

/// Dígitos y nada más: `parse` aceptaría también un signo.
fn digits(text: &str) -> Option<u64> {
    if text.is_empty() || !text.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    // Un número enorme está fuera de rango igual.
    Some(text.parse().unwrap_or(u64::MAX))
}

/// `1h2m3s`, con al menos una parte. En segundos.
#[allow(clippy::cast_precision_loss)]
pub fn parse_duration(text: &str) -> Result<f64> {
    let invalid = || Error::new(format!("invalid duration: {text}"));
    let (mut rest, mut total) = (text, 0u64);
    for (unit, seconds) in [('h', 3600), ('m', 60), ('s', 1)] {
        if let Some((number, tail)) = rest.split_once(unit) {
            let number = digits(number).ok_or_else(invalid)?;
            total = total.saturating_add(number.saturating_mul(seconds));
            rest = tail;
        }
    }
    if text.is_empty() || !rest.is_empty() {
        return Err(invalid());
    }
    if total == 0 || total > WEEK {
        return Err(Error::new(format!("duration out of range: {text}")));
    }
    Ok(total as f64)
}

#[allow(clippy::cast_precision_loss)]
pub fn parse_poll_interval(text: &str) -> Result<f64> {
    let millis =
        text.strip_suffix("ms").and_then(digits).ok_or_else(|| Error::new(format!("invalid poll_interval: {text}")))?;
    if millis == 0 || millis > 1000 {
        return Err(Error::new(format!("poll_interval out of range: {text}")));
    }
    Ok(millis as f64 / 1000.0)
}

pub fn parse_size(text: &str) -> Result<i64> {
    let (number, factor) = [("KiB", 1 << 10), ("MiB", 1 << 20), ("GiB", 1 << 30)]
        .iter()
        .find_map(|(unit, factor)| Some((digits(text.strip_suffix(unit)?)?, *factor)))
        .ok_or_else(|| Error::new(format!("invalid size: {text}")))?;
    i64::try_from(number)
        .ok()
        .and_then(|number| number.checked_mul(factor))
        .filter(|size| *size > 0)
        .ok_or_else(|| Error::new(format!("size out of range: {text}")))
}

#[cfg(test)]
mod tests {
    use super::{Config, OnUnknown, load_from, parse, parse_duration, parse_poll_interval, parse_size};
    use std::path::Path;

    #[test]
    fn a_missing_file_uses_factory_values() {
        let config = load_from(Path::new("/no/such/heavylane-config.toml")).expect("fábrica");
        assert_eq!(config, Config::default());
    }

    #[test]
    fn reads_every_key() {
        let config = parse(
            "version = 1\nscheduler = {slots = 2, poll_interval = '50ms'}\nlimits.timeout = '1h'\nlimits.grace = '45s'\n\
             [memory]\nbudget = '8GiB'\ndefault_reservation = '1GiB'\nmin_available = '512MiB'\n\
             [hook]\nunknown = 'ask'\nmax_wait = '5m'\nheavy = [{argv = ['terraform', 'apply']}]\n",
            false,
        )
        .expect("válida");
        assert_eq!((config.limits.slots, config.limits.timeout, config.limits.grace), (2, 3600.0, 45.0));
        assert_eq!(config.limits.budget, Some(8 << 30));
        assert_eq!(config.hook_unknown, OnUnknown::Ask);
        assert_eq!(config.hook_heavy[0].argv, ["terraform", "apply"]);
    }

    /// INV-05.
    #[test]
    fn anything_unexpected_is_an_error() {
        for text in [
            "slots = 1",
            "version = 2",
            "version = '1'",
            "version = 1.0",
            "scheduler = 1",
            "[scheduler]\nslots = 0",
            "[scheduler]\nslots = 65",
            "[scheduler]\nslots = true",
            "[scheduler]\nslots = -1",
            "[scheduler]\nslots = '1'",
            "[scheduler]\npoll_interval = '2s'",
            "[scheduler]\npoll_interval = 200",
            "[scheduler]\nnope = 1",
            "[limits]\ntimeout = ''",
            "[limits]\ntimeout = '0s'",
            "[limits]\ntimeout = 30",
            "[limits]\ngrace = '8d'",
            "[memory]\nbudget = '1GB'",
            "[memory]\nbudget = '0KiB'",
            "[hook]\nunknown = 'maybe'",
            "[hook]\nheavy = 1",
            "[hook]\nheavy = [1]",
            "[[hook.heavy]]\nargv = 'a'",
            "[[hook.heavy]]\nargv = [1]",
            "[[hook.heavy]]\nx = 1",
            "[[hook.heavy]]\ncommand = 1",
            "[scheduler",
        ] {
            assert!(parse(text, false).is_err(), "{text:?}");
        }
    }

    #[test]
    fn macos_does_not_promise_available_memory() {
        let text = "[memory]\nmin_available = '1GiB'";
        assert!(parse(text, true).is_err());
        assert_eq!(parse(text, false).expect("linux").limits.min_available, Some(1 << 30));
    }

    #[test]
    fn durations_and_sizes() {
        assert_eq!(parse_duration("1h2m3s").expect("válida"), 3723.0);
        assert_eq!(parse_duration("168h").expect("una semana"), 604_800.0);
        for text in ["30m30", "1s1m", "m", "-1s", "+1s", "1 s", "169h", "99999999999999999999h", "1h1h"] {
            assert!(parse_duration(text).is_err(), "{text:?}");
        }
        assert_eq!(parse_poll_interval("200ms").expect("válido"), 0.2);
        assert!(parse_poll_interval("0ms").is_err() && parse_poll_interval("1001ms").is_err());
        assert_eq!(parse_size("1GiB").expect("válido"), 1 << 30);
        assert!(parse_size("99999999999GiB").is_err());
    }
}
