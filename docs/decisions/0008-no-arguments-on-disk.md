# 0008. Sin argumentos en disco

## Estado

Aceptada.

## Contexto

Un comando puede llevar un secreto en sus argumentos. El directorio de estado lo leería cualquiera que pueda leer los archivos del usuario, y `status` lo mostraría.

## Decisión

`argv` vive solo en la memoria del padre. El ticket guarda `exe` y `argc`, no los argumentos. El historial no guarda el comando ni `argv`: id de regla, label, seq, outcome y tiempos.

`HEAVYLANE_JOB_ID` es un token aleatorio de al menos 128 bits. El ticket guarda solo su SHA-256. `status` muestra seq, no el token. `--label` es texto del usuario.

## Consecuencias

Un secreto en un argumento no aparece en el directorio de estado. Quien lea `status` no obtiene el token con el que un proceso anidado se haría pasar por el trabajo.
