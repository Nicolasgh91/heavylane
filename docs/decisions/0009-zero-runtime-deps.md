# 0009. Cero dependencias de runtime

## Estado

Enmendada por la [0014](0014-rust.md): la versión en Python, de la que habla esta decisión, se sacó el 01/01/2027.

## Contexto

La cola corre en la máquina del usuario, a menudo delante de un agente. Cada dependencia de runtime es código que hay que auditar y actualizar.

## Decisión

El runtime usa solo la biblioteca estándar de Python ≥ 3.11. ruff, mypy, bandit, coverage y build son extras de desarrollo. No viajan en el wheel de runtime.

## Consecuencias

La instalación no resuelve un árbol de paquetes. El código tiene que cubrir con la biblioteca estándar lo que otra librería haría, incluido el lexer y la lectura de TOML.
