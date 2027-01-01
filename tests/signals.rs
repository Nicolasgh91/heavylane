//! El comando no hereda el `SIGPIPE` ignorado de Rust: `yes | head -n1` termina
//! igual que sin Heavylane.

use std::io::Read;
use std::process::{Command, Stdio};

const SIGPIPE: i32 = 13;

#[test]
fn a_command_dies_of_sigpipe_like_without_heavylane() {
    let home = std::env::temp_dir().join(format!("heavylane-sigpipe-{}", std::process::id()));
    let mut child = Command::new(env!("CARGO_BIN_EXE_heavylane"))
        .args(["run", "--", "yes"])
        .env("HOME", &home)
        .env("HEAVYLANE_STATE_DIR", home.join("state"))
        .env_remove("HEAVYLANE_JOB_ID")
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("arranca");
    let mut first = [0; 2];
    child.stdout.take().expect("salida").read_exact(&mut first).expect("la primera línea");
    let out = child.wait_with_output().expect("termina");
    let _ = std::fs::remove_dir_all(&home);
    assert_eq!(&first, b"y\n");
    assert_eq!(out.status.code(), Some(128 + SIGPIPE), "{}", String::from_utf8_lossy(&out.stderr));
    assert!(out.stderr.ends_with(b"heavylane: outcome=signaled seq=1\n"));
}
