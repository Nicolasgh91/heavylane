# 0012. Cancel sin plano de control

## Estado

Aceptada.

## Contexto

Sin daemon no hay un proceso central al que pedirle que mate un trabajo. El cancel tiene que funcionar entre procesos que solo comparten el directorio de estado.

## Decisión

`cancel <seq>` marca el ticket y manda `SIGTERM` al dueño verificado con la regla de identidad. El dueño sale de la cola o termina su grupo. Si el trabajo es huérfano, se termina el grupo. No hay socket ni plano de control.

El dueño puede ver `cancel_requested` y terminar el grupo antes de que llegue ese `SIGTERM`. Al cerrar el wait restaura el handler de la CLI, y antes de salir ignora `SIGTERM` hasta que el proceso termina. La señal tardía no cambia el 143.

## Consecuencias

Cancelar depende de que el dueño siga siendo el proceso anotado. Si el dueño ya murió y el grupo sigue vivo, el cancel trata el trabajo como huérfano.
