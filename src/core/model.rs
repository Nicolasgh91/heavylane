//! Tipos de la cola. Sin I/O.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum State {
    Waiting,
    Admitted,
    Running,
}

impl State {
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Waiting => "waiting",
            Self::Admitted => "admitted",
            Self::Running => "running",
        }
    }

    #[must_use]
    pub fn parse(name: &str) -> Option<Self> {
        [Self::Waiting, Self::Admitted, Self::Running].into_iter().find(|state| state.name() == name)
    }
}

/// Un proceso, sin confundirlo con otro que reutilice su número.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Identity {
    pub pid: i32,
    pub start_time: String,
    pub boot_id: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Limits {
    pub slots: usize,
    pub poll_interval: f64,
    pub budget: Option<i64>,
    pub min_available: Option<i64>,
    pub timeout: f64,
    pub grace: f64,
}

/// Un trabajo tal como se lo ve desde afuera.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct JobView {
    pub seq: u64,
    /// `None` si el ticket no se puede leer.
    pub state: Option<State>,
    pub lock_held: bool,
    pub reservation: i64,
    pub orphan: bool,
    pub label: String,
    pub exe: String,
    pub argc: i64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Decision {
    Admit,
    Wait(&'static str),
}

/// Cómo terminó un trabajo.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Completed,
    Failed(u8),
    Abandoned,
    Timeout,
    LaunchError { missing: bool },
    Cancelled,
    Signaled(i32),
}

impl Outcome {
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Completed => "completed",
            Self::Failed(_) => "failed",
            Self::Abandoned => "abandoned",
            Self::Timeout => "timeout",
            Self::LaunchError { .. } => "launch_error",
            Self::Cancelled => "cancelled",
            Self::Signaled(_) => "signaled",
        }
    }

    #[must_use]
    pub fn event(self) -> &'static str {
        match self {
            Self::Completed => "job_completed",
            Self::Failed(_) => "job_failed",
            Self::Abandoned => "job_abandoned",
            Self::Timeout => "job_timeout",
            Self::LaunchError { .. } => "job_launch_error",
            Self::Cancelled => "job_cancelled",
            Self::Signaled(_) => "job_signaled",
        }
    }

    #[must_use]
    pub fn exit_code(self) -> u8 {
        match self {
            Self::Completed => 0,
            Self::Failed(code) => code,
            Self::Abandoned => 75,
            Self::Timeout => 124,
            Self::LaunchError { missing: false } => 126,
            Self::LaunchError { missing: true } => 127,
            Self::Cancelled => 143,
            Self::Signaled(signum) => u8::try_from(128 + signum).unwrap_or(255),
        }
    }
}

/// Algo que pasó. Quien mira la cola lo avisa; otro decide si lo guarda.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Event {
    pub name: &'static str,
    pub seq: Option<u64>,
    pub details: Vec<(&'static str, String)>,
}

impl Event {
    #[must_use]
    pub fn new(name: &'static str, seq: u64) -> Self {
        Self { seq: Some(seq), ..Self::named(name) }
    }

    /// Uno que no es de ningún trabajo.
    #[must_use]
    pub fn named(name: &'static str) -> Self {
        Self { name, seq: None, details: Vec::new() }
    }

    #[must_use]
    pub fn with(mut self, key: &'static str, value: impl Into<String>) -> Self {
        self.details.push((key, value.into()));
        self
    }
}
