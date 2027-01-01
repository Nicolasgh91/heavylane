# Arquitectura

Heavylane es una cola local, sin daemon, para que los comandos pesados corran de a N. El estado vive en disco y los locks son del kernel. Cada `heavylane run` es un proceso que entra a la cola, espera su turno y supervisa a su hijo.

Cómo se usa está en la [guía](usage.es.md). Esto es cómo funciona por dentro. Sin archivo de configuración, la CLI usa un slot, sondeo de 200 ms, timeout de 30 min y gracia de 10 s.

## Módulos

```mermaid
flowchart TD
  cli --> scheduler
  cli --> supervisor
  cli --> history
  cli --> config
  cli --> classify
  cli --> hook[integrations/claude_code]
  hook --> classify
  hook --> config
  hook --> history
  hook --> json
  scheduler --> admission
  scheduler --> model
  scheduler --> tickets
  scheduler --> process[system/process]
  scheduler --> memory[system/memory]
  scheduler --> sha256[encoding/sha256]
  scheduler --> json
  process --> model
  process --> sha256
  admission --> model
  supervisor --> model
  supervisor --> process
  tickets --> securefs
  tickets --> json[encoding/json]
  history --> securefs
  history --> json
  config --> toml[encoding/toml]
  classify --> toml
  classify --> config
  process --> sys["system/sys (único con unsafe)"]
  securefs --> sys
  supervisor --> sys
```

- `core/model` es una hoja: los tipos de la cola. Sin I/O.
- `core/admission` decide quién entra. Es pura.
- `core/scheduler` es la única puerta a la cola: `submit`, `wait`, `attach`, `release`, `cancel`, `snapshot`.
- `storage/securefs` abre el directorio de estado una sola vez, sin seguir enlaces, comprueba dueño y modo `0700`, y después todo es relativo a él.
- `storage/tickets` trabaja con el lock del coordinador tomado y no conoce la cola.
- `storage/history` usa su propio `history.lock`. Una escritura por línea.
- `execution/supervisor` crea el proceso en dos tiempos y no lo ejecuta antes de `release`. `execution/bootstrap` es el lado del hijo.
- `system/process` resuelve identidad y señales. `system/memory` todavía no mide.
- `classify/` es un lexer propio y reglas en `default_rules.toml`, que viajan en el binario. No ejecuta nada.
- `integrations/claude_code` responde al hook. No conoce la cola.

El scheduler no conoce el historial: avisa cada evento y `cli` lo guarda.

`checkpoint` no hace nada en el binario normal. El de prueba (`--features fault-injection`) muere o se congela en el punto que se le pida.

`tests/layers.rs` mira cada archivo, también las rutas dentro de funciones, y falla si una capa cruza este grafo.

## Directorio de estado

`$HEAVYLANE_STATE_DIR`, si no `$XDG_STATE_HOME/heavylane`, si no `~/.local/state/heavylane`.

Contiene `coordinator.lock`, `sequence`, `tickets/<seq>.lock`, `tickets/<seq>.json`, `history.jsonl`, `history.1.jsonl`, `history.lock` y `quarantine/`.

La carpeta es `0700` y no sigue enlaces. Los archivos son `0600`, se abren con `O_NOFOLLOW` y tienen un tamaño máximo.

## Tickets: vida y datos

La vida y los datos van en archivos distintos.

- `tickets/<seq>.lock` está vacío. El dueño lo tiene con `flock` durante toda la vida del trabajo. Nunca se renombra ni se reemplaza. La vida se lee solo de este archivo: un dueño vivo se ve porque su `flock` sigue tomado.
- `tickets/<seq>.json` guarda los datos. Cada alta y cada update, con el lock del coordinador tomado, escribe un temporal, hace `fsync`, `rename` y `fsync` del directorio. El inode del JSON cambia; el del lock no.

