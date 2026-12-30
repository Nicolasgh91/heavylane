#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python -m pip install -e ".[dev]"
python -m ruff check src tests scripts
python -m ruff format --check src tests scripts
python -m mypy
python -m bandit -r src -q -c pyproject.toml
hook=$(mktemp -d)
printf '%s\n' 'import coverage; coverage.process_startup()' > "$hook/sitecustomize.py"
export PYTHONPATH="$hook${PYTHONPATH:+:$PYTHONPATH}"
export COVERAGE_PROCESS_START="$PWD/pyproject.toml"
python -m coverage erase
python -m coverage run -m unittest discover -s tests -v
python -m coverage combine
python -m coverage report
rm -rf "$hook"
rm -rf dist
python -m build --wheel --outdir dist
python scripts/check_wheel.py dist/*.whl
