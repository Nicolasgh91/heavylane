# Tests de contrato

Prueban el binario desde afuera. Se corren con `scripts/ci.sh`.

- `existing.py`: los tests de integración que vienen de la versión en Python, **sin tocarlos**.
- `test_order.py`: cien procesos en orden.
- `test_recovery.py`: cortes en cada punto, señales, huérfanos y archivos dañados.
- `test_stress.py`: cuarenta procesos con fallas al azar.
- `test_commands.py`: comandos, historial y argumentos.
- `test_formats.py`: JSON, TOML y SHA-256 contra los de Python.
- `test_hook.py`: `classify` y el hook. `commands.json` tiene dos mil comandos con lo que respondía la versión en Python.

## De Python a Rust

Dónde quedó cada test de la versión en Python, que se sacó el 01/01/2027.

| Test de Python | Ahora |
| --- | --- |
| `test_admission` (2) y `test_branches.AdmissionBranches` (2) | `src/core/admission.rs` |
| `test_branches`: enlaces, permisos, tamaño, borrar lo que no está (3) | `src/storage/securefs.rs` |
| `test_branches`: ticket roto y contador roto | `test_recovery.py`: cuarentena y contador |
| `test_branches`: pedir, esperar, mirar, cancelar y soltar; el segundo entra cuando sale el primero; ticket sin dueño (3) | `test_recovery.py` y `test_order.py` |
| `test_branches`: reserva mayor que el presupuesto | `test_commands.py` |
| `test_tickets` (2) | `test_recovery.py`: ticket roto y cuarentena |
| `test_config` (4) | `src/config.rs` |
| `test_phase2`: cómo termina una espera; token; contador (2) | `test_commands.py` y `test_recovery.py` |
| `test_phase2`: el primero limpia al huérfano | `test_recovery.py` |
| `test_phase2`: tope y cancelar; anidado (2) | `test_recovery.py` y `existing.py` |
| `test_phase2`: identidad reutilizada | `src/system/process.rs` |
| `test_phase2`: el historial saltea versiones desconocidas | Sin par: en Rust todavía nadie lee el historial. Llega con `stats` |
| `test_supervisor` (6) | `tests/cli.rs`, `test_commands.py` y `existing.py` |
| `test_queue` y `test_crash` (2) | `test_order.py` y `test_recovery.py` |
| `test_layers` (12) | `tests/layers.rs`. Los de `importlib` y las rutas relativas no aplican en Rust |
| `test_late_sigterm_after_cancel_keeps_exit_143` | `test_recovery.py`: señales durante todo el cierre |
| `test_classify` y `test_classify_branches` (15) | `src/classify/*.rs`; los del historial, en `test_hook.py` |
| `test_cases` (2) | `src/classify/classifier.rs`, con el mismo `cases.json`; lo del azar, en `test_hook.py` |
| `test_hook`, permisos (10) | `tests/permissions.rs` |
| `test_hook`, decisiones y tiempo (10) | `src/integrations/claude_code/adapter.rs` y `test_hook.py` |
| `integration/test_classify` (3) | `existing.py` |
