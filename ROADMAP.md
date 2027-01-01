# Roadmap

## Hecho

- Cola local, `run`, `status`, `cancel`, config, señales, timeout, huérfanos.
- Clasificador, `heavylane classify` y hook de Claude Code.

## Siguiente

- Migración a Rust, con el mismo contrato. Las tareas están en [tasks/todo.md](tasks/todo.md).
- Medición de memoria, rotación del historial y `stats`.
- Lexer profundo, matriz de recovery y compatibilidad de plataforma.
- v0.1.0.

## Good first issues

Estas tareas están pensadas para un primer PR. No hace falta tocar el scheduler.

1. Reglas de fábrica para `bun`.
2. Reglas de fábrica para `pnpm`.
3. Reglas de fábrica para `dotnet`.
4. Integración con Codex CLI.
5. Medición de memoria en macOS.

Cada regla nueva suma un bloque en `src/heavylane/classify/default_rules.toml` y una fila en `tests/classifier/cases.json`.
