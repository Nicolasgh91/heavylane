//! El binario, desde afuera.

use std::process::{Command, Output};

fn heavylane(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_heavylane")).args(args).output().expect("el binario corre")
}

#[test]
fn version_goes_to_stdout() {
    let out = heavylane(&["--version"]);
    assert_eq!(out.status.code(), Some(0));
    assert_eq!(out.stdout, b"heavylane 0.0.0\n");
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
