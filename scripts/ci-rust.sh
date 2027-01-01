#!/usr/bin/env bash
# Control de la versión en Rust: formato, clippy, tests y las reglas del ADR 0014.
set -euo pipefail
cd "$(dirname "$0")/.."

paquetes=$(sed -n 's/^name = "\(.*\)"$/\1/p' Cargo.lock | sort | paste -sd' ' -)
if [ "$paquetes" != "heavylane libc" ]; then
  echo "ci-rust: Cargo.lock solo puede tener heavylane y libc. Tiene: $paquetes" >&2
  exit 1
fi

con_unsafe=$(grep -rlE '(allow|expect)\(unsafe_code\)' --include='*.rs' src tests examples || true)
if [ "$con_unsafe" != "src/system/sys.rs" ]; then
  echo "ci-rust: unsafe solo va en src/system/sys.rs. Está en: $con_unsafe" >&2
  exit 1
fi

cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo clippy --locked --features fault-injection -- -D warnings
cargo test --locked
cargo build --locked --release
cargo build --locked --examples
cargo build --locked --features fault-injection --target-dir target/fault
scripts/contract-rust.sh "$PWD/target/release/heavylane" "$PWD/target/fault/debug/heavylane" "$PWD/target/debug/examples/formats"
