//! Va en su propio binario porque cambia las señales de todo el proceso.

use std::process::Command;
use std::time::{Duration, Instant};

use heavylane::core::scheduler::Sleeper;
use heavylane::execution::signals::Signals;

/// En macOS, mirar la cola lanza `ps`. Si su final despertara a quien espera,
/// volvería a mirar enseguida, sin parar.
#[test]
fn a_finished_child_does_not_shorten_the_wait() {
    let mut signals = Signals::watch().expect("señales");
    let started = Instant::now();
    for _ in 0..3 {
        assert!(Command::new("true").status().expect("corre").success());
        assert_eq!(signals.sleep(Duration::from_millis(200)).expect("duerme"), None);
    }
    assert!(started.elapsed() >= Duration::from_millis(600), "{:?}", started.elapsed());
}
