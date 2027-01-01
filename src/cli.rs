//! Interfaz de línea de comandos. Es la única que junta la cola, el supervisor y
//! el historial.

use std::ffi::{OsStr, OsString};
use std::io::Write;
use std::path::Path;

use crate::classify::classifier;
use crate::classify::rules::Rules;
use crate::config::{self, Config, parse_duration, parse_size};
use crate::core::model::{Event, JobView, Outcome};
use crate::core::scheduler::{Handle, Request, Scheduler, Sleeper};
use crate::encoding::json::{self, Object, Value};
use crate::error::{Error, Result};
use crate::execution::signals::Signals;
use crate::execution::{bootstrap, supervisor};
use crate::help;
use crate::integrations::claude_code::adapter;
use crate::storage::history;
use crate::storage::securefs::StateDir;
use crate::storage::tickets::TicketStore;
use crate::system::process::TOKEN_VARIABLE;

/// Error de Heavylane, de uso o de configuración.
const INTERNAL_ERROR: u8 = 125;

/// Todo mensaje propio va a stderr: stdout es del comando.
fn say(message: &str) {
    // Si stderr está cerrado no hay a quién avisarle.
    let _ = writeln!(std::io::stderr(), "heavylane: {message}");
}

fn print(text: &str) -> Result<()> {
    Ok(std::io::stdout().write_all(text.as_bytes())?)
}

/// Corre el comando pedido y devuelve el código de salida.
#[must_use]
pub fn main(args: &[OsString]) -> u8 {
    let (name, rest) = match args.split_first() {
        Some((name, rest)) => (name.to_str().unwrap_or(""), rest),
        None => ("", args),
    };
    if name == bootstrap::COMMAND {
        return bootstrap::main(rest);
    }
    if let Some(text) = help_for(name, rest) {
        return print(text).map_or(INTERNAL_ERROR, |()| 0);
    }
    let result = match name {
        "run" => return run(rest),
        "status" => status(rest),
        "cancel" => cancel(rest),
        "inside" => inside(rest),
        "classify" => classify(rest),
        "hook" => hook(rest),
        "--version" if rest.is_empty() => print(concat!("heavylane ", env!("CARGO_PKG_VERSION"), "\n")).map(|()| 0),
        _ => Err(Error::new("usage: heavylane run|status|cancel|inside|classify|hook (see heavylane --help)")),
    };
    result.unwrap_or_else(|error| {
        say(&error.to_string());
        INTERNAL_ERROR
    })
}

/// El texto de ayuda, si lo pidieron. Lo que va después de `--` es del comando.
fn help_for(name: &str, rest: &[OsString]) -> Option<&'static str> {
    let is_flag = |arg: &OsString| arg == "-h" || arg == "--help";
    match name {
        "-h" | "--help" | "help" => Some(help::of(rest.first().and_then(|arg| arg.to_str()).unwrap_or(""))),
        _ => rest.iter().take_while(|arg| *arg != "--").any(is_flag).then(|| help::of(name)),
    }
}

/// Guarda los eventos. Que falle el historial no cambia cómo termina un trabajo.
fn recorder(state: &StateDir) -> impl Fn(Event) + '_ {
    |event| {
        if let Err(error) = history::append(state, &event) {
            say(&format!("history: {error}"));
        }
    }
}

#[derive(Default)]
struct RunOptions {
    label: String,
    reserve: Option<i64>,
    max_wait: Option<f64>,
    timeout: Option<f64>,
    explain: bool,
}

fn parse_run(args: &[OsString]) -> Result<(RunOptions, &[OsString])> {
    let split =
        args.iter().position(|arg| arg == "--").ok_or_else(|| Error::new("run requires -- before the command"))?;
    let (flags, command) = (&args[..split], &args[split + 1..]);
    if command.is_empty() {
        return Err(Error::new("run requires a command after --"));
    }
    let mut options = RunOptions::default();
    let mut flags = flags.iter();
    while let Some(flag) = flags.next() {
        let name = flag.to_string_lossy();
        if name == "--explain" {
            options.explain = true;
            continue;
        }
        if !["--label", "--reserve", "--max-wait", "--timeout"].contains(&name.as_ref()) {
            return Err(Error::new(format!("unknown option: {name}")));
        }
        let value = flags.next().ok_or_else(|| Error::new(format!("{name} requires a value")))?.to_string_lossy();
        match name.as_ref() {
            "--label" => options.label = value.into_owned(),
            "--reserve" => options.reserve = Some(parse_size(&value)?),
            "--max-wait" => options.max_wait = Some(parse_duration(&value)?),
            _ => options.timeout = Some(parse_duration(&value)?),
        }
    }
    Ok((options, command))
}

