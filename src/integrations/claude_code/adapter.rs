//! Responde a Claude Code antes de cada comando. No conoce la cola.

use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use crate::classify::classifier::{Classification, Verdict, classify, suggest};
use crate::classify::rules::Rules;
use crate::config::{self, Config, OnUnknown};
use crate::core::model::Event;
use crate::encoding::json::{self, Object, Value};
use crate::error::{Error, Result};
use crate::integrations::claude_code::permissions::{self, Sources, is_restricted, is_wrapped_restricted};
use crate::storage::history;
use crate::storage::securefs::StateDir;

const MAX_INPUT: u64 = 1024 * 1024;

const PRINT_CONFIG: &str = r#"{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "heavylane hook claude-code"
          }
        ]
      }
    ]
  }
}
"#;

/// Callar deja el comando en el flujo normal de permisos: no lo aprueba.
pub enum Decision {
    Silent,
    Deny(String),
    Ask(String),
}

pub fn main(args: &[String]) -> Result<u8> {
    let mut stdout = std::io::stdout();
    match args {
        [] => {}
        [flag] if flag == "--print-config" => {
            stdout.write_all(PRINT_CONFIG.as_bytes())?;
            return Ok(0);
        }
        _ => return Err(Error::new("usage: heavylane hook claude-code [--print-config]")),
    }
    let mut input = Vec::new();
    std::io::stdin().take(MAX_INPUT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > MAX_INPUT {
        return Ok(0);
    }
    let Some((command, cwd)) = json::parse(&input).as_ref().and_then(read_request) else {
        return Ok(0);
    };
    // Una configuración rota no puede frenar todos los comandos de la persona.
    let Ok(config) = config::load() else {
        return Ok(0);
    };
    let found = classify(&command, &Rules::load(&config.hook_heavy)?);
    record(&found);
    let (name, reason) = match decide(&command, &found, &config, &rules_for(&cwd)?) {
        Decision::Silent => return Ok(0),
        Decision::Deny(reason) => ("deny", reason),
        Decision::Ask(reason) => ("ask", reason),
    };
    let answer = Object::from([
        ("hookEventName".to_owned(), "PreToolUse".into()),
        ("permissionDecision".to_owned(), name.into()),
        ("permissionDecisionReason".to_owned(), Value::Str(reason)),
    ]);
    let answer = Value::Object(Object::from([("hookSpecificOutput".to_owned(), Value::Object(answer))]));
    stdout.write_all((json::write(&answer) + "\n").as_bytes())?;
    Ok(0)
}

fn read_request(input: &Value) -> Option<(String, PathBuf)> {
    let input = input.as_object()?;
    if input.get("tool_name")?.as_str()? != "Bash" {
        return None;
    }
    let command = input.get("tool_input")?.as_object()?.get("command")?.as_str()?;
    let cwd = input.get("cwd").and_then(Value::as_str).filter(|cwd| !cwd.is_empty()).unwrap_or(".");
    (!command.is_empty()).then(|| (command.to_owned(), PathBuf::from(cwd)))
}

fn rules_for(cwd: &Path) -> Result<Vec<String>> {
    Ok(permissions::load_rules(&Sources {
        cwd,
        config: &permissions::config_dir(&config::home()?),
        managed: permissions::managed_dir(),
        arguments: permissions::claude_arguments().as_deref(),
    }))
}

/// Anota el veredicto, nunca el comando. Que falle no cambia la respuesta.
fn record(found: &Classification) {
    let event = Event::named("command_classified").with("verdict", found.verdict.name()).with("rule", &*found.rule);
    if let Ok(state) = config::state_dir().and_then(|path| StateDir::open(&path)) {
        let _ = history::append(&state, &event);
    }
}

#[must_use]
pub fn decide(command: &str, found: &Classification, config: &Config, rules: &[String]) -> Decision {
    if found.verdict == Verdict::DenyEnv {
        return Decision::Deny(
            "This command sets a HEAVYLANE_* variable, and that would skip the queue. Run it without it.".to_owned(),
        );
    }
    // Con sintaxis que no se entiende no se sabe qué envuelve: cuenta como restringido.
    let hides = found.wrapped.iter().any(|inner| is_wrapped_restricted(inner, rules))
        || (found.verdict == Verdict::Unknown && command.contains("heavylane") && !rules.is_empty());
    if hides {
        return Decision::Deny("The permission rules already deny or ask about the command inside heavylane run. Wrapping it does not change that.".to_owned());
    }
    match found.verdict {
        Verdict::Heavy => {
            let segments = found.heavy.iter().filter_map(|heavy| command.get(heavy.start..heavy.end));
            if is_restricted(command, rules) || segments.into_iter().any(|segment| is_restricted(segment, rules)) {
                // Ya hay una regla para esto: que hable ella.
                return Decision::Silent;
            }
            if found.is_nested() {
                return Decision::Deny(
                    "There is a heavy command inside bash -c, $(...) or (...). \
                     Run it on its own, with heavylane run -- in front."
                        .to_owned(),
                );
            }
            let suggested = suggest(command, &found.heavy, &duration(config.hook_max_wait));
            Decision::Deny(format!(
                "This is a heavy command and has to wait for its turn. Run this instead, with run_in_background: {suggested}"
            ))
        }
        Verdict::Unknown => {
            let reason = "Heavylane could not understand this command.".to_owned();
            match config.hook_unknown {
                OnUnknown::Allow => Decision::Silent,
                OnUnknown::Ask => Decision::Ask(reason),
                OnUnknown::Deny => Decision::Deny(reason),
            }
        }
        _ => Decision::Silent,
    }
}

fn duration(seconds: f64) -> String {
    if seconds % 60.0 == 0.0 { format!("{}m", seconds / 60.0) } else { format!("{seconds}s") }
}

#[cfg(test)]
mod tests {
    use super::{Decision, decide, duration};
    use crate::classify::classifier::classify;
    use crate::classify::rules::Rules;
    use crate::config::{Config, OnUnknown};

    fn ask_with(command: &str, config: &Config, rules: &[&str]) -> Decision {
        let rules: Vec<_> = rules.iter().map(|rule| (*rule).to_owned()).collect();
        decide(command, &classify(command, &Rules::load(&[]).expect("de fábrica")), config, &rules)
    }

    fn ask(command: &str, rules: &[&str]) -> Decision {
        ask_with(command, &Config::default(), rules)
    }

    #[test]
    fn what_is_not_heavy_is_silent() {
        for command in ["ls", "heavylane run -- pytest", "heavylane status", "heavylane", "echo 'sin cerrar"] {
            assert!(matches!(ask(command, &["Bash(git push *)"]), Decision::Silent), "{command}");
            assert!(matches!(ask(command, &[]), Decision::Silent), "{command}");
        }
    }

    #[test]
    fn a_heavy_command_gets_the_prefix() {
        let Decision::Deny(reason) = ask("pytest && git push origin main", &[]) else { panic!("no niega") };
        assert!(reason.contains("heavylane run --max-wait 10m -- pytest && git push origin main"));
        assert!(reason.contains("run_in_background"));
    }

    #[test]
    fn two_heavy_commands_take_one_answer() {
        let Decision::Deny(reason) = ask("pytest && make test", &[]) else { panic!("no niega") };
        let (_, suggested) = reason.split_once("run_in_background: ").expect("trae el comando");
        assert_eq!(suggested, "heavylane run --max-wait 10m -- pytest && heavylane run --max-wait 10m -- make test");
        assert!(matches!(ask(suggested, &[]), Decision::Silent));
        // Con uno adentro de otro no alcanza el prefijo, esté primero o último.
        for command in ["pytest; echo $(make test)", "echo $(make test); pytest"] {
            let Decision::Deny(reason) = ask(command, &[]) else { panic!("no niega {command}") };
            assert!(reason.contains("bash -c"), "{command}");
        }
    }

    #[test]
    fn a_nested_heavy_command_gets_no_rewrite() {
        for command in ["bash -c 'pytest'", "echo $(pytest)"] {
            let Decision::Deny(reason) = ask(command, &[]) else { panic!("no niega {command}") };
            assert!(reason.contains("bash -c") && !reason.contains("--max-wait"));
        }
    }

    #[test]
    fn an_existing_rule_speaks_for_itself() {
        for command in ["pytest -q", "timeout 30 pytest", "ls; pytest"] {
            assert!(matches!(ask(command, &["Bash(pytest *)"]), Decision::Silent), "{command}");
        }
    }

    #[test]
    fn wrapping_a_forbidden_command_is_denied() {
        for command in [
            "heavylane run --max-wait 10m -- timeout 30 git push",
            "heavylane run -- git push origin main; echo `date`",
            "heavylane run -- pytest && heavylane run -- git push",
            "heavylane run -- git push && pytest",
        ] {
            let Decision::Deny(reason) = ask(command, &["Bash(git push *)"]) else { panic!("no niega {command}") };
            assert!(reason.contains("permission rules"), "{command}");
        }
        for command in ["HEAVYLANE_JOB_ID=1 pytest", "heavylane run -- pytest && HEAVYLANE_X=1 ls"] {
            let Decision::Deny(reason) = ask(command, &[]) else { panic!("no niega {command}") };
            assert!(reason.contains("HEAVYLANE_"), "{command}");
        }
    }

    #[test]
    fn unknown_follows_the_config() {
        let with = |hook_unknown| ask_with("echo 'sin cerrar", &Config { hook_unknown, ..Config::default() }, &[]);
        assert!(matches!(with(OnUnknown::Allow), Decision::Silent));
        assert!(matches!(with(OnUnknown::Ask), Decision::Ask(_)));
        assert!(matches!(with(OnUnknown::Deny), Decision::Deny(_)));
    }

    #[test]
    fn durations_are_short() {
        assert_eq!((duration(600.0), duration(90.0)), ("10m".to_owned(), "90s".to_owned()));
    }
}
