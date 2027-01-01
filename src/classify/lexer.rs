//! Parte una línea de comandos en segmentos (ADR 0006).
//!
//! Lo que no entiende con certeza es desconocido: nunca adivina.

/// Cuántos `(…)`, `$(…)` y `bash -c` se siguen, uno adentro de otro.
const MAX_DEPTH: usize = 4;
const SHELLS: [&str; 4] = ["bash", "sh", "zsh", "dash"];
/// Del más largo al más corto: el primero que coincide gana.
const OPERATORS: [&str; 10] = ["&&", "||", ";;", "|&", "|", "&", ";", "(", ")", "\n"];
/// Lo que queda en una palabra donde había una sustitución.
const SUBSTITUTION: &str = "$(…)";

/// Un comando simple, con las posiciones donde empieza y termina en el texto.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Segment {
    pub argv: Vec<String>,
    pub assignments: Vec<String>,
    /// Está, o tiene algo, adentro de otro comando.
    pub nested: bool,
    pub start: usize,
    pub end: usize,
    pub inner: Vec<Segment>,
}

/// Los segmentos de una línea, o `None` si no se entiende.
#[must_use]
pub fn parse(command: &str) -> Option<Vec<Segment>> {
    parse_at(command, 0)
}

fn parse_at(command: &str, depth: usize) -> Option<Vec<Segment>> {
    let mut lexer = Lexer { text: command, at: 0 };
    let segments = lexer.list(None, false, depth)?;
    (lexer.at == command.len()).then_some(segments)
}

struct Word {
    text: String,
    inner: Vec<Segment>,
    nested: bool,
}

struct Lexer<'a> {
    text: &'a str,
    at: usize,
}

impl<'a> Lexer<'a> {
    fn rest(&self) -> &'a str {
        &self.text[self.at..]
    }

    fn peek(&self) -> Option<char> {
        self.rest().chars().next()
    }

    fn take(&mut self) -> Option<char> {
        let char = self.peek()?;
        self.at += char.len_utf8();
        Some(char)
    }

    fn operator(&self) -> Option<&'static str> {
        OPERATORS.into_iter().find(|operator| self.rest().starts_with(operator))
    }

    /// Un operador que separa comandos, que es cualquiera menos los paréntesis.
    fn separator(&self) -> Option<&'static str> {
        self.operator().filter(|operator| !matches!(*operator, "(" | ")"))
    }

    fn space(&mut self) {
        while matches!(self.peek(), Some(' ' | '\t')) {
            self.at += 1;
        }
    }

    fn list(&mut self, stop: Option<&str>, nested: bool, depth: usize) -> Option<Vec<Segment>> {
        let mut found = Vec::new();
        loop {
            self.space();
            if self.rest().is_empty() {
                return stop.is_none().then_some(found);
            }
            if stop.is_some_and(|stop| self.rest().starts_with(stop)) {
                return Some(found);
            }
            if let Some(operator) = self.separator() {
                self.at += operator.len();
                continue;
            }
            found.push(self.segment(nested, depth)?);
            self.space();
            if self.separator().is_none() && self.operator() == Some(")") && stop != Some(")") {
                return None;
            }
        }
    }

    fn segment(&mut self, nested: bool, depth: usize) -> Option<Segment> {
        let start = self.at;
        if self.rest().starts_with('(') {
            self.at += 1;
            let inner = self.group(depth)?;
            return Some(Segment { nested: true, start, end: self.at, inner, ..Segment::default() });
        }
        let mut segment = Segment { nested, start, ..Segment::default() };
        loop {
            self.space();
            if self.rest().is_empty() || self.operator().is_some() {
                break;
            }
            if self.at_redirection() {
                self.redirection(depth)?;
                continue;
            }
            let word = self.word(depth)?;
            segment.inner.extend(word.inner);
            segment.nested |= word.nested;
            match assignment(&word.text) {
                Some(name) if segment.argv.is_empty() => segment.assignments.push(name.to_owned()),
                _ => segment.argv.push(word.text),
            }
        }
        if segment.argv.is_empty() && segment.assignments.is_empty() && segment.inner.is_empty() {
            return None;
        }
        if let Some(script) = shell_script(&segment.argv)? {
            segment.inner.extend(nested_script(script, depth)?);
            segment.nested = true;
        }
        segment.end = self.at;
        Some(segment)
    }

    /// Lo que va hasta el paréntesis que cierra. El que abre ya pasó.
    fn group(&mut self, depth: usize) -> Option<Vec<Segment>> {
        if depth >= MAX_DEPTH {
            return None;
        }
        let inner = self.list(Some(")"), true, depth + 1)?;
        self.at += 1;
        Some(inner)
    }

    /// `>`, `2>`, `<`…
    fn at_redirection(&self) -> bool {
        self.rest().trim_start_matches(|char: char| char.is_ascii_digit()).starts_with(['<', '>'])
    }

    fn redirection(&mut self, depth: usize) -> Option<()> {
        while self.peek().is_some_and(|char| char.is_ascii_digit()) {
            self.at += 1;
        }
        // Un heredoc o un `<(…)` no se siguen.
        if self.rest().starts_with("<<") || self.rest().starts_with("<(") {
            return None;
        }
        let token =
            [">>", ">&", "<&", "<>", ">|", ">", "<"].into_iter().find(|token| self.rest().starts_with(token))?;
        self.at += token.len();
        self.space();
        if self.rest().is_empty() || self.operator().is_some() || self.at_redirection() {
            return None;
        }
        self.word(depth).map(drop)
    }

    fn word(&mut self, depth: usize) -> Option<Word> {
        let mut word = Word { text: String::new(), inner: Vec::new(), nested: false };
        let start = self.at;
        while let Some(char) = self.peek() {
            if matches!(char, ' ' | '\t' | '<' | '>') || self.operator().is_some() {
                break;
            }
            match char {
                '\'' => {
                    self.at += 1;
                    let end = self.rest().find('\'')?;
                    word.text.push_str(&self.rest()[..end]);
                    self.at += end + 1;
                }
                '"' => self.double_quoted(&mut word, depth)?,
                '`' => return None,
                '$' if self.rest().starts_with("$(") => self.substitution(&mut word, depth)?,
                '\\' => self.escape(&mut word),
                _ => word.text.extend(self.take()),
            }
        }
        (self.at > start).then_some(word)
    }

    fn double_quoted(&mut self, word: &mut Word, depth: usize) -> Option<()> {
        self.at += 1;
        loop {
            match self.peek()? {
                '"' => {
                    self.at += 1;
                    return Some(());
                }
                '`' => return None,
                '$' if self.rest().starts_with("$(") => self.substitution(word, depth)?,
                '\\' => self.escape(word),
                _ => word.text.extend(self.take()),
            }
        }
    }

    /// Una barra al final del texto queda como está.
    fn escape(&mut self, word: &mut Word) {
        self.at += 1;
        word.text.push(self.take().unwrap_or('\\'));
    }

    fn substitution(&mut self, word: &mut Word, depth: usize) -> Option<()> {
        self.at += 2;
        word.inner.extend(self.group(depth)?);
        word.nested = true;
        word.text.push_str(SUBSTITUTION);
        Some(())
    }
}

