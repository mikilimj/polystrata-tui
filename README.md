# PolyStrata TUI

A terminal control panel and scriptable launcher for local [PolyStrata](https://github.com/simplexai-labs/PolyStrata) models on Linux.

## Install and open

Install the PolyStrata AUR package and make sure its `polystrata` launcher is available. Native commands use the installed `terminal/strata.py`. You also need Python 3.10 or newer. From this checkout, install the launcher in an isolated environment with pipx.

```sh
pipx install .
polystrata-tui
```

Alternatively, run it directly from the checkout with `python -m polystrata_tui`. In the examples below, replace `polystrata-tui` with that command when running from the checkout.

The TUI opens with no arguments. It guides you through model setup and offers preset and server controls, logs, and metrics. Installing or importing a model does not start a server. Launch one explicitly when you are ready.

## Terminal panel

The selected preset and current readout lead the screen; action keys stay in the footer.
At 90 columns and wider, a scrolling preset list appears beside the readout. Narrower
terminals show the selected preset above it. The selection survives resizing. Readouts
show their visible line range; use PgUp/PgDn to see the rest.

| Keys | Action |
| --- | --- |
| ↑/↓ or j/k | Select a preset |
| n / e / a | New preset / settings grid / advanced settings grid |
| i / d | Import local GGUF / download supported model |
| r / s / R | Run / stop / restart |
| v | Cycle status, metrics, and logs (external ports: status and metrics) |
| o / p | Monitor an external port read-only / return to presets |
| PgUp / PgDn | Scroll readouts, help, or settings |
| x / ? | Native commands / help |
| Enter / Esc | Submit / cancel a prompt |
| q | Close the panel; serving instances keep running |

Numeric readouts show units where applicable, including GB for RAM and VRAM,
watts and Celsius for GPU telemetry, and tokens and durations for inference.
Preset settings use the units expected by PolyStrata, such as MiB for memory reserves.

The settings grid shows each setting and its value. Values come from the
installed model unless the preset overrides them, in which case they have a
`*`. If the model leaves a setting unset, the grid shows PolyStrata's default
or labels it as runtime-dependent. Use ↑/↓ or j/k to
select a row, Enter to edit, Del to restore inheritance, and / to filter by
setting name. Ctrl+U clears the edit field and Esc returns to the dashboard.
Raw flags take precedence over matching preset settings.

Before this layout, several shortcut rows preceded the selected preset and readout.
The current [wide frame](tests/fixtures/dashboard-wide.txt) and
[narrow frame](tests/fixtures/dashboard-narrow.txt) are captured with fake data and
checked by the test suite.

### Terminal compatibility and troubleshooting

Use a Linux UTF-8 terminal with curses and at least **46 columns × 14 rows**.
Below that size, resize the terminal or press q to leave. No mouse or color support
is required: selection uses both a `>` marker and reverse video; errors have an
`ERROR:` label. The panel uses your terminal palette and background. Cyan marks actions and
selection, magenta marks headings, yellow marks prompts and work in progress,
green marks successful updates, and red marks errors. Set `NO_COLOR=1` for monochrome.
`TERM=dumb` may lack the cursor controls needed by curses; use the noninteractive
commands below if the panel cannot open or redraw properly. Piped invocation
returns an actionable error instead of opening fullscreen.

Common combining characters, CJK, emoji sequences, and long names are clipped by
terminal cell width. Emoji widths and Arabic/RTL shaping ultimately depend on your
terminal and font; the app preserves logical text and does not implement BiDi.
For screen readers and automation, use the normal CLI with `--json`; curses screen
reader support is limited. Prompts accept single-line input; multiline paste is
not supported. If an interrupted terminal is left in an unusual state, run `reset`.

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

Press `?` for help. `e` opens settings with common options first, `a` shows
only advanced settings, and PgUp/PgDn page through settings and readouts.

`native -- COMMAND` inherits terminal input and output for interactive tools. Add `--json` before `native` to capture its output in one JSON result. `run --foreground` stays attached to the terminal, requires the preset to be stopped, and cannot be combined with `--json`. The native server handles Ctrl+C and returns its own exit code.

## Development and testing

The package has no third-party runtime dependencies. Run from the checkout with
`python -m polystrata_tui` and run the headless test suite with:

```sh
python -m unittest discover -s tests
```

Tests use temporary directories, fake native executables, and fake screens, including
fixed normal/narrow frames, resizing, scrolling, Unicode clipping, and action
bindings. They do not require or modify a real PolyStrata installation.
