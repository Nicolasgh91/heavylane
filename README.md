# Heavylane

Cola local, sin daemon, para que los comandos pesados corran de a N. Varias terminales o agentes pueden lanzar tests, builds o `terraform apply` a la vez; sin un tope, se pisan. El agente no importa: Claude Code es la primera integración.

Cada `heavylane run` es un proceso que entra a la cola, espera su turno y supervisa al comando. El estado vive en disco y la vida de cada trabajo es un `flock` del kernel.

```mermaid
flowchart LR
  a[Terminal o agente] --> run[heavylane run]
  hook[Hook de Claude Code] -->|comando pesado: pide el prefijo| a
  run --> q{¿Es el primero<br/>y hay lugar?}
  q -->|no| w[Espera su turno]
  w --> q
  q -->|sí| cmd[Corre el comando]
  cmd --> fin[Libera el lugar<br/>outcome y código de salida]
```

![Dos agentes, uno espera](docs/demo.gif)

## Estado

| Parte | Python | Rust |
| --- | --- | --- |
| Cola, `run`, `status`, `cancel`, configuración, huérfanos | Funciona | En curso |
| `heavylane inside` | No va a estar | En curso |
| `classify` y hook de Claude Code | Funciona | Después de la cola |
| Medición de memoria, rotación del historial y `stats` | No está | No está |

Heavylane está pasando a Rust: un solo binario, con los mismos comandos, códigos de salida, archivos y configuración. La versión en Python es la referencia hasta que la de Rust pase los mismos tests de contrato. Las tareas están en [tasks/todo.md](tasks/todo.md).

## Instalación

Hoy, la versión en Python (≥ 3.11, solo biblioteca estándar, Linux o macOS), desde el checkout:

```bash
python -m pip install -e .
```

## Uso

```bash
heavylane run -- python -c "print('ok')"
heavylane run --label tests --max-wait 10m --timeout 30m -- pytest
heavylane status
heavylane cancel 1
heavylane classify -- pytest
```

El `--` separa las opciones de Heavylane del comando. stdout y stderr del comando no se tocan. Los mensajes de Heavylane van a stderr y cierran con:

```text
heavylane: outcome=completed seq=1
```

| Salida | Qué pasó |
| --- | --- |
| La del comando | Terminó, bien o mal |
| 75 | Venció `--max-wait` sin turno: el comando no corrió |
| 124 | Venció `--timeout` |
| 125 | Error de Heavylane o configuración inválida |
| 126 o 127 | El comando no se pudo ejecutar |
| 143 | Cancelado |
| 128+N | Terminó por la señal N |

El comando puede devolver esos mismos números: la respuesta segura es `outcome`.

El hook se pega con el fragmento de `heavylane hook claude-code --print-config`. Si ve un comando pesado, lo niega y pide reintentar con `heavylane run --max-wait 10m -- …` y `run_in_background`.

## Configuración

`~/.config/heavylane/config.toml`. Si no existe, rigen los valores de fábrica. Una clave o un tipo desconocido sale con 125.

```toml
version = 1
[scheduler]
slots = 1          # cuántos comandos a la vez, de 1 a 64
[limits]
timeout = "30m"
grace = "10s"      # de TERM a KILL
```

El estado va en `$HEAVYLANE_STATE_DIR`, si no en `$XDG_STATE_HOME/heavylane`, si no en `~/.local/state/heavylane`.

## Cómo se ordena la cola

```mermaid
stateDiagram-v2
  [*] --> waiting: run
  waiting --> admitted: es el primero y hay lugar
  waiting --> [*]: abandoned (75) o cancelled (143)
  admitted --> running: arranca el comando
  running --> [*]: completed, failed, timeout o cancelled
  running --> orphaned: murió su supervisor
  orphaned --> [*]: lo limpia el primero de la cola
```

- Entra siempre el número más bajo de los que esperan con vida. El número se asigna con un candado tomado: no hay empates.
- Si alguien se va de la cola, los demás conservan su número.
- Un huérfano ocupa su lugar hasta que se lo limpia: sigue usando la máquina.
- No hay prioridades.

## Límites

- Regula cuántos comandos corren. No aísla, mide ni limita CPU o RAM.
- Un comando que pide contraseña no anda: no hay terminal de control. Tampoco hay Ctrl-Z.
- Un descendiente que cambia de grupo de procesos escapa de la limpieza. Pasa con `setsid` y también con `timeout` sin `--foreground`.
- Una política que no deja archivo ni aparece en la línea de comandos no es visible para el hook.
- No es una barrera de seguridad.

Fuera de v1: Docker, daemon, prioridades, dashboard, cola distribuida e instalador que edite `settings.json`.

## Desarrollo

```bash
python -m pip install -e ".[dev]"
bash scripts/ci.sh
```

## Documentación

- [docs/architecture.md](docs/architecture.md): módulos, tickets, estados, espera e invariantes.
- [docs/security.md](docs/security.md): códigos de salida del hook.
- [docs/threat-model.md](docs/threat-model.md): activos, fronteras y STRIDE.
- [docs/decisions/](docs/decisions/): decisiones de diseño.
- [CONTRIBUTING.md](CONTRIBUTING.md): cómo correr todo en 5 minutos.

## Licencia

MIT. Ver [LICENSE](LICENSE).
