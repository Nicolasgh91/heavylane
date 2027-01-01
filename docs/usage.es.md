# Guía de uso

[English](usage.md)

## Instalar

```bash
mkdir -p ~/.local/bin
curl -fsSL https://github.com/Nicolasgh91/heavylane/releases/latest/download/heavylane-$(uname -m)-linux.tar.gz | tar xz -C ~/.local/bin heavylane
```

Si después no encuentra `heavylane`, falta `~/.local/bin` en tu `PATH`.

**Para verificar lo que bajaste**, cada versión trae un archivo `SHA256SUMS`:

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

**Para compilarlo** hace falta [Rust](https://rustup.rs):

```bash
git clone https://github.com/Nicolasgh91/heavylane
cargo install --locked --path heavylane
```

**Para sacarlo:** borrá `~/.local/bin/heavylane`, `~/.config/heavylane` y `~/.local/state/heavylane`.

## Correr algo

```bash
heavylane run -- pytest -q
```

El `--` separa las opciones de Heavylane de tu comando. La salida de tu comando no se toca: lo de Heavylane va a stderr.

| Opción | Para qué |
| --- | --- |
| `--label texto` | El nombre que se ve en `status` |
| `--max-wait 10m` | Irse si el turno no llega en ese tiempo |
| `--timeout 30m` | Cortar el comando si corre más que eso. Cuenta desde que arranca |
| `--reserve 2GiB` | Cuánta memoria anotar contra el presupuesto de la configuración |
| `--explain` | Mostrar los topes y no correr nada |

Los tiempos se escriben `90s`, `10m` o `1h30m`.

## Cómo terminó

La última línea en stderr lo dice: `heavylane: outcome=completed seq=7`.

| Código | `outcome` | Qué pasó |
| --- | --- | --- |
| El del comando | `completed` o `failed` | Corrió hasta el final |
| 75 | `abandoned` | Venció `--max-wait`. El comando no corrió |
| 124 | `timeout` | Venció `--timeout` |
| 125 | `internal_error` | Falló Heavylane o la configuración no es válida |
| 126 o 127 | `launch_error` | El comando no pudo arrancar |
| 143 | `cancelled` | Lo cancelaron |
| 128+N | `signaled` | Terminó por la señal N |

Tu comando puede devolver esos mismos números. Ante la duda, mirá `outcome`.

## Ver la fila

```bash
heavylane status          # para leer
heavylane status --json   # para un script
heavylane cancel 7        # saca al 7, o lo corta si está corriendo
heavylane inside          # 0 si ya estás adentro de un turno, 1 si no
```

Un `heavylane run` adentro de otro no vuelve a hacer la fila.

## Configurar

`~/.config/heavylane/config.toml`. Si no existe, valen estos valores:

```toml
version = 1

[scheduler]
slots = 1               # cuántos a la vez, de 1 a 64
poll_interval = "200ms" # cada cuánto mira si le toca

[limits]
timeout = "30m"
grace = "10s"           # cuánto espera antes de cortar por la fuerza

[hook]
unknown = "allow"       # ante un comando que no entiende: allow, ask o deny
max_wait = "10m"        # el --max-wait que le sugiere al agente
```

Para sumar un comando pesado tuyo:

```toml
[[hook.heavy]]
argv = ["terraform", "apply"]

[[hook.heavy]]
command = "gcloud"
any_arg = "deploy"
```

Una clave mal escrita es un error, no se ignora. `heavylane classify -- terraform apply` te dice cómo lo toma.

Hay también una sección `[memory]`. Por ahora solo funciona `budget`, junto con `--reserve`: Heavylane todavía no mide la memoria.

## Con Claude Code

```bash
heavylane hook claude-code --print-config
```

Pegá el resultado en `~/.claude/settings.json`. Si ahí ya tenés `hooks`, sumá solo el bloque de adentro.

Cuando el agente lanza algo pesado, el hook lo frena y le da el comando con el prefijo puesto. El agente lo relanza en segundo plano y sigue con otra cosa hasta que termina.

- Si el hook no actúa, probá con la ruta completa del programa en `"command"`.
- No pongas `Bash(heavylane run *)` entre lo permitido: dejaría pasar cualquier comando envuelto.

## Qué guarda

En `~/.local/state/heavylane`: los turnos en curso y un historial con la hora, el número, la etiqueta y cómo terminó cada uno. Nunca los argumentos. El historial se recorta solo: no pasa de 20 MB.

## Hasta dónde llega

- Ordena cuántos comandos corren. No limita cuánta CPU ni memoria usan.
- Un comando que pide una contraseña por la terminal no anda.
- Un proceso que se separa de su grupo, con `setsid` o con `timeout` sin `--foreground`, puede quedar vivo después de un corte.
- No es una barrera de seguridad.
