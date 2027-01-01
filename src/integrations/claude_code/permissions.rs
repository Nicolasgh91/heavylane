//! Las reglas `deny` y `ask` de Claude Code (ADR 0011).
//!
//! Heavylane nunca puede ser la forma de correr algo que la persona prohibió. Ante
//! la duda, un comando cuenta como restringido.

use std::collections::BTreeSet;
use std::fs;
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use crate::classify::base_name;
use crate::classify::classifier::{skip_flags, strip_nice, strip_timeout, wrapped_command};
use crate::classify::lexer::{Segment, assignment, is_shell, nested_script, parse};
use crate::encoding::json::{self, Object, Value};

const MAX_SETTINGS_BYTES: u64 = 2 * 1024 * 1024;
const MAX_ANCESTORS: usize = 32;
/// Cuántos comandos se siguen, uno adentro de otro. Más que esto es para esconderse.
const MAX_HIDDEN: usize = 8;
const DISALLOWED: [&str; 2] = ["--disallowedTools", "--disallowed-tools"];
/// Una regla que coincide con todo.
const EVERYTHING: &str = "*";

fn everything() -> Vec<String> {
    vec![EVERYTHING.to_owned()]
}

// --- De dónde salen las reglas ---

/// Dónde buscar. Los tests ponen sus propias carpetas.
pub struct Sources<'a> {
    pub cwd: &'a Path,
    /// La carpeta de configuración de Claude Code: `~/.claude`.
    pub config: &'a Path,
    /// La política administrada de la máquina.
    pub managed: &'a Path,
    /// Los argumentos del proceso de Claude Code. `None` si no se pudieron leer.
    pub arguments: Option<&'a [String]>,
}

#[must_use]
pub fn load_rules(sources: &Sources<'_>) -> Vec<String> {
    let mut paths = vec![
        sources.config.join("settings.json"),
        sources.config.join("remote-settings.json"),
        sources.cwd.join(".claude/settings.json"),
        sources.cwd.join(".claude/settings.local.json"),
    ];
    if let Some(root) = repository_root(sources.cwd) {
        paths.push(root.join(".claude/settings.local.json"));
    }
    paths.extend(managed_files(sources.managed));
    let mut seen = BTreeSet::new();
    paths.retain(|path| seen.insert(path.clone()));

    let mut rules: Vec<_> = paths.iter().flat_map(|path| read_settings(path)).collect();
    rules.extend(managed_preferences());
    rules.extend(sources.arguments.map_or_else(everything, |arguments| argument_rules(arguments, sources.cwd)));
    rules
}

#[must_use]
pub fn config_dir(home: &Path) -> PathBuf {
    match std::env::var_os("CLAUDE_CONFIG_DIR") {
        Some(path) if !path.is_empty() => PathBuf::from(path),
        _ => home.join(".claude"),
    }
}

#[must_use]
pub fn managed_dir() -> &'static Path {
    Path::new(if cfg!(target_os = "macos") { "/Library/Application Support/ClaudeCode" } else { "/etc/claude-code" })
}

fn managed_files(root: &Path) -> Vec<PathBuf> {
    let mut found = vec![root.join("managed-settings.json")];
    let extra = root.join("managed-settings.d");
    match fs::read_dir(&extra) {
        Ok(entries) => {
            let mut files: Vec<_> = entries.flatten().map(|entry| entry.path()).collect();
            files.retain(|path| {
                let name = path.file_name().unwrap_or_default().as_encoded_bytes();
                name.ends_with(b".json") && !name.starts_with(b".")
            });
            files.sort();
            found.extend(files);
        }
        Err(error) if is_missing(&error) => {}
        // No se puede mirar: leerla como archivo la cuenta como restricción.
        Err(_) => found.push(extra),
    }
    found
}

fn is_missing(error: &io::Error) -> bool {
    matches!(error.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory)
}

/// Las reglas de un archivo. Si está y no se entiende, todo queda restringido.
fn read_settings(path: &Path) -> Vec<String> {
    match fs::symlink_metadata(path) {
        Err(error) if is_missing(&error) => return Vec::new(),
        Err(_) => return everything(),
        Ok(_) => {}
    }
    let readable = fs::metadata(path).is_ok_and(|info| info.is_file() && info.len() <= MAX_SETTINGS_BYTES);
    match fs::read(path).ok().filter(|_| readable).and_then(|data| json::parse(&data)) {
        Some(value) => rules_of(&value),
        None => everything(),
    }
}