`scan`, con el lock del coordinador tomado, borra un `.lock` suelto o un `.json` suelto cuando el `.lock` no está tomado. Un par con el lock tomado se respeta. Un JSON ilegible con el lock tomado ocupa un slot hasta que su dueño, en la vuelta siguiente, lo vuelve a escribir. Un JSON ilegible con el lock libre va a cuarentena. También borra los temporales que dejó un corte.

El siguiente seq es el mayor entre `sequence` y los tickets presentes, más uno. Si `sequence` faltaba, estaba roto o atrasado, se emite `lock_recovered`.

Campos estables entre versiones: `owner`, `child`, `state`, `reservation`. También viven en el JSON `v`, `seq`, `job_id` (SHA-256 del token), `label`, `exe`, `argc`, `cancel_requested` y `term_sent_at`. `argv` no se escribe: vive en la memoria del padre. `--label` es texto del usuario.

Un ticket de versión más nueva se lee por los campos estables. Con el lock tomado ocupa un slot y su reserva cuenta. Si el lock está tomado y esos campos no se pueden leer, igual ocupa un slot. Si el lock está libre y el JSON no se puede leer, va a cuarentena.

Un `.lock` tomado dice que el dueño sigue vivo. Un trabajo en `waiting` sostiene su lock y no ocupa un slot de ejecución. Ocupan slot los tickets `admitted` o `running` con lock tomado, los tickets ilegibles con lock tomado, y los huérfanos. FIFO estricto: solo entra el primero en espera, si los slots ocupados son menos que `slots`, si reservas más la suya no superan el presupuesto y si la memoria disponible es al menos `min_available`. Una reserva mayor que el presupuesto se rechaza al entrar. Un ticket con lock libre, dueño muerto y sin hijo vivo se borra en el `scan` siguiente.

## Estados

Estados persistidos en el ticket: `waiting`, `admitted`, `running`.

`orphaned` se deriva al observar: el `.lock` está libre, el grupo sigue vivo y el boot es el mismo.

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

Los estados terminales (`completed`, `failed`, `abandoned`, `cancelled`, `terminated`) viven solo en el historial. Al cerrar, el ticket se borra. `terminating` no se persiste: lo sostiene `term_sent_at` en el ticket huérfano, un reloj monotónico del mismo boot, para que TERM y después KILL sobrevivan a un cambio del primer waiter.

`waiting → admitted → running`, y de ahí el ticket desaparece al cerrar.

## Espera

Sin daemon, la espera es un sondeo:

1. Tomar el lock del coordinador.
2. `scan`.
3. `decide`.
4. Soltar el lock.
5. `sleep(poll_interval + jitter)`.

Quien tiene a otro adelante no hace el `scan` entero: mira si el anterior sigue esperando y cuida su propio ticket. Una señal despierta a quien espera; el fin de un proceso hijo, no.

`jitter` es uniforme en `[0, poll_interval]`. Fábrica: `poll_interval = "200ms"`, mayor que 0 y como máximo 1 s. Esa clave tiene su propio parser; el parser de duraciones largas no se usa acá.

El lock del coordinador no se retiene durante el sleep, durante el wait del hijo ni durante la gracia de TERM a KILL.

## Identidad

Identidad = `(pid, start_time, boot_id)`. Una sola implementación, sin fallback de runtime.

- Linux: campo 22 de `/proc/<pid>/stat`; `/proc/sys/kernel/random/boot_id`.
- macOS: `/bin/ps -o lstart= -p <pid>` y `/usr/sbin/sysctl -n kern.boottime`, con rutas absolutas y sin shell.

Regla de grupo:

- `killpg(pgid, 0)` con `ESRCH`: el grupo está muerto.
- `EPERM`: no es nuestro; no se señala.
- Líder ausente y grupo vivo: es nuestro, porque el kernel no recicla un pid que sigue siendo pgid. En Linux, además, algún proceso tiene que llevar el token del trabajo.
- Líder vivo con otro `start_time`: el pid se reusó; no se señala.

