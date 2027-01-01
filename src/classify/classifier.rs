//! El veredicto sobre una línea de comandos.

use crate::classify::base_name;
use crate::classify::lexer::{Segment, parse};
use crate::classify::rules::{Matcher, Rules};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Verdict {
    Safe,
    Heavy,
    Unknown,
    /// Ya va por `heavylane`.
    Silent,
    /// Asigna una variable `HEAVYLANE_*`.
    DenyEnv,
}

impl Verdict {
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Safe => "safe",
            Self::Heavy => "heavy",
            Self::Unknown => "unknown",
            Self::Silent => "silent",
            Self::DenyEnv => "deny_env",
        }
    }
}

/// Un comando pesado y el segmento de la línea donde está.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Heavy {
    pub rule: String,
    /// Está adentro de otro: no alcanza con un prefijo.
    pub nested: bool,
    pub start: usize,
    pub end: usize,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Classification {
    pub verdict: Verdict,
    /// La regla que coincidió. Si son varias, la última.
    pub rule: String,
    /// Todos los comandos pesados que no van por `heavylane`, en orden.
    pub heavy: Vec<Heavy>,
    /// Cada comando que corre adentro de un `heavylane run`, esté donde esté.
    pub wrapped: Vec<Segment>,
}

impl Classification {
    fn new(verdict: Verdict) -> Self {
        Self { verdict, rule: String::new(), heavy: Vec::new(), wrapped: Vec::new() }
    }

    /// Si algún comando pesado está adentro de otro.
    #[must_use]
    pub fn is_nested(&self) -> bool {
        self.heavy.iter().any(|heavy| heavy.nested)
    }
}

enum Found {
    Plain,
    Unknown,
    DenyEnv,
    Heavy(String),
    /// Lo que corre adentro, si es un `run`.
    Heavylane(Option<Segment>),
}

/// Lo que se junta al recorrer todos los segmentos.
#[derive(Default)]
struct Summary {
    heavy: Vec<Heavy>,
    unknown: bool,
    heavylane: bool,
    wrapped: Vec<Segment>,
}

#[must_use]
pub fn classify(command: &str, rules: &Rules) -> Classification {
    let Some(segments) = parse(command) else {
        return Classification::new(Verdict::Unknown);
    };
    let mut summary = Summary::default();
    for segment in &segments {
        if !visit(segment, segment, true, rules, &mut summary) {
            return Classification::new(Verdict::DenyEnv);
        }
    }
    let mut result = Classification::new(Verdict::Safe);
    if let Some(last) = summary.heavy.last() {
        result = Classification { rule: last.rule.clone(), ..Classification::new(Verdict::Heavy) };
    } else if summary.unknown {
        result.verdict = Verdict::Unknown;
    } else if summary.heavylane {
        result.verdict = Verdict::Silent;
        for inner in &summary.wrapped {
            if let Found::Heavy(rule) = look(inner, rules) {
                result.rule = rule;
            }
        }
    }
    result.heavy = summary.heavy;
    result.wrapped = summary.wrapped;
    result
}

/// Mira un segmento y todo lo que tiene adentro. Devuelve `false` si hay que negar.
///
/// `top` es el segmento de la línea donde está: el único que tiene una posición
/// útil en el texto.
fn visit(segment: &Segment, top: &Segment, is_top: bool, rules: &Rules, summary: &mut Summary) -> bool {
    match look(segment, rules) {
        Found::Plain => {}
        Found::Unknown => summary.unknown = true,
        Found::DenyEnv => return false,
        Found::Heavy(rule) => {
            let nested = !is_top || segment.nested;
            summary.heavy.push(Heavy { rule, nested, start: top.start, end: top.end });
        }
        Found::Heavylane(inner) => {
            summary.heavylane = true;
            summary.wrapped.extend(inner);
        }
    }
    segment.inner.iter().all(|child| visit(child, top, false, rules, summary))
}

fn look(segment: &Segment, rules: &Rules) -> Found {
    if segment.assignments.iter().any(|name| name.starts_with("HEAVYLANE_")) {
        return Found::DenyEnv;
    }
    let argv = unwrap(&segment.argv, &rules.wrappers);
    let Some(name) = argv.first().map(|name| base_name(name)) else {
        return if segment.inner.is_empty() { Found::Unknown } else { Found::Plain };
    };
    if name == "heavylane" {
        return Found::Heavylane(wrapped_command(segment, argv));
    }
    let matches = |matcher: &Matcher| match matcher {
        Matcher::Prefix(prefix) => {
            argv.len() >= prefix.len() && name == prefix[0] && argv[1..prefix.len()] == prefix[1..]
        }
        Matcher::Argument { command, argument } => name == command && argv[1..].contains(argument),
    };
    match rules.items.iter().find(|rule| matches(&rule.matcher)) {
        Some(rule) => Found::Heavy(rule.id.clone()),
        None => Found::Plain,
    }
}

