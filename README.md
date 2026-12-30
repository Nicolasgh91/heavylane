# Heavylane

Cola local, sin daemon, para que los comandos pesados corran de a N. El agente no importa: Claude Code es la primera integración prevista.

Cada `heavylane run` es un proceso que entra a la cola, espera su turno y supervisa al comando. El estado vive en disco y la vida de cada trabajo es un `flock` del kernel.

## Estado

La cola y `heavylane run` ya funcionan. En esta etapa la CLI usa los valores de fábrica: un slot y sondeo de 200 ms.

Todavía no están la configuración TOML, las señales, el timeout, la recolección activa de huérfanos, `cancel`, `status`, el historial, el clasificador ni el hook.

## Requisitos

- Python ≥ 3.11
- Linux o macOS
- Solo biblioteca estándar en runtime

## Instalación

Desde el checkout:

```bash
python -m pip install -e .
```

## Uso

```bash
heavylane run -- python -c "print('ok')"
```

El `--` separa las opciones de Heavylane del comando. stdout y stderr del comando no se tocan. Los mensajes de Heavylane van a stderr y cierran con:

```text
heavylane: outcome=completed seq=1
```

Dos terminales pueden lanzar trabajos a la vez. Con el slot de fábrica, el segundo espera a que termine el primero.

El directorio de estado es `$HEAVYLANE_STATE_DIR`, si no `$XDG_STATE_HOME/heavylane`, si no `~/.local/state/heavylane`.

## Desarrollo

```bash
python -m pip install -e ".[dev]"
bash scripts/ci.sh
```

`scripts/ci.sh` corre ruff, mypy, bandit, la suite con cobertura y el chequeo del wheel.

## Documentación

- [docs/architecture.md](docs/architecture.md): módulos, tickets, estados, espera e invariantes.
- [docs/threat-model.md](docs/threat-model.md): activos, fronteras y STRIDE.
- [docs/decisions/](docs/decisions/): decisiones de diseño.

## Licencia

MIT. Ver [LICENSE](LICENSE).
