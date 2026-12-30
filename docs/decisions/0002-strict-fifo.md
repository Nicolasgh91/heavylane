# 0002. FIFO estricto

## Estado

Aceptada.

## Contexto

Si un trabajo más nuevo puede adelantar a uno que espera, un comando largo puede quedar atrás sin límite. Las prioridades quedan fuera de v1.

## Decisión

Solo entra el primero en espera, el de menor seq, y solo si hay lugar: corriendo más huérfanos menor que `slots`, reservas más la suya dentro del presupuesto, y memoria disponible al menos `min_available`. El seq se asigna bajo el lock del coordinador.

## Consecuencias

El orden de admisión es el orden de seq. Un trabajo que no cabe al frente espera, aunque uno posterior sí quepa.
