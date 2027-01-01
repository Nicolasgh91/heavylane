# Contributing

Issues and pull requests are welcome in English or Spanish. Pull requests go against `dev`.

## Run everything in 5 minutes

```bash
bash scripts/ci.sh
```

You need [Rust](https://rustup.rs) and, for the tests, Python 3.11 to 3.14. The only dependency is `libc`.

To try a new rule:

```bash
heavylane classify -- 'your command'
```

## Your first PR

The shortest path is adding a heavy tool: a block in `src/classify/default_rules.toml` and a row in `tests/classifier/cases.json`. You do not need to understand the scheduler.

The comments in the code, the [architecture](docs/architecture.md) and the [decisions](docs/decisions/) are in Spanish.

## DCO

External pull requests carry a `Signed-off-by` in every commit, as in the [Developer Certificate of Origin](https://developercertificate.org/).

```text
Signed-off-by: First Last <email>
```

## Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
