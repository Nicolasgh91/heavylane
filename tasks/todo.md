# Migración a Rust

Se conserva el contrato: FIFO, lugares, recuperación, cancelación y observabilidad. Mismos comandos, salidas, archivos y configuración. Una sola librería: `libc`.

## Etapa 1. La cola

- [ ] **T-00. README, diagramas y tareas.** Listo cuando: el PR está mergeado.
- [ ] **T-01. Cerrar la versión en Python.** La señal tardía, con su test. Listo cuando: el PR #1 está mergeado con el CI en verde.
- [ ] **T-02. Base de Rust.** `Cargo.toml`, `rust-toolchain.toml`, CI y ADR 0014 (enmienda el 0009). Depende de T-01. Listo cuando: el CI corre formato, `clippy` y tests, y falla si `Cargo.lock` tiene algo más que `heavylane` y `libc`.
- [ ] **T-03. Tests de contrato.** `tests/contract/`, contra el programa de `HEAVYLANE_CMD`. Depende de T-01. Listo cuando: pasan con la versión en Python.
- [ ] **T-04. `encoding`.** JSON, TOML y SHA-256. Depende de T-02. Listo cuando: miles de entradas con semilla fija dan lo mismo que `json`, `tomllib` y `hashlib`.
- [ ] **T-05. `storage` y `core`.** Archivos, tickets, historial, admisión y scheduler. Depende de T-04. Listo cuando: INV-01 e INV-02 pasan con la enumeración exhaustiva; un ticket roto no traba la cola; perder `sequence` no repite números; cada evento lleva la hora.
- [ ] **T-06. `system` y `execution`.** Identidad, señales, arranque en dos tiempos, tope de tiempo, huérfanos y anidado. Depende de T-02. Listo cuando: INV-03, INV-04, INV-06 e INV-08 pasan con un nieto que ignora TERM; un grupo ajeno no recibe señales; `yes | head -n1` termina como el comando pelado.
- [ ] **T-07. `cli` y `config`.** `run`, `status`, `cancel` e `inside`. Depende de T-05 y T-06. Listo cuando: los tests de contrato de la cola pasan con Rust, más INV-05, INV-07, INV-09 e INV-10.
- [ ] **T-08. Prueba final de la cola.** Depende de T-03 y T-07. Listo cuando:
  - la cola mixta Python y Rust respeta el orden en las dos direcciones;
  - 40 procesos con fallas al azar: nunca hay dos corriendo y no queda nada vivo;
  - cada test interno de Python tiene su par en Rust o un motivo escrito;
  - está medida la memoria de 10 clientes esperando, en los dos;
  - la cobertura es de 90 % en `core`, `storage`, `execution` y `encoding`;
  - el README dice que la cola en Rust funciona y cómo se instala.

## Etapa 2. El clasificador y el hook

- [ ] **T-14. `classify` y `hook claude-code`.** Depende de T-08. Listo cuando: `cases.json` y los tests del hook dan lo mismo en los dos, INV-11 pasa y el p95 del hook es menor a 100 ms.
- [ ] **T-15. Sacar la versión en Python.** Depende de T-14. Listo cuando: Python queda solo para `tests/contract/`, y README, CONTRIBUTING y ROADMAP están al día.

T-09 a T-13 son de la instalación en una máquina propia y no viven en este repo.

## Después

- [ ] Abrir los 5 good first issues. Se revisan: hoy describen la versión en Python.
- [ ] Revisar el arreglo de seguridad del hook y etiquetar `v0.1.0a1`.
- [ ] Memoria, rotación del historial y `stats`.
