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
        include_str!("../README.en.md"),
        include_str!("../docs/usage.md"),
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
    let example = blocks(include_str!("../docs/usage.md"), "toml")[0];
    assert_eq!(config::parse(example, false).expect("válido"), config::Config::default());
}

#[test]
fn the_changelog_has_this_version() {
    let title = format!("\n## {}\n", env!("CARGO_PKG_VERSION"));
    assert!(include_str!("../CHANGELOG.md").contains(&title));
}
