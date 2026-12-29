# Project guidance

PolyStrata TUI is a Linux terminal control panel and scriptable launcher for
PolyStrata. Use [GLOSSARY.md](GLOSSARY.md) for project terminology.

## Product decisions

- For first-release behavior and automation requirements, read
  [docs/scope.md](docs/scope.md). It describes the target, including work that
  may not be implemented yet.
- For server lifecycle, read
  [the runtime decision](docs/adr/0001-use-polystratas-runtime.md).
- For preset storage and launch resolution, read
  [the settings inheritance decision](docs/adr/0002-inherit-installed-model-settings.md).

Keep the noninteractive CLI usable with the TUI closed. Model setup must not
implicitly start a server; lifecycle actions should be explicit. Preserve JSON
output and failure exit codes for automation.

## Development

The Python package and CLI entry point are defined in `pyproject.toml`. Run
`python -m unittest discover -s tests` for the test suite. Tests use temporary
directories and fake native executables; extend those patterns when testing
PolyStrata interactions so tests do not alter a real installation.

Make changes on a task branch. Push or open a pull request only when requested;
leave merging into `main` to the user.
