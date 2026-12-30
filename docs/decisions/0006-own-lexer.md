# 0006. Lexer propio y UNKNOWN

## Estado

Aceptada.

## Contexto

`shlex` trata el salto de línea como espacio y no representa `;`, `&&`, tuberías, redirecciones ni `$(…)`. Un clasificador que no entiende un comando no puede afirmar que es liviano.

## Decisión

El lexer es propio. Cubre `; && || | & ( )`, saltos de línea, comillas, asignaciones, redirecciones, envoltorios, `bash -c` y `$(…)` hasta 4 niveles. Lo que no soporta es UNKNOWN. El clasificador no ejecuta nada.

## Consecuencias

Un comando raro no se declara SAFE por omisión. `hook.unknown` decide si UNKNOWN se deja pasar, se pregunta o se niega. De fábrica es `allow`.
