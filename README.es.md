# Heavylane

**Una fila para los comandos pesados de tu máquina.**

Dos terminales y tres agentes lanzan tests a la vez, y se traba todo. Con Heavylane corren de a uno, por orden de llegada.

[English](README.md)

![Dos agentes lanzan un trabajo; el segundo espera su turno](docs/demo.gif)

## Instalar

```bash
mkdir -p ~/.local/bin
curl -fsSL https://github.com/Nicolasgh91/heavylane/releases/latest/download/heavylane-$(uname -m)-linux.tar.gz | tar xz -C ~/.local/bin heavylane
```

Para Linux, x86 o ARM. Es un solo archivo, sin nada más que instalar. macOS es lo próximo.

## Usar

```bash
heavylane run -- pytest    # espera su turno y corre
heavylane status           # quién corre y quién espera
heavylane cancel 3         # saca al 3 de la fila
```

¿Querés que corran de a dos? En `~/.config/heavylane/config.toml`:

```toml
[scheduler]
slots = 2
```

Todas las opciones y los códigos de salida están en la [guía de uso](docs/usage.es.md).

## Con Claude Code

```bash
heavylane hook claude-code --print-config
```

Pegá el resultado en tu `settings.json`. Cuando el agente lance algo pesado, el hook le pide que use la fila.

## Por qué Heavylane

- **Sin daemon.** No queda nada corriendo de fondo.
- **Orden justo.** El que llegó primero entra primero.
- **Se recupera sola.** Si un proceso muere, la fila sigue.
- **Discreta.** No guarda los argumentos de tus comandos.

## Estado

Primera versión. Qué trae: [cambios](CHANGELOG.md). Qué sigue: [roadmap](ROADMAP.md).

## Contribuir

Sumar una herramienta a la lista de comandos pesados son dos líneas. Empezá por [CONTRIBUTING.md](CONTRIBUTING.md).

¿Cómo funciona por dentro? [Arquitectura](docs/architecture.md) y [decisiones](docs/decisions/).

[MIT](LICENSE)