fn run(args: &[OsString]) -> u8 {
    let mut seq = 0;
    match try_run(args, &mut seq) {
        Ok(None) => 0,
        Ok(Some(outcome)) => {
            say(&format!("outcome={} seq={seq}", outcome.name()));
            outcome.exit_code()
        }
        Err(error) => {
            say(&error.to_string());
            say(&format!("outcome=internal_error seq={seq}"));
            INTERNAL_ERROR
        }
    }
}

fn try_run(args: &[OsString], seq: &mut u64) -> Result<Option<Outcome>> {
    let (options, command) = parse_run(args)?;
    let mut config = config::load()?;
    if let Some(timeout) = options.timeout {
        config.limits.timeout = timeout;
    }
    if options.explain {
        let limits = &config.limits;
        say(&format!(
            "explain slots={} timeout={:?} grace={:?} poll_interval={:?}",
            limits.slots, limits.timeout, limits.grace, limits.poll_interval
        ));
        return Ok(None);
    }
    warn_about_memory(&config);
    let state = StateDir::open(&config::state_dir()?)?;
    let emit = recorder(&state);
    let scheduler = Scheduler::new(TicketStore::new(&state), config.limits.clone(), &emit);
    if inside_a_job(&scheduler)? {
        return Ok(Some(supervisor::replace_self(command)));
    }

    // Desde acá un corte se anota y se atiende: no deja el ticket tirado.
    let mut signals = Signals::watch()?;
    let exe = Path::new(&command[0]).file_name().unwrap_or(OsStr::new("")).to_string_lossy();
    let mut handle = scheduler.submit(&Request {
        exe: &exe,
        argc: command.len(),
        label: &options.label,
        reservation: options.reserve.unwrap_or(0),
    })?;
    *seq = handle.seq;
    say(&format!("seq={seq}"));
    let outcome = match scheduler.wait(&mut handle, options.max_wait, &mut signals)? {
        Some(ended) => ended,
        None => launch(&scheduler, &mut handle, command, &mut signals, &config)?,
    };
    scheduler.release(handle)?;
    emit(Event::new(outcome.event(), *seq).with("outcome", outcome.name()));
    Ok(Some(outcome))
}

fn launch(
    scheduler: &Scheduler<'_>,
    handle: &mut Handle,
    command: &[OsString],
    signals: &mut Signals,
    config: &Config,
) -> Result<Outcome> {
    let mut job = supervisor::spawn(command, &handle.token)?;
    if scheduler.attach(handle, &job.identity)? {
        job.abort()?;
        return Ok(Outcome::Cancelled);
    }
    // Un corte que llegó entre la admisión y este punto: no corre nada.
    if let Some(signum) = signals.sleep(std::time::Duration::ZERO)? {
        job.abort()?;
        return Ok(Outcome::Signaled(signum));
    }
    if let Some(failed) = job.release()? {
        return Ok(failed);
    }
    job.wait(signals, config.limits.timeout, config.limits.grace, || scheduler.is_cancelled(handle).unwrap_or(false))
}

fn warn_about_memory(config: &Config) {
    for (name, present) in [
        ("min_available", config.limits.min_available.is_some()),
        ("default_reservation", config.default_reservation.is_some()),
    ] {
        if present {
            say(&format!("warning: memory.{name} has no effect yet"));
        }
    }
}

fn inside_a_job(scheduler: &Scheduler<'_>) -> Result<bool> {
    match std::env::var(TOKEN_VARIABLE) {
        Ok(token) if !token.is_empty() => scheduler.token_is_live(&token),
        _ => Ok(false),
    }
}

/// 0 si este proceso corre adentro de un trabajo con su lugar; 1 si no.
fn inside(args: &[OsString]) -> Result<u8> {
    if !args.is_empty() {
        return Err(Error::new("usage: heavylane inside"));
    }
    with_queue(|scheduler| Ok(u8::from(!inside_a_job(scheduler)?)))
}

