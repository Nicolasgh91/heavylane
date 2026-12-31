# Heavylane

Cola local, sin daemon, para que los comandos pesados corran de a N. Varias terminales o agentes pueden lanzar tests, builds o `terraform apply` a la vez; sin un tope, se pisan. El agente no importa: Claude Code es la primera integración.

Cada `heavylane run` es un proceso que entra a la cola, espera su turno y supervisa al comando. El estado vive en disco y la vida de cada trabajo es un `flock` del kernel.

```mermaid
flowchart LR
  agente[Agente o terminal] --> hook[hook]
  hook -->|SAFE| permiso[flujo normal]
  hook -->|HEAVY| deny[deny y prefijo]
  deny --> run[heavylane run]
  agente --> run
  run --> cola[cola local]
  cola --> comando[comando]
```

![Dos agentes, uno espera](docs/demo.gif)

## Estado

Ya funcionan la cola, `heavylane run`, `status`, `cancel`, la configuración TOML, las señales, el timeout, la recolección de huérfanos, el clasificador y el hook de Claude Code.

Todavía no están la medición de memoria, la rotación del historial ni `stats`.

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

```bash
heavylane status
heavylane cancel 1
heavylane run --timeout 30s -- sleep 60
heavylane classify -- pytest
```

El hook se pega con el fragmento de `heavylane hook claude-code --print-config`. Si ve un comando pesado, niega y pide reintentar con `heavylane run --max-wait 10m -- …` y `run_in_background`.

La configuración vive en `~/.config/heavylane/config.toml`. Si el archivo no existe, rigen los valores de fábrica. Una clave o un tipo desconocido sale con 125.

El directorio de estado es `$HEAVYLANE_STATE_DIR`, si no `$XDG_STATE_HOME/heavylane`, si no `~/.local/state/heavylane`.

## Límites

- Un comando que pide contraseña no anda: no hay terminal de control.
- Un descendiente que llama a `setsid` escapa del grupo.
- No hay Ctrl-Z.
- No se aísla ni se limita CPU o RAM.
- Una política que no deja archivo ni aparece en la línea de comandos no es visible para el hook.
- Heavylane no es una barrera de seguridad.

## Qué no está todavía

Medición de memoria, rotación del historial y `stats`. Fuera de v1: Docker, daemon, prioridades, dashboard, cola distribuida e instalador que edite `settings.json`.

## Desarrollo

```bash
python -m pip install -e ".[dev]"
bash scripts/ci.sh
```

`scripts/ci.sh` corre ruff, mypy, bandit, la suite con cobertura y el chequeo del wheel.

## Documentación

- [docs/architecture.md](docs/architecture.md): módulos, tickets, estados, espera e invariantes.
- [docs/security.md](docs/security.md): códigos de salida del hook.
- [docs/threat-model.md](docs/threat-model.md): activos, fronteras y STRIDE.
- [docs/decisions/](docs/decisions/): decisiones de diseño.
- [CONTRIBUTING.md](CONTRIBUTING.md): cómo correr todo en 5 minutos.

## Licencia

MIT. Ver [LICENSE](LICENSE).
