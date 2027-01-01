# Roadmap

| | What |
| --- | --- |
| ✅ | Queue, `run`, `status`, `cancel` and config |
| ✅ | Heavy command detection and Claude Code hook |
| ✅ | A single binary, in Rust |
| ✅ | v0.1.0 for Linux |
| ⏳ | macOS |
| ⏳ | v0.2.0: profiles per command, with their time limit, CPU priority and container cleanup |
| ⏳ | v0.2.0: `heavylane stats`, with waits, durations, CPU and memory |

## For your first PR

- Add the rules for `bun`, `pnpm` or `dotnet`.
- Integrate Codex CLI.
- Measure memory on macOS.

A rule is a block in [`default_rules.toml`](src/classify/default_rules.toml) and a row in [`cases.json`](tests/classifier/cases.json).
