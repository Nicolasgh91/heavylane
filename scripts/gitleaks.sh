#!/usr/bin/env bash
# Descarga gitleaks 8.30.1, verifica el checksum y escanea el árbol.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
ver=8.30.1
os=$(uname -s)
arch=$(uname -m)
case "$os-$arch" in
  Linux-x86_64) asset=linux_x64; sum=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;;
  Linux-aarch64) asset=linux_arm64; sum=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080 ;;
  Darwin-arm64) asset=darwin_arm64; sum=b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5 ;;
  Darwin-x86_64) asset=darwin_x64; sum=dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709 ;;
  *) echo "unsupported platform $os-$arch" >&2; exit 1 ;;
esac
dir="$root/.tools/gitleaks-$ver"
bin="$dir/gitleaks"
if [[ ! -x "$bin" ]]; then
  mkdir -p "$dir"
  file="gitleaks_${ver}_${asset}.tar.gz"
  url="https://github.com/gitleaks/gitleaks/releases/download/v${ver}/${file}"
  curl -fsSL -o "$dir/$file" "$url"
  python3 - "$dir/$file" "$sum" << 'PY'
import hashlib, sys
path, expected = sys.argv[1], sys.argv[2]
digest = hashlib.sha256()
with open(path, "rb") as handle:
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
if digest.hexdigest() != expected:
    raise SystemExit(f"checksum mismatch for {path}")
PY
  tar -xzf "$dir/$file" -C "$dir" gitleaks
fi
if git -C "$root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  "$bin" detect --source "$root" --redact --no-banner
else
  "$bin" detect --no-git --source "$root" --redact --no-banner
fi