fn rules_of(value: &Value) -> Vec<String> {
    let Some(settings) = value.as_object() else {
        return everything();
    };
    let mut rules = match settings.get("permissions") {
        None | Some(Value::Null) => nested_rules(settings),
        Some(Value::Object(permissions)) if permissions.is_empty() => nested_rules(settings),
        Some(Value::Object(permissions)) => listed_rules(permissions).unwrap_or_else(everything),
        Some(_) => everything(),
    };
    // Otro programa decide en el momento: no se puede saber qué va a decir.
    if settings.get("policyHelper").is_some_and(is_set) {
        rules.extend(everything());
    }
    rules
}

fn nested_rules(settings: &Object) -> Vec<String> {
    match settings.get("settings") {
        Some(nested @ Value::Object(_)) => rules_of(nested),
        _ => Vec::new(),
    }
}

fn listed_rules(permissions: &Object) -> Option<Vec<String>> {
    let mut found = Vec::new();
    for key in ["deny", "ask"] {
        match permissions.get(key) {
            None | Some(Value::Null) => {}
            Some(Value::Array(items)) => {
                for item in items {
                    found.push(item.as_str()?.to_owned());
                }
            }
            Some(_) => return None,
        }
    }
    Some(found)
}

fn is_set(value: &Value) -> bool {
    match value {
        Value::Null | Value::Bool(false) | Value::Int(0) => false,
        Value::Bool(true) | Value::Int(_) => true,
        Value::Float(number) => *number != 0.0,
        Value::Str(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(object) => !object.is_empty(),
    }
}

#[cfg(not(target_os = "macos"))]
fn managed_preferences() -> Vec<String> {
    Vec::new()
}

/// Las preferencias administradas de macOS. El formato lo traduce `plutil`.
#[cfg(target_os = "macos")]
fn managed_preferences() -> Vec<String> {
    let output = |program: &str, args: &[&std::ffi::OsStr]| {
        let out = std::process::Command::new(program).args(args).output().ok()?;
        out.status.success().then_some(out.stdout)
    };
    let root = Path::new("/Library/Managed Preferences");
    let name = "com.anthropic.claudecode.plist";
    let user = output("/usr/bin/id", &["-un".as_ref()]).unwrap_or_default();
    let mut rules = Vec::new();
    for path in [root.join(String::from_utf8_lossy(&user).trim()).join(name), root.join(name)] {
        match fs::symlink_metadata(&path) {
            Err(error) if is_missing(&error) => continue,
            _ => {}
        }
        let args = ["-convert".as_ref(), "json".as_ref(), "-o".as_ref(), "-".as_ref(), path.as_os_str()];
        let value = output("/usr/bin/plutil", &args).and_then(|data| json::parse(&data));
        rules.extend(value.map_or_else(everything, |value| rules_of(&value)));
    }
    rules
}

/// Las reglas que vinieron por la línea de comandos de Claude Code.
fn argument_rules(arguments: &[String], cwd: &Path) -> Vec<String> {
    let mut found = Vec::new();
    let mut rest = arguments;
    while let [item, tail @ ..] = rest {
        rest = tail;
        let (flag, attached) = match item.split_once('=') {
            Some((flag, value)) => (flag, Some(value)),
            None => (item.as_str(), None),
        };
        let is_settings = flag == "--settings";
        if !is_settings && !DISALLOWED.contains(&flag) {
            continue;
        }
        let mut values: Vec<&str> = attached.into_iter().collect();
        if attached.is_none() {
            let limit = if is_settings { 1 } else { usize::MAX };
            while let [value, tail @ ..] = rest {
                if values.len() == limit || (!is_settings && value.starts_with('-')) {
                    break;
                }
                values.push(value);
                rest = tail;
            }
            if values.is_empty() {
                return everything();
            }
        }
        for value in values {
            if is_settings {
                found.extend(inline_settings(value.trim(), cwd));
            } else {
                found.extend(value.split(',').map(str::trim).filter(|rule| !rule.is_empty()).map(str::to_owned));
            }
        }
    }
    found
}

fn inline_settings(value: &str, cwd: &Path) -> Vec<String> {
    if value.starts_with('{') {
        return json::parse(value.as_bytes()).map_or_else(everything, |value| rules_of(&value));
    }
    read_settings(&cwd.join(value))
}

/// La raíz del repositorio. En un worktree, la del checkout principal.
fn repository_root(start: &Path) -> Option<PathBuf> {
    let start = fs::canonicalize(start).or_else(|_| std::path::absolute(start)).ok()?;
    for dir in start.ancestors() {
        let marker = dir.join(".git");
        if marker.is_dir() {
            return Some(dir.to_owned());
        }
        if marker.is_file() {
            return Some(main_checkout(&marker).unwrap_or_else(|| dir.to_owned()));
        }
    }
    None
}

fn main_checkout(marker: &Path) -> Option<PathBuf> {
    let text = fs::read_to_string(marker).ok()?;
    let git_dir = marker.parent()?.join(text.strip_prefix("gitdir:")?.trim());
    let common = git_dir.join("commondir");
    let is_git = |path: &Path| path.file_name().is_some_and(|name| name == ".git");
    if !common.is_file() {
        return git_dir.parent().filter(|_| is_git(&git_dir)).map(Path::to_owned);
    }
    let shared = fs::canonicalize(git_dir.join(fs::read_to_string(common).ok()?.trim())).ok()?;
    Some(if is_git(&shared) { shared.parent()?.to_owned() } else { shared })
}

// --- El proceso de Claude Code ---

/// Los argumentos con que se abrió Claude Code, si este proceso cuelga de él.
/// `None` si no se puede saber.
#[must_use]
pub fn claude_arguments() -> Option<Vec<String>> {
    let mut pid = std::os::unix::process::parent_id();
    for _ in 0..MAX_ANCESTORS {
        if pid <= 1 {
            break;
        }
        let arguments = process_arguments(pid)?;
        if arguments.iter().any(|argument| matches!(base_name(argument), "claude" | "claude-code")) {
            return Some(arguments);
        }
        pid = process_parent(pid)?;
    }
    Some(Vec::new())
}

#[cfg(target_os = "linux")]
fn process_arguments(pid: u32) -> Option<Vec<String>> {
    let data = fs::read(format!("/proc/{pid}/cmdline")).ok()?;
    let parts = data.split(|byte| *byte == 0).filter(|part| !part.is_empty());
    Some(parts.map(|part| String::from_utf8_lossy(part).into_owned()).collect())
}

#[cfg(target_os = "linux")]
fn process_parent(pid: u32) -> Option<u32> {
    let status = fs::read_to_string(format!("/proc/{pid}/status")).ok()?;
    status.lines().find_map(|line| line.strip_prefix("PPid:"))?.trim().parse().ok()
}

#[cfg(not(target_os = "linux"))]
fn ps(field: &str, pid: u32) -> Option<String> {
    let out = std::process::Command::new("/bin/ps").args(["-o", field, "-p", &pid.to_string()]).output().ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).trim().to_owned())
}

