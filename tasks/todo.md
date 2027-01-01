# Tareas

## v0.1.0

- [x] Ayuda en cada comando
- [x] El historial se recorta solo
- [x] Un solo freno del hook aunque haya varios comandos pesados
- [x] El hook, probado con sesiones reales
- [x] Guía de uso y registro de cambios
- [x] Armado de la versión para Linux, x86 y ARM
- [ ] Publicarla

## v0.2.0

- [ ] Perfiles por comando: tope de tiempo, prioridad de procesador y variables de entorno
- [ ] Bajar los contenedores que un comando deja corriendo
- [ ] `heavylane stats`: esperas, duración, CPU y memoria

## Con el repo público

- [ ] macOS: con cien procesos a la vez, a veces uno falla con «No such file or directory» al entrar. Arreglarlo y volver a prender su control.

## Reglas

- Ningún test se afloja ni se pierde en el camino.
- Una sola dependencia: `libc`.
- `unsafe` en un solo archivo.
