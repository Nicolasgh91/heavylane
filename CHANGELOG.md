# Cambios

## 0.1.0

La primera versión. Para Linux, x86 y ARM.

- **Una fila para los comandos pesados:** `heavylane run -- comando` espera su turno y corre. De a uno, o de a los que digas.
- **Orden de llegada.** Nadie se cuela.
- **Ver y sacar:** `heavylane status` y `heavylane cancel`.
- **Topes:** `--max-wait` para no esperar de más y `--timeout` para no correr de más.
- **Se recupera sola.** Si un proceso muere, la fila sigue y no queda nada suelto.
- **Hook de Claude Code.** Detecta un comando pesado y le pide al agente que use la fila. Respeta tus reglas de permisos.
- **No guarda los argumentos** de tus comandos.