#[cfg(not(target_os = "linux"))]
fn process_arguments(pid: u32) -> Option<Vec<String>> {
    Some(ps("command=", pid)?.split_whitespace().map(str::to_owned).collect())
}

#[cfg(not(target_os = "linux"))]
fn process_parent(pid: u32) -> Option<u32> {
    ps("ppid=", pid)?.parse().ok()
}

// --- Si un comando coincide ---

/// Si alguna regla alcanza al comando o a algo que corre adentro.
#[must_use]
pub fn is_restricted(command: &str, rules: &[String]) -> bool {
    if rules.is_empty() {
        return false;
    }
    if rules.iter().any(|rule| matches!(rule.trim(), EVERYTHING | "Bash" | "Bash(*)")) {
        return true;
    }
    parse(command).is_none_or(|segments| segments.iter().any(|segment| segment_restricted(segment, rules)))
}

fn segment_restricted(segment: &Segment, rules: &[String]) -> bool {
    let bare = strip_for_match(&segment.argv).join(" ");
    (!bare.is_empty() && rules.iter().any(|rule| rule_matches(rule, &bare)))
        || segment.inner.iter().any(|inner| segment_restricted(inner, rules))
}

/// Lo mismo para lo que corre adentro de `heavylane run`.
///
/// Claude Code solo ve `heavylane run …`: lo que esto no reconozca no lo frena
/// nadie. Por eso sigue también un shell detrás de otro programa y un
/// `heavylane run` adentro de otro.
#[must_use]
pub fn is_wrapped_restricted(segment: &Segment, rules: &[String]) -> bool {
    !rules.is_empty() && (is_restricted("", rules) || hidden_restricted(segment, rules, 0))
}

