#!/usr/bin/env bash
# Prueba un binario de Rust desde afuera. Uso: contract-rust.sh <normal> <de prueba> <formats>
set -euo pipefail
cd "$(dirname "$0")/.."
export HEAVYLANE_BIN=$1 HEAVYLANE_FAULT_BIN=$2 HEAVYLANE_FORMATS_BIN=$3 PYTHONDONTWRITEBYTECODE=1
PYTHONPATH=$PWD/tests:$PWD/tests/contract/bridge python3 tests/contract/existing.py
python3 -m unittest discover -v -s tests/contract
