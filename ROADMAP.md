# Roadmap

| | Qué |
| --- | --- |
| ✅ | Fila, `run`, `status`, `cancel` y configuración |
| ✅ | Detección de comandos pesados y hook de Claude Code |
| ✅ | Un solo binario, en Rust |
| ⏳ | Medición de memoria y estadísticas |
| ⏳ | v0.1.0 |

## Para tu primer PR

- Sumar las reglas de `bun`, `pnpm` o `dotnet`.
- Integrar Codex CLI.
- Medir memoria en macOS.

Una regla es un bloque en [`default_rules.toml`](src/classify/default_rules.toml) y una fila en [`cases.json`](tests/classifier/cases.json).
