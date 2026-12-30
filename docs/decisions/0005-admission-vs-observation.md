# 0005. Admisión separada de la observación

## Estado

Aceptada.

## Contexto

Mezclar la decisión de admisión con la lectura de locks, memoria y procesos hace imposible probar la regla sin arrancar la cola.

## Decisión

`decide(snapshot, job_id, limits, available)` es pura. Recibe un snapshot ya armado y devuelve `Admit` o `Wait`. No lee disco ni procesos.

Lo confirmado es el `.lock` y los estados persistidos `waiting`, `admitted` y `running`. Lo observado es `orphaned` y la memoria. `status` muestra las dos cosas por separado.

## Consecuencias

La admisión se puede enumerar sobre snapshots chicos. Un fallo al medir memoria no se esconde dentro de `decide`: el llamador decide qué snapshot le pasa.