## Ejecución

El bootstrap espera en un pipe y no usa stdin. El padre anota la identidad del hijo y recién entonces libera. Si el padre muere antes, el hijo lee EOF y no ejecuta.

Antes de `execvp`, el bootstrap y el camino anidado restauran `SIG_DFL` para `SIGPIPE` y `SIGXFSZ`. Así `heavylane run -- yes | head -n1` termina como el comando pelado.

Anidado: `HEAVYLANE_JOB_ID` lleva un token aleatorio de al menos 128 bits. El ticket guarda solo el SHA-256. Un número de seq pelado no se acepta. Si el hash corresponde a un ticket vivo, se hace `execvp` en el mismo grupo. Si no, el comando entra en la cola.

El trabajo hereda el entorno más `HEAVYLANE_JOB_ID`, y stdin, stdout y stderr sin tocar. Todo mensaje de Heavylane va a stderr. La línea final es `heavylane: outcome=<outcome> seq=<n>`.

`SIGINT`, `SIGTERM` y `SIGHUP` se anotan desde que arranca y se reenvían al grupo. Si llegan antes de que el comando corra, no corre. Después de un `SIGTERM` o un `SIGHUP`, o de un segundo Ctrl-C, el grupo tiene `grace` para terminar y después recibe KILL. Al final se mata lo que quedó en el grupo. Una señal tardía no cambia el código de salida, y una que ya venía ignorada, como con `nohup`, sigue ignorada. Los errores de exec viajan por un pipe `CLOEXEC`. El reloj es monotónico y el límite cuenta desde que el comando arranca.

Salidas del proceso: la del comando (`completed` / `failed`), 75 `abandoned`, 124 `timeout`, 125 `internal_error` o configuración inválida, 126/127 `launch_error`, 143 `cancelled`, 128+N `signaled`. La distinción autoritativa es `outcome`, porque el comando puede devolver esos mismos códigos.

## Historial

Una línea de JSON por evento, con su hora (`at`):

- **El camino normal:** `job_submitted`, `ticket_acquired`, `job_waiting` (si cambia el motivo), `job_admitted`, `job_started`.
- **Cómo terminó,** uno por trabajo: `job_completed`, `job_failed`, `job_timeout`, `job_cancelled`, `job_abandoned`, `job_signaled`, `job_launch_error`.
- **Recuperación:** `job_orphaned`, `termination_requested`, `job_terminated`, `lock_recovered`.
- **Lo demás:** `cancel_requested`, `command_rejected`, `command_classified`.

No guarda el comando ni `argv`. El append usa `history.lock` y `O_APPEND`, una escritura por línea. Al llegar a 10 MB, `history.jsonl` pasa a ser `history.1.jsonl` y reemplaza al anterior: entre los dos no pasan de 20 MB. Un error de disco avisa y no cambia la salida del trabajo.

El scheduler avisa cada evento; `cli` lo guarda.

## Configuración

`~/.config/heavylane/config.toml`, solo del usuario. Una clave o un tipo desconocido sale con 125.

```toml
version = 1
[scheduler]
slots = 1                     # 1..64
poll_interval = "200ms"      # > 0, máximo 1s
[limits]
timeout = "30m"
grace = "10s"
[memory]                      # ausente = apagado
budget = "8GiB"
default_reservation = "1GiB"
min_available = "1GiB"        # solo Linux; en macOS es error al cargar
[hook]
unknown = "allow"             # allow | ask | deny
max_wait = "10m"
[[hook.heavy]]
argv = ["terraform", "apply"]
```

Duración de límites: `(\d+h)?(\d+m)?(\d+s)?`, no vacía, mayor que 0, máximo 7 días. Tamaño: `\d+(KiB|MiB|GiB)`.

La sección `memory` se carga y se valida. La medición de disponible y de RSS del grupo llega en la fase de recursos: hasta entonces `min_available` y `default_reservation` avisan que no hacen nada, y un `min_available` en macOS sale con 125 al cargar.

