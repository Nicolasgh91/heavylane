#!/usr/bin/env bash
# Cobertura de líneas de la cola en Rust. Falla si baja de 90 %.
set -euo pipefail
cd "$(dirname "$0")/.."
rustup component add llvm-tools >/dev/null 2>&1
herramientas=$(dirname "$(find "$(rustc --print sysroot)" -name llvm-profdata)")
destino=$PWD/target/coverage
rm -rf "$destino/perfiles"
mkdir -p "$destino/perfiles"
export RUSTFLAGS="-C instrument-coverage" CARGO_TARGET_DIR=$destino
export LLVM_PROFILE_FILE="$destino/perfiles/%p-%m.profraw"

cargo test --locked --no-run --message-format=json 2>/dev/null |
  python3 -c 'import json, sys
for line in sys.stdin:
    found = json.loads(line)
    if found.get("executable") and found["profile"]["test"]:
        print("--object=" + found["executable"])' > "$destino/objetos"
cargo test --locked
cargo build --locked --examples
cargo build --locked --features fault-injection --target-dir "$destino/fault"
scripts/contract-rust.sh "$destino/debug/heavylane" "$destino/fault/debug/heavylane" "$destino/debug/examples/formats"

find "$destino/perfiles" -name '*.profraw' > "$destino/lista"
"$herramientas/llvm-profdata" merge --sparse --failure-mode=all --input-files="$destino/lista" -o "$destino/total.profdata"
mapfile -t objetos < "$destino/objetos"
"$herramientas/llvm-cov" export --summary-only --instr-profile="$destino/total.profdata" \
  "$destino/debug/heavylane" "${objetos[@]}" "--object=$destino/debug/examples/formats" |
  python3 -c 'import json, sys
MINIMO = 90
RAIZ = sys.argv[1] + "/src/"
carpetas = {}
for file in json.load(sys.stdin)["data"][0]["files"]:
    if not file["filename"].startswith(RAIZ):
        continue
    name = file["filename"].removeprefix(RAIZ)
    lines = file["summary"]["lines"]
    print(f"{lines["percent"]:6.1f} %  {name}")
    total = carpetas.setdefault(name.partition("/")[0], [0, 0])
    total[0] += lines["covered"]
    total[1] += lines["count"]
bajas = [name for name in ("classify", "core", "encoding", "execution", "integrations", "storage") if carpetas[name][0] * 100 < MINIMO * carpetas[name][1]]
for name in bajas:
    print(f"cobertura de {name} por debajo de {MINIMO} %", file=sys.stderr)
sys.exit(bool(bajas))' "$PWD"
