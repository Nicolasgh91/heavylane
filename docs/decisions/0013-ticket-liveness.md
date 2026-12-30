# 0013. La vida del ticket es un archivo de lock distinto

## Estado

Aceptada.

## Contexto

Actualizar un ticket con temporal y `rename` cambia el inode. Si el `flock` viviera en ese JSON, el reemplazo soltaría el lock. Un dueño vivo se vería como huérfano y recibiría TERM o KILL, o se admitiría otro trabajo encima. Eso rompe INV-01.

## Decisión

Cada ticket son dos archivos:

- `tickets/<seq>.lock`, vacío. El dueño lo tiene con `flock` durante toda la vida del trabajo. Nunca se renombra ni se reemplaza. La vida se lee solo de este archivo.
- `tickets/<seq>.json`, con los datos. Cada update es temporal, `fsync`, `rename` y `fsync` del directorio, bajo el lock del coordinador.

`scan`, con el lock del coordinador tomado, borra un `.lock` suelto o un `.json` suelto cuando el `.lock` no está tomado.

## Consecuencias

El dueño abre el `.lock` una vez y lo mantiene abierto. Quien observa la cola prueba el `flock` del `.lock` y lee el JSON por separado. Un JSON a medio reemplazar no cambia quién está vivo.
