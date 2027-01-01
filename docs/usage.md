# User guide

[Español](usage.es.md)

## Install

```bash
mkdir -p ~/.local/bin
curl -fsSL https://github.com/Nicolasgh91/heavylane/releases/latest/download/heavylane-$(uname -m)-linux.tar.gz | tar xz -C ~/.local/bin heavylane
```

If `heavylane` is not found afterwards, `~/.local/bin` is missing from your `PATH`.

**To verify the download**, every release includes a `SHA256SUMS` file:

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

**To build it yourself** you need [Rust](https://rustup.rs):

```bash
git clone https://github.com/Nicolasgh91/heavylane
cargo install --locked --path heavylane
```

**To remove it:** delete `~/.local/bin/heavylane`, `~/.config/heavylane` and `~/.local/state/heavylane`.

## Run something

```bash
heavylane run -- pytest -q
```

The `--` separates the options of Heavylane from your command. The output of your command is left alone: everything Heavylane says goes to stderr.

| Option | What it is for |
| --- | --- |
| `--label text` | The name shown in `status` |
| `--max-wait 10m` | Give up if the turn does not come in that time |
| `--timeout 30m` | Stop the command if it runs for longer. It counts from when it starts |
| `--reserve 2GiB` | Memory to count against the budget in the config |
| `--explain` | Show the limits and run nothing |

Times look like `90s`, `10m` or `1h30m`.

## How it ended

The last line on stderr says so: `heavylane: outcome=completed seq=7`.

| Code | `outcome` | What happened |
| --- | --- | --- |
| That of the command | `completed` or `failed` | It ran to the end |
| 75 | `abandoned` | `--max-wait` expired. The command did not run |
| 124 | `timeout` | `--timeout` expired |
| 125 | `internal_error` | Heavylane failed, or the config is not valid |
| 126 or 127 | `launch_error` | The command could not start |
| 143 | `cancelled` | Someone cancelled it |
| 128+N | `signaled` | Ended by signal N |

Your command can return those same numbers. When in doubt, look at `outcome`.

## See the queue

```bash
heavylane status          # for people
heavylane status --json   # for scripts
heavylane cancel 7        # takes 7 out, or stops it if it is running
heavylane inside          # 0 if you already have a turn, 1 if not
```

A `heavylane run` inside another one does not queue again.

## Configure

`~/.config/heavylane/config.toml`. Without that file, these are the values:

```toml
version = 1

[scheduler]
slots = 1               # how many at a time, from 1 to 64
poll_interval = "200ms" # how often it checks for its turn

[limits]
timeout = "30m"
grace = "10s"           # how long it waits before stopping by force

[hook]
unknown = "allow"       # for a command it does not understand: allow, ask or deny
max_wait = "10m"        # the --max-wait it suggests to the agent
```

To add a heavy command of your own:

```toml
[[hook.heavy]]
argv = ["terraform", "apply"]

[[hook.heavy]]
command = "gcloud"
any_arg = "deploy"
```

A misspelled key is an error, never ignored. `heavylane classify -- terraform apply` tells you how it takes a command.

There is also a `[memory]` section. For now only `budget` works, together with `--reserve`: Heavylane does not measure memory yet.

## With Claude Code

```bash
heavylane hook claude-code --print-config
```

Paste the output into `~/.claude/settings.json`. If you already have `hooks` there, add only the inner block.

When the agent starts something heavy, the hook stops it and gives it the command with the prefix in place. The agent runs that in the background and goes on with something else until it ends.

- If the hook does nothing, try the full path of the program in `"command"`.
- Do not put `Bash(heavylane run *)` among the allowed rules: it would let any wrapped command through.

## What it stores

In `~/.local/state/heavylane`: the current turns, and a history with the time, number, label and outcome of each one. Never the arguments. The history trims itself: it stays under 20 MB.

## Limits

- It orders how many commands run. It does not limit how much CPU or memory they use.
- A command that asks for a password on the terminal does not work.
- A process that leaves its group, with `setsid` or with `timeout` without `--foreground`, can outlive a stop.
- It is not a security barrier.
