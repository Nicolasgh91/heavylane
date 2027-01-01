# Contribuir

## Correr todo en 5 minutos

```bash
bash scripts/ci.sh
```

Hace falta [Rust](https://rustup.rs) y, para los tests, Python 3.11 a 3.14. La única dependencia es `libc`.

Para probar una regla nueva:

```bash
heavylane classify -- 'tu comando'
```

## Primer PR

El camino más corto es agregar una herramienta pesada: un bloque en `src/classify/default_rules.toml` y una fila en `tests/classifier/cases.json`. No hace falta entender el scheduler.

## DCO

Los PR externos llevan `Signed-off-by` en cada commit, según [Developer Certificate of Origin](https://developercertificate.org/).

```text
Signed-off-by: Nombre Apellido <correo>
```

## Conducta

Este proyecto sigue el [Contributor Covenant](CODE_OF_CONDUCT.md).
