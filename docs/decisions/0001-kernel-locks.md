# 0001. Sin daemon; locks del kernel

## Estado

Aceptada.

## Contexto

Un daemon añadiría un proceso permanente, un protocolo y un punto de fallo. La cola tiene que sobrevivir a la muerte de cualquiera de sus clientes.

## Decisión

No hay daemon. El orden y la exclusión los dan `flock` sobre `coordinator.lock` y sobre el lock de cada ticket. Cada `heavylane run` espera con sondeo: toma el lock del coordinador, mira, decide, lo suelta y duerme `poll_interval` más un jitter. El lock del coordinador no se retiene durante el sleep, el wait del hijo ni la gracia de TERM a KILL.

## Consecuencias

La recuperación es del kernel: un proceso muerto suelta su `flock`. La latencia de espera queda acotada por `poll_interval`, de fábrica 200 ms, con máximo de 1 s.
