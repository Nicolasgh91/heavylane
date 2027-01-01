//! Los ejemplos de la documentación andan.

use heavylane::config;

/// Los bloques de un lenguaje en un archivo de Markdown.
fn blocks<'t>(text: &'t str, language: &str) -> Vec<&'t str> {
    let open = format!("```{language}\n");
    text.split(open.as_str()).skip(1).filter_map(|rest| rest.split("```").next()).collect()
}

#[test]
fn every_config_example_is_valid() {
    let sources = [
        include_str!("../README.md"),
        include_str!("../README.es.md"),
        include_str!("../docs/usage.md"),
        include_str!("../docs/usage.es.md"),
        include_str!("../docs/architecture.md"),
    ];
    for text in sources {
        let examples = blocks(text, "toml");
        assert!(!examples.is_empty());
        for example in examples {
            config::parse(example, false).unwrap_or_else(|error| panic!("{error}:\n{example}"));
        }
    }
}

#[test]
fn the_guide_shows_the_factory_values() {
    for text in [include_str!("../docs/usage.md"), include_str!("../docs/usage.es.md")] {
        let example = blocks(text, "toml")[0];
        assert_eq!(config::parse(example, false).expect("válido"), config::Config::default());
    }
}

#[test]
fn the_changelog_has_this_version() {
    let title = format!("\n## {}\n", env!("CARGO_PKG_VERSION"));
    assert!(include_str!("../CHANGELOG.md").contains(&title));
}

/// Un comando o una opción que está en una guía y no en la otra es un olvido.
#[test]
fn the_two_guides_say_the_same() {
    let code = |text: &str| blocks(text, "bash").iter().map(|block| block.lines().count()).collect::<Vec<_>>();
    let rows = |text: &str| text.lines().filter(|line| line.starts_with("| `--") || line.starts_with("| 1")).count();
    let (english, spanish) = (include_str!("../docs/usage.md"), include_str!("../docs/usage.es.md"));
    assert_eq!((code(english), rows(english)), (code(spanish), rows(spanish)));
}
