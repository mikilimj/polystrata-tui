# PolyStrata TUI

A terminal control panel and scriptable preset launcher for local [PolyStrata](https://github.com/simplexai-labs/PolyStrata) models.

The project is in design. The first release targets the PolyStrata AUR package on Linux and covers model import and downloads, preset editing, server controls, logs, and metrics.

The planned command `polystrata-tui run preset1` starts the model server in the background. Humans can use the control panel, and scripts or agents can launch a preset and use its PolyStrata inference endpoint with the TUI closed.

- [Project website](https://mikilimj.github.io/polystrata-tui/)
- [First-release scope](docs/scope.md)
- [Design decisions](docs/adr/)
- [Issue tracker](https://github.com/mikilimj/polystrata-tui/issues)
