//! La ayuda de cada comando. Sin I/O.

const GENERAL: &str = "\
heavylane: a queue for the heavy commands on your machine

Usage: heavylane <command>

Commands:
  run       wait for a turn, then run a command
  status    show who is running and who is waiting
  cancel    take a job out of the queue, or stop it
  inside    tell if this process already has its turn
  classify  tell if a command counts as heavy
  hook      answer an agent before it runs a command

Options:
  -h, --help     show this help, or the help of a command
      --version  show the version

Config: ~/.config/heavylane/config.toml
";

const RUN: &str = "\
Wait for a turn, then run a command

Usage: heavylane run [options] -- <command> [args]

Options:
  --label <text>     name shown in status
  --max-wait <time>  give up if the turn does not come in time
  --timeout <time>   stop the command if it runs for longer
  --reserve <size>   memory to count against the configured budget
  --explain          show the limits in use and do not run anything
  -h, --help         show this help

A time looks like 90s, 10m or 1h30m. A size looks like 512MiB or 2GiB.

Exit codes:
  that of the command, if it ran to the end
  75       no turn before --max-wait: the command did not run
  124      --timeout expired
  125      heavylane failed, or the config is not valid
  126/127  the command could not start
  143      cancelled
  128+N    ended by signal N
";

const STATUS: &str = "\
Show who is running and who is waiting

Usage: heavylane status [--json]

Options:
  --json      one JSON object, for scripts
  -h, --help  show this help
";

const CANCEL: &str = "\
Take a job out of the queue, or stop it if it is running

Usage: heavylane cancel <number>

The number is the seq shown in status.
";

const INSIDE: &str = "\
Tell if this process already has its turn

Usage: heavylane inside

Exits with 0 inside a job that has its turn, and with 1 otherwise.
";

const CLASSIFY: &str = "\
Tell if a command counts as heavy. It never runs the command

Usage: heavylane classify [--json] -- <command>

Prints safe, heavy, unknown, silent (already in the queue) or deny_env.
";

const HOOK: &str = "\
Answer an agent before it runs a command

Usage: heavylane hook claude-code [--print-config]

Options:
  --print-config  print the block to paste into the settings of Claude Code
  -h, --help      show this help
";

/// La ayuda de un comando, o la general si no es ninguno.
#[must_use]
pub fn of(command: &str) -> &'static str {
    match command {
        "run" => RUN,
        "status" => STATUS,
        "cancel" => CANCEL,
        "inside" => INSIDE,
        "classify" => CLASSIFY,
        "hook" => HOOK,
        _ => GENERAL,
    }
}
