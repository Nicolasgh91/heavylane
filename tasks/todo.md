# Pasar a Rust

Mismos comandos, mismos archivos, misma configuración. Cambia el lenguaje.

## 1. La fila

- [x] T-00 README y tareas
- [x] T-01 Cerrar la versión en Python
- [x] T-02 Base de Rust y su CI
- [x] T-03 Tests que corren contra las dos versiones
- [x] T-04 JSON, TOML y SHA-256 propios
- [x] T-05 Tickets, historial y orden de la fila
- [x] T-06 Procesos, señales y recuperación
- [x] T-07 `run`, `status`, `cancel` e `inside`
- [x] T-08 Prueba final: 40 procesos, fallas al azar, nunca dos a la vez

## 2. El hook

- [x] T-14 Detección de comandos y hook de Claude Code
- [ ] T-15 Sacar la versión en Python

## Reglas

- Ningún test se afloja ni se pierde en el camino.
- Una sola dependencia: `libc`.
- `unsafe` en un solo archivo.

## Con el repo público

- [ ] macOS: con cien procesos a la vez, a veces uno falla con «No such file or directory» al entrar. Arreglarlo y volver a prender su control.
