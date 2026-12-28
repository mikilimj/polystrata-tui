# PolyStrata TUI

A terminal control panel and scriptable launcher for local [PolyStrata](https://github.com/simplexai-labs/PolyStrata) models on Linux.

## Install and open

Install the PolyStrata AUR package and make sure its `strata` command is available. You also need Python 3.10 or newer. From this checkout, install the launcher in an isolated environment with pipx.

```sh
pipx install .
polystrata-tui
```

Alternatively, run it directly from the checkout with `python -m polystrata_tui`. In the examples below, replace `polystrata-tui` with that command when running from the checkout.

The TUI opens with no arguments. It guides you through model setup and offers preset and server controls, logs, and metrics. Installing or importing a model does not start a server. Launch one explicitly when you are ready.

## Models and presets

Use the TUI or these commands with the TUI closed. Native model installation may download files.

```sh
polystrata-tui models list
polystrata-tui models install --family qwen4 --model UD-IQ4_XS
polystrata-tui models import /path/to/model.gguf
polystrata-tui presets create daily --model MODEL_NAME --set port=9000
polystrata-tui presets edit daily --set context=8192
polystrata-tui presets edit daily --reset context
polystrata-tui presets edit daily --raw-flags='--max-context 8192'
polystrata-tui presets settings --search context
polystrata-tui presets show daily --effective
polystrata-tui presets list
```

Replace `MODEL_NAME` with a name from `models list`. Import also accepts a directory of GGUF shards. A preset stores only its overrides and inherits the installed model's current settings when launched. Reset an override to inherit it again. Raw flags are shell-quoted engine arguments and take precedence over matching preset settings. Use `presets settings` to discover available keys.

## Run and inspect

```sh
polystrata-tui --json run daily
polystrata-tui status daily
polystrata-tui metrics daily
polystrata-tui logs daily
polystrata-tui restart daily
polystrata-tui stop daily
polystrata-tui run daily --foreground
polystrata-tui status --port 9000
polystrata-tui metrics --port 9000
```

A background launch uses PolyStrata's runtime and returns when ready. With lazy loading, API readiness can precede model loading and generation readiness. An eagerly loaded model waits for generation readiness. A matching running preset is reused. Changed effective settings require an explicit restart. Port conflicts are reported, and servers started elsewhere remain under their original launcher's control. Status and metrics with `--port` are read-only and can inspect such servers. Foreground mode keeps the server in the calling terminal.

Use `--json` for machine-readable output and check the exit code for failure. Use `--help` on commands for their options.

## Native commands

Pass PolyStrata commands through explicitly for tuning, benchmarks, updates, and client integrations. Arguments after `--` go to `strata`.

```sh
polystrata-tui native -- tune --help
polystrata-tui native -- bench --help
polystrata-tui native -- update --help
polystrata-tui native -- connect --help
```

See the [release scope](docs/scope.md), [design decisions](docs/adr/), and [project website](https://mikilimj.github.io/polystrata-tui/).