/// El comando de `heavylane run … -- comando`.
#[must_use]
pub fn wrapped_command(segment: &Segment, argv: &[String]) -> Option<Segment> {
    let split = argv.iter().position(|word| word == "--")?;
    (argv.get(1)? == "run" && split + 1 < argv.len())
        .then(|| Segment { argv: argv[split + 1..].to_vec(), ..segment.clone() })
}

/// Saca los programas que solo corren a otro: `timeout 300 uv run pytest` es `pytest`.
fn unwrap<'a>(argv: &'a [String], wrappers: &[String]) -> &'a [String] {
    let mut argv = argv;
    while let [name, rest @ ..] = argv {
        let name = base_name(name);
        let first = rest.first().map(String::as_str);
        argv = if wrappers.iter().any(|wrapper| wrapper == name) {
            strip_wrapper(name, rest)
        } else if matches!(name, "uv" | "poetry") && first == Some("run") {
            &rest[1..]
        } else if name == "npx" {
            skip_flags(rest, &[])
        } else if matches!(name, "python" | "python3") && first == Some("-m") && rest.len() >= 2 {
            &rest[1..]
        } else {
            return argv;
        };
    }
    argv
}

fn strip_wrapper<'a>(name: &str, rest: &'a [String]) -> &'a [String] {
    match name {
        "env" => {
            let mut rest = rest;
            while let [word, tail @ ..] = rest {
                let is_assignment = word.find('=').is_some_and(|at| at > 0);
                if matches!(word.as_str(), "-u" | "--unset") && !tail.is_empty() {
                    rest = &tail[1..];
                } else if word.starts_with('-') || is_assignment {
                    rest = tail;
                } else {
                    break;
                }
            }
            rest
        }
        "nice" => strip_nice(rest),
        "timeout" => strip_timeout(rest),
        _ => skip_flags(rest, &[]),
    }
}

/// Saltea las opciones. Las de `with_value` se llevan también la palabra que sigue.
#[must_use]
pub fn skip_flags<'a>(argv: &'a [String], with_value: &[&str]) -> &'a [String] {
    let mut argv = argv;
    while let [flag, rest @ ..] = argv {
        if !flag.starts_with('-') {
            break;
        }
        argv = if with_value.contains(&flag.as_str()) && !rest.is_empty() { &rest[1..] } else { rest };
    }
    argv
}

#[must_use]
pub fn strip_nice(argv: &[String]) -> &[String] {
    match argv {
        [flag, _, rest @ ..] if flag == "-n" => rest,
        [flag, rest @ ..] if flag.starts_with('-') => rest,
        _ => argv,
    }
}

/// Las opciones de `timeout` y el tiempo.
#[must_use]
pub fn strip_timeout(argv: &[String]) -> &[String] {
    skip_flags(argv, &["-k", "--kill-after", "-s", "--signal"]).get(1..).unwrap_or(&[])
}

/// El comando con el prefijo puesto delante de cada segmento pesado, y de nada más.
#[must_use]
pub fn suggest(command: &str, heavy: &[Heavy], max_wait: &str) -> String {
    let mut out = String::new();
    let mut from = 0;
    for start in heavy.iter().map(|heavy| heavy.start) {
        // Dos comandos pesados en el mismo segmento llevan un solo prefijo.
        if start >= from && (start > from || out.is_empty()) {
            out.push_str(&command[from..start]);
            out.push_str("heavylane run --max-wait ");
            out.push_str(max_wait);
            out.push_str(" -- ");
            from = start;
        }
    }
    out.push_str(&command[from..]);
    out
}

#[cfg(test)]
mod tests {
    use super::{Verdict, classify, suggest};
    use crate::classify::rules::Rules;
    use crate::config::HeavyRule;
    use crate::encoding::json::{self, Value};

    fn rules() -> Rules {
        Rules::load(&[]).expect("las de fábrica")
    }

