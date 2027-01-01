# Roadmap

| | Qué |
| --- | --- |
| ✅ | Fila, `run`, `status`, `cancel` y configuración |
| ✅ | Detección de comandos pesados y hook de Claude Code |
| ✅ | Un solo binario, en Rust |
| ✅ | v0.1.0 para Linux |
| ⏳ | macOS |
| ⏳ | v0.2.0: perfiles por comando, con su tope, su prioridad de procesador y la limpieza de contenedores |
| ⏳ | v0.2.0: `heavylane stats`, con esperas, duración, CPU y memoria |

## Para tu primer PR

- Sumar las reglas de `bun`, `pnpm` o `dotnet`.
- Integrar Codex CLI.
- Medir memoria en macOS.

Una regla es un bloque en [`default_rules.toml`](src/classify/default_rules.toml) y una fila en [`cases.json`](tests/classifier/cases.json).
