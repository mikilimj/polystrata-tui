# First release

- Support the PolyStrata AUR package on Linux.
- Discover installed models, import local model files, and download supported models.
- Create and edit named presets, including advanced launch settings.
- Put common settings first and provide a searchable advanced editor with an entry for raw engine flags.
- Start, stop, and restart servers from the control panel. Start a preset from the shell with `polystrata-tui run <preset>`.
- Display server status, logs, and live metrics. Show status and metrics for servers launched elsewhere and report port conflicts while leaving their lifecycle with the original launcher.
- Provide access to native PolyStrata commands for tuning, benchmarks, updates, and client integrations. Add dedicated screens for these operations in later releases.

## Scripted use

An external agent or script can launch a saved preset and use the resulting PolyStrata endpoint for local inference. The terminal UI can stay closed throughout that workflow.

For lazy-loading presets, launching succeeds when the API is ready and reports that the model is still unloaded. For eagerly loaded presets, launching waits for generation readiness.
