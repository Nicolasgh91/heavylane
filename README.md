# Heavylane

**Una fila para los comandos pesados de tu máquina.**

Dos terminales y tres agentes lanzan tests a la vez, y se traba todo. Con Heavylane corren de a uno, por orden de llegada.

[English](README.en.md)

![Dos agentes lanzan un trabajo; el segundo espera su turno](docs/demo.gif)

## Instalar

```bash
git clone https://github.com/Nicolasgh91/heavylane
cargo install --locked --path heavylane
```

Un solo binario, en Linux o macOS. Para compilarlo hace falta [Rust](https://rustup.rs).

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

En desarrollo, antes de la primera versión. Lo que sigue está en el [roadmap](ROADMAP.md).

## Contribuir

Sumar una herramienta a la lista de comandos pesados son dos líneas. Empezá por [CONTRIBUTING.md](CONTRIBUTING.md).

¿Cómo funciona por dentro? [Arquitectura](docs/architecture.md) y [decisiones](docs/decisions/).

[MIT](LICENSE)
