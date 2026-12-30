# 0007. Negar con prefijo mínimo

## Estado

Aceptada.

## Contexto

Si el hook reescribe el comando, las reglas de permisos se evalúan sobre el texto reescrito. Un `git push` que una regla niega puede quedar oculto dentro de un `bash -c` que el hook armó. Reescribir con `updatedInput` tiene el mismo efecto y además es invisible para el agente.

Tomar la cola en el hook y soltarla en PostToolUse deja el lugar ocupado si el agente no llega a ese evento.

## Decisión

El hook niega y sugiere anteponer `heavylane run --` solo al segmento pesado. Ejemplo: `heavylane run -- pytest && git push origin main`. El prefijo va delante de un envoltorio transparente: `heavylane run -- timeout 300 pytest`.

No se usa `bash -c`, no se vuelven a escapar comillas y no se usa `updatedInput`. Tampoco se toma la cola en el hook para soltarla en PostToolUse. El agente reintenta solo. La respuesta pide `run_in_background` y agrega `--max-wait`.

Si lo pesado está dentro de `bash -c` o de `$(…)`, el hook niega y lo explica. No reescribe por dentro.

Un segmento cuyo `argv[0]` es `heavylane` no produce decisión, para no entrar en bucle.

## Consecuencias

Las reglas siguen viendo el comando original, porque el hook no lo cambia. El agente ve la negación y el comando sugerido.
