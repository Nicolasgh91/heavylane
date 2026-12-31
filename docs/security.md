# Seguridad del hook

Heavylane no es una barrera de seguridad. El hook de Claude Code niega un comando pesado y sugiere un prefijo. No reescribe el comando por detrás de las reglas de permisos.

## Códigos de salida

Contrato documentado en [Hooks reference](https://code.claude.com/docs/en/hooks), sección «Exit code output»:

- Salir con 0 y sin salida deja la llamada en el flujo normal de permisos. El silencio no aprueba el comando.
- Salir con 2 bloquea la llamada. El mensaje es el stderr del hook.
- Cualquier otro código es un error no bloqueante: el comando corre, salvo que el hook tenga `"onFailure": "block"`.

Ese campo está definido en la misma referencia, sección «Block the action when a hook fails». Requiere Claude Code v2.1.295 o posterior. El fragmento de `heavylane hook claude-code --print-config` no lo activa: si el hook falla, el comando corre.

## Qué hace el hook

- SAFE: sale con 0 y sin salida.
- HEAVY: `permissionDecision: "deny"` con el comando sugerido, `run_in_background` y `--max-wait`.
- UNKNOWN: según `hook.unknown` (`allow`, `ask` o `deny`). De fábrica, `allow`.
- HEAVY dentro de `bash -c` o `$(…)`: niega y explica. No reescribe por dentro.
- `argv[0]` con basename `heavylane`: ninguna decisión, salvo que el comando interior coincida con una regla deny o ask.
- Un segmento que asigna `HEAVYLANE_*`: deny con explicación.

La entrada máxima es 1 MiB. Si el JSON no se puede leer, el hook sale con 0 y sin salida.

## Permisos

`permissions.py` lee deny y ask de:

- `~/.claude/settings.json`
- `.claude/settings.json`
- `.claude/settings.local.json`

Si el segmento pesado ya coincide con una regla, el hook calla. Ante `heavylane run -- X` con `X` negado o en ask, niega. Ante la duda, considera que coincide.

No ve políticas administradas ni `--disallowedTools`. `Bash(heavylane run *)` en allow deja pasar el comando envuelto: no hay que ponerlo.
