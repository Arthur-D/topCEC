# Native Kirigami Design Studio proof of concept

The **topCEC Design Studio** menu entry (`launch-workbench.sh`) keeps its
preferences, window layout and indexing state in a dedicated profile at
`${XDG_DATA_HOME:-$HOME/.local/share}/topcec-design-studio-profile` on the host.
It does not use the normal Qt Design Studio profile or production topCEC
settings. Only this additional directory is exposed to the interactive
sandbox; network, device and direct bus access remain disabled. Temporary
palette build artifacts still use a new directory for each launch.
Self-tests and the standalone diagnostic launchers always use disposable
profiles, even when a persistent profile is supplied in the environment.

The project uses the Kirigami Heading, FormCard and FormSwitchDelegate from
the `io.qt.qtdesignstudio` Flatpak; it does not use the topCEC backend.
Interactive rendering of all three was confirmed in Design Studio 4.8.2.
Heading's text editing was also confirmed. A separate diagnostic hook made
three native entries visible and draggable. Saved drops failed with qualified
imports; an unqualified-import experiment succeeded with important namespace
and hook limitations. See `diagnostics/README.md` before using it.

Run from this worktree, either on the host or in Qt Creator's Flatpak:

```sh
sh tools/design-studio-native/launch.sh
```

The project is `tools/design-studio-native/project/repro.qmlproject`. The
launcher discovers the current runtime's Qt QML directory, creates two
project-local symlinks to its installed KDE module trees, and refuses to
overwrite unrelated files or links. No libraries are copied, installed files
modified, or persistent Flatpak permissions changed. Each launch uses a new
temporary HOME, XDG data/config/cache and Designer settings directory. The
launcher never replaces project QML files.

The project-local overlay supports native rendering but is not a general
replacement for proper external-module support; indexing the KDE QML trees
can take time. The editor's reported platform import diagnostic is investigated
separately under `diagnostics/`.

`sh tools/design-studio-native/launch.sh --self-test` checks isolated headless
Designer state and native type exports; it does not validate graphical
rendering, palette registration or editing. `--prepare` creates or updates
the links without starting Designer.

On this system, start the project with this launcher rather than opening it
through `/home/arthur/...`: the launcher resolves the physical `/var/home/...`
path. Both the platform import warning and Heading text editing were
confirmed fixed interactively with this launcher.

For interactive testing, open `NativeOverview.ui.qml` in **Design > 2D**.
Check that all three components render and appear in Navigator. In Properties,
try editing the Heading's `text`, the FormCard's `maximumWidth`, and the
switch's `text` and `checked`, confirming each change in QML and on the
canvas where applicable. Record missing or ineffective fields and warnings;
undo trial edits. A separate disposable interactive palette experiment is
described in [diagnostics/README.md](diagnostics/README.md); it does not
change this launcher or the original project.

The [unfiled upstream report](upstream/BUG-REPORT.md) and its minimal
reproduction are preserved for review. `earlier-projects/` contains the
recovered comparison and import-variant project sources; they are historical
diagnostic inputs, not the working overlay.
