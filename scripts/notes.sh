#!/usr/bin/env bash
# Imprime lo que dice CHANGELOG.md de una versión. Falla si no dice nada.
set -euo pipefail
cd "$(dirname "$0")/.."
notas=$(awk -v titulo="## $1" '$0 == titulo {en = 1; next} /^## / {en = 0} en' CHANGELOG.md)
[ -n "${notas//[[:space:]]/}" ] || { echo "CHANGELOG.md no dice nada de la versión $1" >&2; exit 1; }
echo "$notas"
