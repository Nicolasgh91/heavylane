# Heavylane

**A queue for the heavy commands on your machine.**

Two terminals and three agents start their tests at once, and everything grinds to a halt. With Heavylane they run one at a time, first come, first served.

[Español](README.es.md)

![Two agents start a job; the second one waits its turn](docs/demo.gif)

## Install

```bash
mkdir -p ~/.local/bin
curl -fsSL https://github.com/Nicolasgh91/heavylane/releases/latest/download/heavylane-$(uname -m)-linux.tar.gz | tar xz -C ~/.local/bin heavylane
```

For Linux, x86 or ARM. It is a single file, with nothing else to install. macOS comes next.

## Use

```bash
heavylane run -- pytest    # waits its turn, then runs
heavylane status           # who is running, who is waiting
heavylane cancel 3         # takes number 3 out of the queue
```

Want two at a time? In `~/.config/heavylane/config.toml`:

```toml
[scheduler]
slots = 2
```

Every option and exit code is in the [user guide](docs/usage.md).

## With Claude Code

```bash
heavylane hook claude-code --print-config
```

Paste the output into your `settings.json`. When the agent starts something heavy, the hook asks it to use the queue.

## Why Heavylane

- **No daemon.** Nothing keeps running in the background.
- **Fair order.** First in, first out.
- **Self-healing.** If a process dies, the queue moves on.
- **Discreet.** It never stores your commands' arguments.

## Status

First release. What is in it: [changes](CHANGELOG.md). What comes next: [roadmap](ROADMAP.md).

## Contribute

Adding a tool to the list of heavy commands takes two lines. Start with [CONTRIBUTING.md](CONTRIBUTING.md).

How does it work inside? [Architecture](docs/architecture.md) and [decisions](docs/decisions/) (in Spanish).

[MIT](LICENSE)
