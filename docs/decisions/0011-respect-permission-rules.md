# 0011. Respetar las reglas de permisos

## Estado

Aceptada.

## Contexto

El hook ve el comando antes que el flujo normal de permisos. Si niega o deja pasar sin mirar las reglas, puede ocultar un comando que el usuario ya había negado, o preguntar por uno que el usuario ya había resuelto.

## Decisión

`permissions.py` lee deny y ask de los `settings.json` de usuario, proyecto y local, del `settings.local.json` del root del repositorio, del caché `remote-settings.json`, de la política administrada en disco y de `--settings` y `--disallowedTools` cuando puede leer el proceso de Claude Code. Antes de matchear, parte el comando y saca los mismos envoltorios y asignaciones que Claude Code. Si el segmento pesado ya coincide con una regla, el hook calla y manda la regla original. Ante `heavylane run -- X` con `X` negado, niega. Ante la duda, considera que coincide.

Un `policyHelper`, las reglas de la sesión y los `managedSettings` de un host embebido siguen sin verse. `Bash(heavylane run *)` en allow deja pasar el comando envuelto; no hay que ponerlo.

## Consecuencias

Una regla que niega `git push origin main` sigue aplicando al comando original. Lo que el hook no puede ver queda documentado como límite.