/// El programa de `bash -c programa`. `None` si falta; `Some(None)` si no hay.
#[allow(clippy::option_option)]
fn shell_script(argv: &[String]) -> Option<Option<&str>> {
    let is_shell = argv.first().is_some_and(|name| SHELLS.contains(&name.rsplit('/').next().unwrap_or("")));
    match argv.iter().position(|word| word == "-c") {
        Some(flag) if is_shell => Some(Some(argv.get(flag + 1)?)),
        _ => Some(None),
    }
}

/// Los segmentos de un programa escrito adentro de otro comando.
#[must_use]
pub fn nested_script(script: &str, depth: usize) -> Option<Vec<Segment>> {
    if depth >= MAX_DEPTH {
        return None;
    }
    let mut segments = parse_at(script, depth + 1)?;
    for segment in &mut segments {
        segment.nested = true;
    }
    Some(segments)
}

/// Si `name` es un shell que puede recibir un programa con `-c`.
#[must_use]
pub fn is_shell(name: &str) -> bool {
    SHELLS.contains(&name)
}

/// El nombre de `NOMBRE=valor`, si la palabra es eso.
#[must_use]
pub fn assignment(word: &str) -> Option<&str> {
    let (name, _) = word.split_once('=')?;
    let first = name.chars().next()?;
    let valid =
        (first.is_alphabetic() || first == '_') && name.chars().all(|char| char.is_alphanumeric() || char == '_');
    valid.then_some(name)
}

#[cfg(test)]
mod tests {
    use super::parse;

    #[test]
    fn quotes_keep_operators_inside_the_word() {
        let segments = parse("echo 'a && b' \"c | d\" e\\;f").expect("se entiende");
        assert_eq!(segments.len(), 1);
        assert_eq!(segments[0].argv, ["echo", "a && b", "c | d", "e;f"]);
    }

    #[test]
    fn an_assignment_is_not_the_command() {
        let segments = parse("FOO=1 pytest BAR=2").expect("se entiende");
        assert_eq!(segments[0].assignments, ["FOO"]);
        assert_eq!(segments[0].argv, ["pytest", "BAR=2"]);
    }

    #[test]
    fn what_it_does_not_follow_is_unknown() {
        for command in [
            "echo `pytest`",
            "cat <<EOF",
            "diff <(a) b",
            "(ls",
            "ls)",
            "echo $(pytest",
            "bash -c",
            "echo >",
            "echo > ;",
            "echo 'a",
            "echo \"a",
            "echo $(echo $(echo $(echo $(echo $(pytest)))))",
        ] {
            assert_eq!(parse(command), None, "{command:?}");
        }
        for command in ["", "echo hi > out", "(pytest)", "a; b\nc & d |& e", "echo 2>&1 x", "echo a\\"] {
            assert!(parse(command).is_some(), "{command:?}");
        }
    }

    #[test]
    fn depth_is_bounded_on_every_path() {
        for piece in ["(", "$(", "> $(", "\"$(", "a $(b > $("] {
            assert_eq!(parse(&piece.repeat(200_000)), None, "{piece:?}");
        }
    }
}
