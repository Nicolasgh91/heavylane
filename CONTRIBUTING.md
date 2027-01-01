# Contribuir

## Correr todo en 5 minutos

```bash
python -m pip install -e ".[dev]"
bash scripts/ci.sh
```

La versión en Rust se controla con:

```bash
bash scripts/ci-rust.sh
```

Hace falta Python ≥ 3.11. El runtime no tiene dependencias fuera de la biblioteca estándar.

Para probar una regla nueva:

```bash
heavylane classify -- 'tu comando'
```

## Primer PR

El camino más corto es agregar una herramienta pesada: un bloque en `src/heavylane/classify/default_rules.toml` y una fila en `tests/classifier/cases.json`. No hace falta entender el scheduler.

## DCO

Los PR externos llevan `Signed-off-by` en cada commit, según [Developer Certificate of Origin](https://developercertificate.org/).

```text
Signed-off-by: Nombre Apellido <correo>
```

## Conducta

Este proyecto sigue el [Contributor Covenant](CODE_OF_CONDUCT.md).
