//! Qué comandos son pesados. Lee el texto y nada más: no ejecuta nada.

pub mod classifier;
pub mod lexer;
pub mod rules;

/// El nombre de un programa, sin la carpeta.
#[must_use]
pub fn base_name(path: &str) -> &str {
    path.split('/').rfind(|part| !part.is_empty() && *part != ".").unwrap_or("")
}
