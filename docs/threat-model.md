# Modelo de amenazas

Heavylane no es una barrera de seguridad. Ordena comandos pesados de un mismo usuario. No aísla al comando, no confina un proceso hostil y no sustituye las reglas de permisos del agente.

## Activos

- El directorio de estado, sus locks y los tickets.
- El token de `HEAVYLANE_JOB_ID`, que vive en el entorno del padre y del hijo. En el ticket solo queda su SHA-256.
- El comando y sus argumentos, que viven en la memoria del padre.
- El historial, que no debe contener el comando ni `argv`.
- La configuración del usuario.
- Las reglas de permisos que el hook lee.

## Fronteras

- La cuenta del usuario frente a otras cuentas de la máquina.
- El directorio de estado frente al resto del sistema de archivos.
- El proceso del hook frente a la cola: el hook no entra a la cola.
- El proceso padre frente al grupo del comando.
- El archivo de configuración, que solo lee el usuario dueño.

## STRIDE

### Suplantación

Un pid reusado podría recibir una señal. La identidad es `(pid, start_time, boot_id)`. Un líder vivo con otro `start_time` no se señala. En Linux, la señal al dueño va por `pidfd`, y un grupo sin líder tiene que llevar el token del trabajo. `EPERM` en el grupo significa que no es nuestro.

Un `HEAVYLANE_JOB_ID` con un número de seq sería adivinable desde `status`. El entorno lleva un token de al menos 128 bits y el ticket guarda solo el hash. Un seq pelado no se acepta.

### Alteración

Un enlace simbólico o un directorio de otro usuario podría desviar la escritura. `securefs` abre el directorio una vez con `O_DIRECTORY|O_NOFOLLOW`, comprueba con `fstat` que el dueño es el uid efectivo y que el modo es `0700`, y opera con `dir_fd`. Los archivos se abren con `O_NOFOLLOW`.

Reemplazar el JSON de un ticket no debe soltar la vida del dueño. El `flock` vive en un archivo distinto, que no se renombra. Ver [decisions/0013-ticket-liveness.md](decisions/0013-ticket-liveness.md).

### Repudio

El historial es local y el usuario puede borrarlo. No es un registro de auditoría frente al propio usuario. Sí permite ver qué trabajos hubo, sin guardar el comando.

### Divulgación

`argv` no se escribe en tickets, historial ni `status`. `--label` es texto del usuario y queda a su cargo. `status` muestra seq, no el token.

### Denegación de servicio

Un JSON enorme, un lock retenido o una ráfaga de tickets pueden trabar la cola. Hay tope de tamaño, tope de slots y cuarentena para lo ilegible con el lock libre. Un dueño muerto suelta el `flock` al cerrarse el proceso. El lock del coordinador no se retiene durante un sleep.

Un ticket dañado lo vuelve a escribir su dueño. El historial se recorta: no pasa de 20 MB.

### Elevación

Heavylane no cambia de usuario y no concede permisos. Un descendiente con `setsid` sale del grupo y queda fuera de la supervisión. El hook niega y sugiere un prefijo; no reescribe el comando por detrás de las reglas de permisos.

Un agente podría envolver en `heavylane run` un comando que la persona prohibió. El hook mira cada `heavylane run` de la línea, esté donde esté, y compara lo de adentro con las reglas. Lo que no entiende cuenta como prohibido.

Si el hook falla, el comportamiento depende del código de salida documentado en [security.md](security.md).

## Fuera de alcance

Docker, daemon, cola distribuida y un instalador que edite `settings.json` no forman parte de v1. Un `policyHelper`, las reglas de la sesión y los `managedSettings` de un host embebido siguen sin ser visibles para el hook.
