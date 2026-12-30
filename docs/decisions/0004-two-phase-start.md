# 0004. Arranque en dos tiempos

## Estado

Aceptada.

## Contexto

Si el hijo ejecuta el comando antes de que el padre anote su identidad, una muerte del padre deja un proceso que la cola no puede reconocer.

## Decisión

El hijo arranca, espera en un pipe y no usa stdin. El padre anota la identidad del hijo y recién entonces escribe en el pipe. Si el padre muere antes, el hijo lee EOF y no ejecuta.

Antes de `execvp`, el bootstrap y el camino anidado restauran `SIG_DFL` para `SIGPIPE` y `SIGXFSZ`. Python arranca con `SIGPIPE` ignorado, y `execvp` conserva esa disposición. Sin el reset, `heavylane run -- yes | head -n1` no terminaría como el comando pelado.

## Consecuencias

Hay un proceso intermedio entre el supervisor y el comando. La identidad del hijo queda registrada antes de que el comando corra. Las señales de pipe y de tamaño de archivo vuelven al comportamiento por defecto del comando.