fn classify(args: &[OsString]) -> Result<u8> {
    let (as_json, command) = match args {
        [flag, split, command @ ..] if flag == "--json" && split == "--" => (true, command),
        [split, command @ ..] if split == "--" => (false, command),
        _ => (false, &[][..]),
    };
    if command.is_empty() {
        return Err(Error::new("usage: heavylane classify [--json] -- cmd"));
    }
    let command: Vec<_> = command.iter().map(|word| word.to_string_lossy()).collect();
    let found = classifier::classify(&command.join(" "), &Rules::load(&config::load()?.hook_heavy)?);
    if as_json {
        let object = Object::from([
            ("verdict".to_owned(), found.verdict.name().into()),
            ("nested".to_owned(), Value::Bool(found.is_nested())),
            ("rule".to_owned(), Value::Str(found.rule)),
        ]);
        print(&(json::write(&Value::Object(object)) + "\n"))?;
    } else {
        print(&format!("{}\n", found.verdict.name()))?;
    }
    Ok(0)
}

fn hook(args: &[OsString]) -> Result<u8> {
    match args {
        [agent, rest @ ..] if agent == "claude-code" => {
            adapter::main(&rest.iter().map(|arg| arg.to_string_lossy().into_owned()).collect::<Vec<_>>())
        }
        _ => Err(Error::new("usage: heavylane hook claude-code [--print-config]")),
    }
}

fn with_queue<T>(action: impl FnOnce(&Scheduler<'_>) -> Result<T>) -> Result<T> {
    let config = config::load()?;
    let state = StateDir::open(&config::state_dir()?)?;
    let emit = recorder(&state);
    action(&Scheduler::new(TicketStore::new(&state), config.limits, &emit))
}

fn cancel(args: &[OsString]) -> Result<u8> {
    let seq = match args {
        [seq] => seq
            .to_str()
            .filter(|text| text.bytes().all(|byte| byte.is_ascii_digit()))
            .and_then(|text| text.parse().ok()),
        _ => None,
    };
    let seq: u64 = seq.ok_or_else(|| Error::new("usage: heavylane cancel <seq>"))?;
    if !with_queue(|scheduler| scheduler.cancel(seq))? {
        return Err(Error::new(format!("no live job seq={seq}")));
    }
    say(&format!("cancel seq={seq}"));
    Ok(0)
}

fn status(args: &[OsString]) -> Result<u8> {
    let as_json = match args {
        [] => false,
        [flag] if flag == "--json" => true,
        _ => return Err(Error::new("usage: heavylane status [--json]")),
    };
    let jobs = with_queue(|scheduler| scheduler.snapshot())?;
    if as_json {
        let rows: Vec<_> = jobs.iter().map(json_row).collect();
        print(&format!("{{\"jobs\":[{}]}}\n", rows.join(",")))?;
    } else if jobs.is_empty() {
        print("heavylane: idle\n")?;
    } else {
        print(&jobs.iter().map(text_row).collect::<String>())?;
    }
    Ok(0)
}

/// Lo confirmado sale del candado; lo observado, de mirar los procesos.
fn facts(job: &JobView) -> [&'static str; 3] {
    [
        job.state.map_or("unreadable", |state| state.name()),
        if job.lock_held { "held" } else { "free" },
        if job.orphan { "orphaned" } else { "none" },
    ]
}

fn json_row(job: &JobView) -> String {
    let [state, confirmed, observed] = facts(job);
    let state = if job.state.is_some() { Value::from(state) } else { Value::Null };
    let fields = [
        ("seq", Value::Int(job.seq.cast_signed())),
        ("state", state),
        ("confirmed", confirmed.into()),
        ("observed", observed.into()),
        ("label", job.label.as_str().into()),
        ("exe", job.exe.as_str().into()),
        ("argc", Value::Int(job.argc)),
    ];
    let fields: Vec<_> = fields.iter().map(|(key, value)| format!("\"{key}\":{}", json::write(value))).collect();
    format!("{{{}}}", fields.join(","))
}

fn text_row(job: &JobView) -> String {
    let [state, confirmed, observed] = facts(job);
    // Una etiqueta con saltos de línea no puede inventar otra fila.
    let clean = |text: &str| text.replace(|char: char| char.is_control(), " ");
    format!(
        "seq={} state={state} confirmed={confirmed} observed={observed} label={} exe={} argc={}\n",
        job.seq,
        clean(&job.label),
        clean(&job.exe),
        job.argc
    )
}
