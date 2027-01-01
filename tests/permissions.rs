//! INV-11: Heavylane respeta las reglas de permisos de Claude Code.

use std::fs;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};

use heavylane::classify::classifier::classify;
use heavylane::classify::rules::Rules;
use heavylane::integrations::claude_code::permissions::{
    Sources, is_restricted, is_wrapped_restricted, load_rules, rule_matches, strip_for_match,
};
use heavylane::storage::securefs::random_hex;

fn words(text: &str) -> Vec<String> {
    text.split(' ').map(str::to_owned).collect()
}

#[test]
fn rules_match_like_claude_code() {
    for (rule, command, expected) in [
        ("Bash(git push *)", "git push origin main", true),
        ("Bash(git push *)", "git push", true),
        ("Bash(git push:*)", "git push origin", true),
        ("Bash(git push *)", "git pushed", false),
        ("Bash(git push *)", "git status", false),
        ("Bash(git * main)", "git push origin main", true),
        ("Bash(git * main)", "git push\norigin main", false),
        ("Bash(git *:*)", "git push origin", true),
        ("Bash(ls)", "ls", true),
        ("Bash(ls)", "ls -la", false),
        ("Bash(a.c)", "abc", false),
        ("Bash()", "ls", true),
        ("*", "ls", true),
        ("Bash(roto", "ls", true),
        ("Edit", "ls", false),
        (" Bash(ls) ", " ls ", true),
    ] {
        assert_eq!(rule_matches(rule, command), expected, "{rule} {command:?}");
    }
}

#[test]
fn wrappers_are_stripped_before_the_match() {
    for (command, expected) in [
        ("timeout 30 pytest", "pytest"),
        ("timeout -k 5 30 nice -n 5 pytest", "pytest"),
        ("stdbuf -o L nohup pytest", "pytest"),
        ("A=1 B=2 pytest", "pytest"),
        ("xargs pytest", "pytest"),
        ("xargs -n1 pytest", "xargs -n1 pytest"),
        ("command -v pytest", "command -v pytest"),
        ("command -p pytest", "pytest"),
    ] {
        assert_eq!(strip_for_match(&words(command)).join(" "), expected);
    }
    let rules = ["Bash(pytest *)".to_owned()];
    for (command, expected) in [
        ("FOO=1 pytest", true),
        ("ls && pytest -q", true),
        ("echo \"$(pytest -q)\"", true),
        ("bash -c 'pytest'", true),
        ("echo `x`", true),
        ("ls && git status", false),
    ] {
        assert_eq!(is_restricted(command, &rules), expected, "{command}");
    }
    assert!(!is_restricted("pytest", &[]));
}

#[test]
fn heavylane_never_hides_a_forbidden_command() {
    let factory = Rules::load(&[]).expect("de fábrica");
    let rules = ["Bash(git push *)".to_owned()];
    let hides = |command: &str| {
        let found = classify(command, &factory);
        assert!(!found.wrapped.is_empty(), "{command}");
        found.wrapped.iter().any(|inner| is_wrapped_restricted(inner, &rules))
    };
    for command in [
        "heavylane run -- git push origin main",
        "heavylane run --label x --max-wait 10m -- timeout 9 git push",
        "timeout 9 /usr/bin/heavylane run -- git push",
        "heavylane run -- pytest && heavylane run -- git push origin main",
        "heavylane run -- bash -c 'git push origin main'",
        "heavylane run -- bash -lc 'git push origin main'",
        "heavylane run -- timeout 9 sh -ec 'cd x && git push'",
        "heavylane run -- bash -c 'bash -c \"git push\"'",
        "echo $(heavylane run -- git push origin main)",
        "bash -c 'heavylane run -- git push origin main'",
        "heavylane run -- heavylane run -- git push origin main",
        "heavylane run -- echo \"$(git push)\"",
        "heavylane run -- bash -c 'echo `date`'",
    ] {
        assert!(hides(command), "{command}");
    }
    // Lo envuelto se mide igual que pelado: ni más, ni menos.
    for command in [
        "heavylane run -- pytest -k git push",
        "heavylane run -- echo git push origin main",
        "heavylane run -- bash -c 'git status'",
        "heavylane run -- bash run.sh",
    ] {
        assert!(!hides(command), "{command}");
    }
}

struct Home(PathBuf);