fn hidden_restricted(segment: &Segment, rules: &[String], depth: usize) -> bool {
    if depth > MAX_HIDDEN || segment_restricted(segment, rules) {
        return true;
    }
    let argv = strip_for_match(&segment.argv);
    let hidden = match argv.split_first() {
        Some((name, _)) if base_name(name) == "heavylane" => wrapped_command(segment, argv).into_iter().collect(),
        Some((name, args)) if is_shell(base_name(name)) => match script_of(args).map(|script| nested_script(script, 0))
        {
            Some(Some(segments)) => segments,
            Some(None) => return true,
            None => Vec::new(),
        },
        _ => Vec::new(),
    };
    hidden.iter().chain(&segment.inner).any(|inner| hidden_restricted(inner, rules, depth + 1))
}

/// El programa de `-c`, también en `-lc` o `-ec`.
fn script_of(args: &[String]) -> Option<&str> {
    let flag = args.iter().position(|arg| arg.starts_with('-') && !arg.starts_with("--") && arg.contains('c'))?;
    args[flag + 1..].iter().find(|arg| !arg.starts_with('-')).map(String::as_str)
}

/// Lo que Claude Code compara contra sus reglas: el comando sin lo que lo envuelve.
#[must_use]
pub fn strip_for_match(argv: &[String]) -> &[String] {
    let mut argv = argv;
    while let [word, rest @ ..] = argv {
        let first = rest.first().map_or("", String::as_str);
        argv = match base_name(word) {
            "command" if matches!(first, "-v" | "-V") => return argv,
            "timeout" => strip_timeout(rest),
            "nice" => strip_nice(rest),
            "stdbuf" => skip_flags(rest, &["-i", "-o", "-e", "--input", "--output", "--error"]),
            "command" | "time" => skip_flags(rest, &[]),
            "nohup" | "builtin" | "noglob" => rest,
            "xargs" if !rest.is_empty() && !first.starts_with('-') => rest,
            _ if assignment(word).is_some() => rest,
            _ => return argv,
        };
    }
    argv
}

#[must_use]
pub fn rule_matches(rule: &str, command: &str) -> bool {
    let rule = rule.trim();
    let Some(pattern) = rule.strip_prefix("Bash(").and_then(|rule| rule.strip_suffix(')')) else {
        // `Bash` a secas, o una regla de Bash que no se entiende.
        return rule == EVERYTHING || rule.starts_with("Bash");
    };
    if pattern.is_empty() || pattern == EVERYTHING {
        return true;
    }
    let command = command.trim();
    let prefix = pattern.strip_suffix(":*").or_else(|| pattern.strip_suffix(" *"));
    match prefix.filter(|prefix| !prefix.contains('*')) {
        // `git push *` también es `git push`.
        Some(prefix) => command.strip_prefix(prefix).is_some_and(|rest| rest.is_empty() || rest.starts_with(' ')),
        None if pattern.ends_with(":*") => glob(&format!("{} *", &pattern[..pattern.len() - 2]), command),
        None => glob(pattern, command),
    }
}

/// `*` vale por cualquier texto de una línea.
fn glob(pattern: &str, text: &str) -> bool {
    let text: Vec<char> = text.chars().collect();
    // `reached[i]`: el patrón leído hasta acá puede terminar antes de `text[i]`.
    let mut reached = vec![false; text.len() + 1];
    reached[0] = true;
    for symbol in pattern.chars() {
        if symbol == '*' {
            for at in 0..text.len() {
                reached[at + 1] |= reached[at] && text[at] != '\n';
            }
        } else {
            for at in (0..text.len()).rev() {
                reached[at + 1] = reached[at] && text[at] == symbol;
            }
            reached[0] = false;
        }
    }
    reached[text.len()]
}
