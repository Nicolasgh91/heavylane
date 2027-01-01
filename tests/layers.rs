//! Quién puede usar a quién. Un módulo nuevo tiene que sumarse acá.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

const ALLOWED: &[(&str, &[&str])] = &[
    ("checkpoint", &["system::sys"]),
    ("classify", &[]),
    ("classify::classifier", &["classify", "classify::lexer", "classify::rules"]),
    ("classify::lexer", &[]),
    ("classify::rules", &["config", "encoding::toml", "error"]),
    (
        "cli",
        &[
            "classify",
            "classify::classifier",
            "classify::rules",
            "config",
            "core::model",
            "core::scheduler",
            "encoding::json",
            "error",
            "execution",
            "execution::bootstrap",
            "execution::signals",
            "execution::supervisor",
            "integrations::claude_code::adapter",
            "storage::history",
            "storage::securefs",
            "storage::tickets",
            "system::process",
        ],
    ),
    ("config", &["core::model", "encoding::toml", "error", "system::sys"]),
    ("core", &[]),
    ("core::admission", &["core::model"]),
    ("core::model", &[]),
    (
        "core::scheduler",
        &[
            "checkpoint",
            "core::admission",
            "core::model",
            "encoding::json",
            "encoding::sha256",
            "error",
            "storage::securefs",
            "storage::tickets",
            "system",
            "system::memory",
            "system::process",
            "system::sys",
        ],
    ),
    ("encoding", &[]),
    ("encoding::json", &[]),
    ("encoding::sha256", &[]),
    ("encoding::toml", &["error"]),
    ("error", &[]),
    ("execution", &[]),
    ("execution::bootstrap", &["system::sys"]),
    ("execution::signals", &["core::scheduler", "error", "system::sys"]),
    (
        "execution::supervisor",
        &[
            "checkpoint",
            "core::model",
            "error",
            "execution",
            "execution::bootstrap",
            "execution::signals",
            "system::process",
            "system::sys",
        ],
    ),
    ("integrations", &[]),
    ("integrations::claude_code", &[]),
    (
        "integrations::claude_code::adapter",
        &[
            "classify::classifier",
            "classify::rules",
            "config",
            "core::model",
            "encoding::json",
            "error",
            "integrations::claude_code::permissions",
            "storage::history",
            "storage::securefs",
        ],
    ),
    (
        "integrations::claude_code::permissions",
        &["classify", "classify::classifier", "classify::lexer", "encoding::json"],
    ),
    ("lib", &[]),
    ("main", &["cli"]),
    ("storage", &[]),
    ("storage::history", &["core::model", "encoding::json", "storage::securefs", "system::sys"]),
    ("storage::securefs", &["error", "system::sys"]),
    ("storage::tickets", &["checkpoint", "encoding::json", "error", "storage::securefs", "system::sys"]),
    ("system", &[]),
    ("system::memory", &[]),
    ("system::process", &["core::model", "encoding::sha256", "system::sys"]),
    ("system::sys", &[]),
];

fn sources(dir: &Path, found: &mut Vec<PathBuf>) {
    for entry in fs::read_dir(dir).expect("lista").flatten() {
        let path = entry.path();
        // La versión en Python vive en src/heavylane hasta que se saque.
        if path.is_dir() && !path.ends_with("src/heavylane") {
            sources(&path, found);
        } else if path.extension().is_some_and(|extension| extension == "rs") {
            found.push(path);
        }
    }
}

fn module(root: &Path, path: &Path) -> String {
    let name = path.strip_prefix(root).expect("adentro").with_extension("");
    let name = name.to_str().expect("UTF-8").replace('/', "::");
    name.strip_suffix("::mod").unwrap_or(&name).to_owned()
}

/// Abre `a::{b, c::{d, e}}` en `a::b`, `a::c::d` y `a::c::e`.
fn expand(prefix: &str, text: &str, found: &mut Vec<String>) {
    let end = text.find(|char: char| !(char.is_alphanumeric() || "_:".contains(char))).unwrap_or(text.len());
    let path = format!("{prefix}{}", &text[..end]);
    let Some(inner) = text[end..].strip_prefix('{').filter(|_| path.is_empty() || path.ends_with("::")) else {
        found.push(path);
        return;
    };
    let (mut depth, mut start) = (0, 0);
    for (at, char) in inner.char_indices() {
        match char {
            '{' => depth += 1,
            '}' if depth == 0 => {
                expand(&path, inner[start..at].trim(), found);
                return;
            }
            '}' => depth -= 1,
            ',' if depth == 0 => {
                expand(&path, inner[start..at].trim(), found);
                start = at + 1;
            }
            _ => {}
        }
    }
}

fn used(source: &str, modules: &BTreeSet<String>) -> BTreeSet<String> {
    // Los tests de cada archivo pueden usar lo que necesiten.
    let source = source.split("#[cfg(test)]\nmod tests").next().unwrap_or(source);
    let mut paths = Vec::new();
    for start in ["crate::", "heavylane::"] {
        for (at, _) in source.match_indices(start) {
            expand("", &source[at + start.len()..], &mut paths);
        }
    }
    paths
        .iter()
        .filter_map(|path| {
            let mut path = path.as_str();
            while !modules.contains(path) {
                path = path.rsplit_once("::")?.0;
            }
            Some(path.to_owned())
        })
        .collect()
}

#[test]
fn every_module_respects_its_layer() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
    let mut files = Vec::new();
    sources(&root, &mut files);
    let modules: BTreeSet<_> = files.iter().map(|path| module(&root, path)).collect();
    let known: BTreeSet<_> = ALLOWED.iter().map(|(name, _)| (*name).to_owned()).collect();
    assert_eq!(modules, known);
    for path in files {
        let name = module(&root, &path);
        let source = fs::read_to_string(&path).expect("se lee");
        let allowed = ALLOWED.iter().find(|(module, _)| *module == name).expect("está").1;
        for dependency in used(&source, &modules) {
            assert!(allowed.contains(&dependency.as_str()), "{name} no puede usar {dependency}");
        }
        assert!(name == "system::sys" || !source.contains("libc::"), "{name} usa libc");
        assert!(!source.contains("super::super"), "{name}: la ruta tiene que empezar en crate::");
    }
}

#[test]
fn the_check_sees_every_way_to_import() {
    let modules = ["storage", "storage::history", "core", "core::model"].map(str::to_owned).into();
    for source in [
        "use crate::storage::history;",
        "use crate::storage::{history};",
        "use crate::{core::model, storage::{history::{append}}};",
        "fn load() { crate::storage::history::append(); }",
    ] {
        assert!(used(source, &modules).contains("storage::history"), "{source}");
    }
    assert!(!used("use crate::core::model::State;", &modules).contains("storage::history"));
}