impl Home {
    fn new() -> Self {
        let path = std::env::temp_dir().join(format!("heavylane-rules-{}", random_hex(8).expect("azar")));
        fs::create_dir_all(path.join("repo/src")).expect("carpetas");
        Self(path)
    }

    fn write(&self, name: &str, text: &str) {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().expect("carpeta")).expect("carpetas");
        fs::write(path, text).expect("escribe");
    }

    fn rules(&self, arguments: Option<&[&str]>) -> Vec<String> {
        let arguments = arguments.map(|list| list.iter().map(|arg| (*arg).to_owned()).collect::<Vec<_>>());
        load_rules(&Sources {
            cwd: &self.0.join("repo/src"),
            config: &self.0.join("config"),
            managed: &self.0.join("managed"),
            arguments: arguments.as_deref(),
        })
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn rules_come_from_every_source() {
    let home = Home::new();
    fs::create_dir(home.0.join("repo/.git")).expect("carpeta");
    assert_eq!(home.rules(Some(&[])), [""; 0]);
    let sources = [
        "config/settings.json",
        "config/remote-settings.json",
        "repo/src/.claude/settings.json",
        "repo/src/.claude/settings.local.json",
        "repo/.claude/settings.local.json",
        "managed/managed-settings.json",
        "managed/managed-settings.d/10.json",
    ];
    let mut expected = Vec::new();
    for (index, name) in sources.iter().enumerate() {
        home.write(name, &format!(r#"{{"permissions":{{"deny":["Bash(d{index})"],"ask":["Bash(a{index})"]}}}}"#));
        expected.extend([format!("Bash(d{index})"), format!("Bash(a{index})")]);
    }
    home.write("managed/managed-settings.d/.oculto.json", "{");
    home.write("managed/managed-settings.d/LEEME", "{");
    assert_eq!(home.rules(Some(&[])), expected);
}

#[test]
fn a_worktree_uses_the_main_checkout() {
    let home = Home::new();
    home.write("principal/.git/worktrees/w/commondir", "../..\n");
    home.write("principal/.claude/settings.local.json", r#"{"permissions":{"deny":["Bash(x)"]}}"#);
    home.write("repo/.git", "gitdir: ../principal/.git/worktrees/w\n");
    assert_eq!(home.rules(Some(&[])), ["Bash(x)"]);
}

#[test]
fn what_cannot_be_read_restricts_everything() {
    for text in [
        "{",
        "[]",
        r#"{"permissions":1}"#,
        r#"{"permissions":{"deny":"x"}}"#,
        r#"{"permissions":{"ask":[1]}}"#,
        r#"{"policyHelper":{"path":"x"}}"#,
    ] {
        let home = Home::new();
        home.write("config/settings.json", text);
        assert!(is_restricted("ls", &home.rules(Some(&[]))), "{text}");
    }
    let home = Home::new();
    fs::create_dir_all(home.0.join("config/settings.json")).expect("una carpeta donde va un archivo");
    assert_eq!(home.rules(Some(&[])), ["*"]);

    let home = Home::new();
    fs::create_dir(home.0.join("config")).expect("carpeta");
    symlink(Path::new("/no/existe"), home.0.join("config/settings.json")).expect("enlace");
    assert_eq!(home.rules(Some(&[])), ["*"]);

    // No se pudo ver con qué opciones se abrió Claude Code.
    assert_eq!(Home::new().rules(None), ["*"]);
}

#[test]
fn rules_from_the_command_line() {
    let home = Home::new();
    home.write("repo/src/extra.json", r#"{"settings":{"permissions":{"deny":["Bash(c)"]}}}"#);
    let cases: [(&[&str], &[&str]); 7] = [
        (&["claude", "--disallowed-tools", "Bash(a *)", "Edit, Bash(b)", "-p"], &["Bash(a *)", "Edit", "Bash(b)"]),
        (&["claude", "--disallowedTools=Bash(a)", "x"], &["Bash(a)"]),
        (&["claude", "--settings", r#"{"permissions":{"ask":["Bash(a)"]}}"#], &["Bash(a)"]),
        (&["claude", "--settings", "extra.json", "--settings={"], &["Bash(c)", "*"]),
        (&["claude", "--settings"], &["*"]),
        (&["claude", "--disallowedTools", "-p"], &["*"]),
        (&["claude", "-p", "hola"], &[]),
    ];
    for (arguments, expected) in cases {
        assert_eq!(home.rules(Some(arguments)), expected, "{arguments:?}");
    }
}
