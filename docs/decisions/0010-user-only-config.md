# 0010. Configuración solo del usuario

## Estado

Aceptada.

## Contexto

Una configuración de sistema o de proyecto puede cambiar el tope de la cola sin que el usuario lo vea. Un instalador que edita `settings.json` toca la configuración del agente.

## Decisión

La configuración vive en `~/.config/heavylane/config.toml` y es solo del usuario. Una clave o un tipo desconocido sale con 125. v1 no incluye un instalador que edite `settings.json`. `hook claude-code --print-config` imprime el fragmento para que el usuario lo pegue.

## Consecuencias

El comportamiento de la cola es el del archivo del usuario, o el de fábrica si el archivo no existe. Un error de configuración no se ignora.
