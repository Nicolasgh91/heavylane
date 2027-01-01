//! El binario, desde afuera.

use std::process::{Command, Output};

fn heavylane(args: &[&str]) -> Output {
    let mut command = Command::new(env!("CARGO_BIN_EXE_heavylane"));
    // Sin la configuración de quien corre los tests.
    command.args(args).env("HOME", "/no/existe").output().expect("el binario corre")
}

#[test]
fn version_goes_to_stdout() {
    let out = heavylane(&["--version"]);
    assert_eq!(out.status.code(), Some(0));
    assert_eq!(out.stdout, concat!("heavylane ", env!("CARGO_PKG_VERSION"), "\n").as_bytes());
    assert!(out.stderr.is_empty());
}

#[test]
fn bad_usage_is_125_and_keeps_stdout_clean() {
    for args in [&[][..], &["nope"][..], &["--version", "extra"][..]] {
        let out = heavylane(args);
        assert_eq!(out.status.code(), Some(125), "{args:?}");
        assert!(out.stdout.is_empty(), "{args:?}");
        assert!(out.stderr.starts_with(b"heavylane: usage:"), "{args:?}");
    }
}

/// Si el padre muere antes de dar permiso, el comando no corre.
#[test]
fn bootstrap_without_a_parent_runs_nothing() {
    use std::os::fd::AsRawFd;
    let (go, writer) = std::io::pipe().expect("pipe");
    let (_reader, errors) = std::io::pipe().expect("pipe");
    drop(writer);
    for fd in [std::os::fd::AsFd::as_fd(&go), std::os::fd::AsFd::as_fd(&errors)] {
        heavylane::system::sys::set_inheritable(fd, true).expect("hereda");
    }
    let (go, errors) = (go.as_raw_fd().to_string(), errors.as_raw_fd().to_string());
    let out = heavylane(&["__bootstrap", &go, &errors, "--", "echo", "corrió"]);
    assert_eq!(out.status.code(), Some(125));
    assert!(out.stdout.is_empty());
}

#[test]
fn bootstrap_rejects_bad_arguments() {
    for args in [
        &[][..],
        &["3", "4", "--"],
        &["0", "1", "--", "true"],
        &["900", "901", "--", "true"],
        &["x", "y", "--", "true"],
    ] {
        let out = heavylane(&[&["__bootstrap"], args].concat());
        assert_eq!(out.status.code(), Some(125), "{args:?}");
    }
}

#[test]
fn run_rejects_bad_options() {
    for args in [
        &[][..],
        &["true"],
        &["--"],
        &["--nope", "--", "true"],
        &["--label", "--", "true"],
        &["--timeout", "x", "--", "true"],
    ] {
        let out = heavylane(&[&["run"], args].concat());
        assert_eq!(out.status.code(), Some(125), "{args:?}");
        assert!(out.stderr.ends_with(b"heavylane: outcome=internal_error seq=0\n"), "{args:?}");
    }
}

#[test]
fn help_goes_to_stdout() {
    let commands = ["run", "status", "cancel", "inside", "classify", "hook"];
    let general = heavylane(&["--help"]);
    assert_eq!(general.status.code(), Some(0));
    let text = String::from_utf8(general.stdout).expect("UTF-8");
    for command in commands {
        assert!(text.contains(&format!("\n  {command} ")), "{command}");
        let usage = format!("Usage: heavylane {command}");
        for args in [&[command, "--help"][..], &[command, "-h"], &["help", command], &["--help", command]] {
            let out = heavylane(args);
            assert_eq!((out.status.code(), out.stderr.is_empty()), (Some(0), true), "{args:?}");
            assert!(String::from_utf8_lossy(&out.stdout).contains(&usage), "{args:?}");
        }
    }
    for args in [&["-h"][..], &["help"], &["help", "nope"]] {
        assert_eq!(heavylane(args).stdout, text.as_bytes(), "{args:?}");
    }
}

/// `heavylane run -- cargo --help` le pide ayuda a `cargo`.
#[test]
fn help_after_the_separator_belongs_to_the_command() {
    let out = heavylane(&["classify", "--", "ls", "--help"]);
    assert_eq!(out.stdout, b"safe\n");
}

/// Cada opción que entiende `run` está en su ayuda.
#[test]
fn run_help_lists_every_option() {
    let source = include_str!("../src/cli.rs");
    let help = heavylane(&["run", "--help"]).stdout;
    let help = String::from_utf8(help).expect("UTF-8");
    for option in ["--label", "--reserve", "--max-wait", "--timeout", "--explain"] {
        assert!(source.contains(&format!("\"{option}\"")) && help.contains(&format!("  {option}")), "{option}");
    }
}

/// Lo que ve quien lo usa está en inglés. Los comentarios y los tests, no.
#[test]
fn messages_are_in_english() {
    fn check(dir: &std::path::Path) {
        for entry in std::fs::read_dir(dir).expect("lista").flatten() {
            let path = entry.path();
            if path.is_dir() {
                check(&path);
                continue;
            }
            let text = std::fs::read_to_string(&path).expect("UTF-8");
            let code = text.split("#[cfg(test)]\nmod tests").next().unwrap_or("");
            for line in code.lines().filter(|line| !line.trim_start().starts_with("//") && line.contains('"')) {
                let line = line.split(" // ").next().unwrap_or(line);
                let spanish = line.chars().any(|char| "áéíóúñ¿¡ÁÉÍÓÚÑ".contains(char));
                assert!(!spanish, "{}: {line}", path.display());
            }
        }
    }
    check(&std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("src"));
}
