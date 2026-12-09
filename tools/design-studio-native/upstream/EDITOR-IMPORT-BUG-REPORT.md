# Editor reports missing qmldir re-export when a later import root is indexed

**Draft; not submitted.** This concerns the QML/JS editor model, separately
from the [Designer project-storage issue](BUG-REPORT.md).

## Environment

Flathub Qt Design Studio 4.8.2, Qt Creator commit
`6a7efe3cb350ece7c6498d252350c09d50f1ecd8`, KDE SDK 6.10 and Qt 6.10.3,
Linux x86-64. On this host `/home/arthur` resolves to `/var/home/arthur`.

## Reproduce

Use the accompanying `../diagnostics/run-platform.sh` on this layout:

```sh
sh ../diagnostics/run-platform.sh baseline
sh ../diagnostics/run-platform.sh baseline-alias
```

Each command constructs the same project-local symlink overlay to the
installed Kirigami modules and starts Designer with fresh isolated state.
The alias case passes `/home/...` project paths; the baseline uses physical
`/var/home/...` paths. The script prints the editor linker's diagnostic
lists and snapshot lookups. The observer targets the stated 4.8.2 x86-64
private ABI and must be adapted for other builds.

Expected: the parent module's `org.kde.kirigami.platform` and
`org.kde.kirigami.forms` re-exports resolve in both projects.

Actual: the last editor linker result for `NativeOverview` contains both
missing-import diagnostics in two fresh alias runs, and neither in repeated
canonical runs. In the alias case the project import root appears before
`/usr/lib/qml`; the inverse was observed in the canonical case. Snapshot
lookups report the project-local platform path as not scanned even though
the runtime platform path is found. The Designer and Puppets opened the
platform qmldir; interactive native rendering was confirmed independently.

Changing the platform qmldir from `optional plugin` to `plugin`, removing
`prefer`, importing platform 2.0 explicitly, or putting `/usr/lib/qml` first
in the project's `importPaths` did not eliminate the alias warning. Adding
an otherwise unlisted temporary QML file inside platform caused the editor
to find that project-local module; the forms warning remained. The file is a
diagnostic probe, not a recommended workaround.

## Source evidence

In the matching `qmljslink.cpp`, explicit library imports try candidates in a
loop, whereas a [qmldir re-export](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/libs/qmljs/qmljslink.cpp#L513-L560)
selects only the first existing module path and rejects it if its snapshot
entry is invalid. The [model manager](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/libs/qmljs/qmljsmodelmanagerinterface.cpp#L895-L1027)
loads library information independently and can discover a qmldir when
scanning a QML document's directory. The precise causes of the path-order
and snapshot-coverage differences require further investigation.

Consider making re-export discovery and lookup consistent with the effective
import roots and trying later valid candidates, with regression cases for
symlinked project paths and C++-only modules. Do not treat the working
canonical-path launch as a general fix.
