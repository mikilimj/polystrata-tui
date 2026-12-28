# PolyStrata TUI

PolyStrata TUI is a terminal control panel for PolyStrata. Its saved launch settings can also be used from the shell.

## Language

**Preset**:
A named selection of an installed model and explicit launch overrides. Settings outside those overrides follow the installed model’s defaults.

**Installed model**:
A model that PolyStrata has prepared for serving on this machine, including the files it needs to launch.

**Serving instance**:
A running PolyStrata server started with a particular model and launch settings.

**Lazy loading**:
A serving mode in which the API can accept requests before the model is loaded. The first inference request loads the model.