    #[test]
    fn every_case_of_the_table() {
        let text = include_bytes!("../../tests/classifier/cases.json");
        let Some(Value::Array(rows)) = json::parse(text) else { panic!("no es una lista") };
        assert!(rows.len() > 30);
        for row in &rows {
            let row = row.as_object().expect("objeto");
            let command = row["command"].as_str().expect("comando");
            let found = classify(command, &rules());
            assert_eq!(Some(found.verdict.name()), row["verdict"].as_str(), "{command}");
            if let Some(Value::Bool(nested)) = row.get("nested") {
                assert_eq!(found.is_nested(), *nested, "{command}");
            }
        }
    }

    #[test]
    fn wrappers_with_flags() {
        for command in [
            "npx --yes jest",
            "env -u FOO pytest",
            "nice -n 10 pytest",
            "nice -5 pytest",
            "timeout -k 1 5 pytest",
            "command -- pytest",
            "(pytest)",
            "nohup env A=1 timeout 5 uv run python3 -m pytest -q",
        ] {
            assert_eq!(classify(command, &rules()).verdict, Verdict::Heavy, "{command}");
        }
        for (command, verdict) in [
            ("(ls)", Verdict::Safe),
            ("FOO=1", Verdict::Unknown),
            ("", Verdict::Safe),
            ("heavylane", Verdict::Silent),
            ("heavylane status", Verdict::Silent),
            ("echo $(HEAVYLANE_X=1 ls)", Verdict::DenyEnv),
        ] {
            assert_eq!(classify(command, &rules()).verdict, verdict, "{command}");
        }
    }

    #[test]
    fn heavy_is_seen_at_every_level() {
        for command in ["echo $(echo $(pytest))", "bash -c 'echo \"$(pytest)\"'", "((pytest))"] {
            let found = classify(command, &rules());
            assert_eq!((found.verdict, found.is_nested()), (Verdict::Heavy, true), "{command}");
        }
    }

    #[test]
    fn a_wrapped_segment_does_not_hide_the_others() {
        let found = classify("heavylane run -- pytest && pytest", &rules());
        assert_eq!((found.verdict, found.wrapped.len()), (Verdict::Heavy, 1));
        let found = classify("heavylane run -- pytest && HEAVYLANE_JOB_ID=1 pytest", &rules());
        assert_eq!(found.verdict, Verdict::DenyEnv);
        let found = classify("echo $(heavylane run -- a) && bash -c 'heavylane run -- b'", &rules());
        assert_eq!(found.wrapped.len(), 2);
    }

    #[test]
    fn user_rules() {
        let prefix = HeavyRule { argv: vec!["terraform".into(), "apply".into()], ..HeavyRule::default() };
        let argument =
            HeavyRule { command: Some("tool".into()), any_arg: Some("--heavy".into()), ..HeavyRule::default() };
        let rules = Rules::load(&[prefix, argument]).expect("válidas");
        for (command, rule) in [("/bin/terraform apply -x", "config-0"), ("tool a --heavy", "config-1")] {
            let found = classify(command, &rules);
            assert_eq!((found.verdict, found.rule.as_str()), (Verdict::Heavy, rule), "{command}");
        }
        for command in ["terraform plan", "tool --light"] {
            assert_eq!(classify(command, &rules).verdict, Verdict::Safe, "{command}");
        }
    }

    #[test]
    fn the_prefix_covers_every_heavy_segment_and_nothing_else() {
        for (command, expected) in [
            ("timeout 300 pytest", "heavylane run --max-wait 10m -- timeout 300 pytest"),
            ("pytest && git push", "heavylane run --max-wait 10m -- pytest && git push"),
            ("echo ñandú; pytest", "echo ñandú; heavylane run --max-wait 10m -- pytest"),
            (
                "pytest && ls && make test",
                "heavylane run --max-wait 10m -- pytest && ls && heavylane run --max-wait 10m -- make test",
            ),
            ("heavylane run -- pytest; jest", "heavylane run -- pytest; heavylane run --max-wait 10m -- jest"),
            ("  pytest;pytest", "  heavylane run --max-wait 10m -- pytest;heavylane run --max-wait 10m -- pytest"),
        ] {
            let suggested = suggest(command, &classify(command, &rules()).heavy, "10m");
            assert_eq!(suggested, expected);
            // Lo que se pide tiene que pasar a la primera.
            assert_eq!(classify(&suggested, &rules()).verdict, Verdict::Silent, "{suggested}");
        }
    }
}