## Hook

El hook responde `permissionDecision: "deny"` y pide reintentar con el prefijo en cada segmento pesado, y en ningún otro: `heavylane run -- pytest && git push origin main`. Pide `run_in_background` y agrega `--max-wait`.

- SAFE: sin salida.
- HEAVY: deny, con el comando y el prefijo insertado.
- UNKNOWN: según `hook.unknown`.
- HEAVY dentro de `bash -c` o `$(…)`: niega y explica, sin reescritura interior.
- `argv[0]` con basename `heavylane`: ninguna decisión, salvo que el comando interior coincida con deny o ask.
- Un segmento que asigna cualquier `HEAVYLANE_*`: deny con explicación.

Los envoltorios transparentes (`env`, `nice`, `time`, `timeout`, `nohup`, `command`, `exec`) se sacan antes del match. El prefijo sugerido queda delante del envoltorio: `heavylane run -- timeout 300 pytest`.

El match es prefijo de `argv`, con basename en `argv[0]`, o `command` más `any_arg`. `python[3] -m X` se normaliza a `X`. `uv run`, `poetry run` y `npx` se atraviesan.

El hook lee deny y ask de los `settings.json` de usuario, proyecto y local, del root del repositorio, del caché `remote-settings.json`, de la política administrada en disco y de `--settings` y `--disallowedTools` cuando puede leer el proceso de Claude Code. Antes de matchear, parte el comando, saca los mismos envoltorios y asignaciones que Claude Code y aplica deny y ask a cada subcomando. Si el segmento pesado ya coincide con una regla, el hook calla. Ante `heavylane run -- X` con `X` negado, niega. Ante la duda, considera que coincide.

Presupuesto de latencia: p95 < 100 ms. Entrada del hook ≤ 1 MiB.

## CLI

`run [--label --reserve --max-wait --timeout --explain] -- cmd` · `status [--json]` · `cancel <seq>` · `inside` · `classify [--json] -- cmd` · `hook claude-code [--print-config]`. Cada uno tiene su `--help`.

`status` separa lo confirmado (el `.lock` y los estados persistidos) de lo observado (huérfano). Muestra seq, no el token.

`inside` sale con 0 si corre adentro de un trabajo con su lugar.

`cancel <seq>` marca el ticket y manda `SIGTERM` al dueño verificado. Si es huérfano, termina el grupo con la regla de identidad.

## Límites

- La sesión es nueva y no hay terminal de control. Un comando que pide contraseña no anda.
- Un descendiente que cambia de grupo escapa de la limpieza: con `setsid`, y también con `timeout` sin `--foreground`.
- No hay Ctrl-Z.
- No se aísla ni se limita CPU o RAM.
- Un `policyHelper`, las reglas de la sesión y los `managedSettings` de un host embebido no son visibles para el hook.
- `Bash(heavylane run *)` en allow deja pasar el comando envuelto. No hay que ponerlo.
- Heavylane no es una barrera de seguridad.

## Invariantes

- INV-01. Nunca más de `slots` trabajos ocupando un slot de ejecución.
- INV-02. Entran en orden de seq.
- INV-03. Un dueño muerto suelta el `flock`.
- INV-04. Un timeout no deja nada vivo en el grupo.
- INV-05. Configuración inválida = 125.
- INV-06. Nada llega a un shell implícito.
- INV-07. Ningún argumento, ni el comando, en tickets, historial ni status. El ticket solo tiene el hash del token.
- INV-08. Un supervisor caído no traba la cola.
- INV-09. Se distingue confirmado de observado.
- INV-10. No se promete lo que no se hace.
- INV-11. El hook no oculta comandos a las reglas ni envuelve uno negado.

## Qué no está todavía

Faltan la medición de memoria y `stats`. Fuera de v1: daemon, prioridades en la fila, dashboard, cola distribuida, e instalador que edite `settings.json`.
