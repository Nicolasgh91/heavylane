# 0003. Los huérfanos ocupan lugar

## Estado

Aceptada. La [0014](0014-rust.md) suma una prueba para los grupos sin líder.

## Contexto

Si el supervisor muere y el grupo del comando sigue vivo, ese trabajo sigue consumiendo la máquina. Ignorarlo rompería el tope de slots.

## Decisión

`orphaned` no se persiste. Se deriva al observar: el `.lock` del ticket está libre, el grupo sigue vivo y el boot es el mismo. Ese trabajo ocupa un slot.

El primero en espera le manda TERM y, si hace falta, KILL. El ticket huérfano guarda `term_sent_at` (reloj monotónico, mismo boot) para que esa secuencia sobreviva a un cambio del primer waiter.

Regla de grupo:

- `killpg(pgid, 0)` con `ESRCH`: el grupo está muerto.
- `EPERM`: no es nuestro; no se señala.
- Líder ausente y grupo vivo: es nuestro, porque el kernel no recicla un pid que sigue siendo pgid. En Linux, además, algún proceso tiene que llevar el token del trabajo.
- Líder vivo con otro `start_time`: el pid se reusó; no se señala.

La identidad es `(pid, start_time, boot_id)`. En Linux, campo 22 de `/proc/<pid>/stat` y `/proc/sys/kernel/random/boot_id`. En macOS, `/bin/ps -o lstart= -p` y `/usr/sbin/sysctl -n kern.boottime`, con rutas absolutas y sin shell. No hay fallback de runtime.

## Consecuencias

Un huérfano retrasa la cola hasta que su grupo termina. No se señala un pid reusado.
