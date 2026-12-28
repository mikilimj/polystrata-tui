# Use PolyStrata’s runtime

`polystrata-tui run <preset>` starts a background server through PolyStrata’s own runtime and returns when the server is ready. This lets users close the terminal or TUI while the model keeps serving and gives both interfaces the same lifecycle controls. `--foreground` runs the server in the calling terminal for troubleshooting and interactive use.
