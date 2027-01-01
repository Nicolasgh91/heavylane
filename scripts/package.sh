#!/usr/bin/env bash
# Arma el programa que se publica, para la arquitectura de esta máquina, y lo prueba.
# Deja dist/heavylane-<arquitectura>-linux.tar.gz. No depende de la libc del sistema.
set -euo pipefail
cd "$(dirname "$0")/.."
arquitectura=$(uname -m)
destino="$arquitectura-unknown-linux-musl"
rustup target add "$destino"
cargo build --locked --release --target "$destino"
cargo build --locked --examples
cargo build --locked --features fault-injection --target-dir target/fault
programa="$PWD/target/$destino/release/heavylane"
scripts/contract.sh "$programa" "$PWD/target/fault/debug/heavylane" "$PWD/target/debug/examples/formats"

mkdir -p dist
cp LICENSE README.md CHANGELOG.md "$(dirname "$programa")"
tar --owner=0 --group=0 --numeric-owner -C "$(dirname "$programa")" \
  -czf "dist/heavylane-$arquitectura-linux.tar.gz" heavylane LICENSE README.md CHANGELOG.md
ls -l dist
