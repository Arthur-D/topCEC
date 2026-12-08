# Editor import and native metadata investigation

Tested with the Flathub Qt Design Studio 4.8.2 build identified in the
[unfiled upstream report](../upstream/BUG-REPORT.md). These observations are
about the QML/JS editor model, not the separate Designer project storage or
the Puppet renderer.

## Platform import

The same native overlay produces different editor diagnostics when opened
through different paths on this machine, where `/home/arthur` resolves to
`/var/home/arthur`:

| Experiment | Last observed `NativeOverview` linker diagnostics |
|---|---|
| Canonical `/var/home/...` project | No platform or forms error |
| `/home/...` alias, original symlink overlay | Platform and forms not found |
| Alias, physical platform directory with unchanged qmldir | Platform and forms not found |
| Alias, change only `optional plugin` to `plugin` | Platform and forms not found |
| Alias, remove only `prefer` | Platform and forms not found |
| Alias, add an unlisted QML file to platform | Platform resolves; forms still not found |
| Alias, add and list the QML file in qmldir | Platform resolves; forms still not found |
| Alias, explicitly import platform 2.0 | Platform and forms not found |
| Alias, put the runtime root first in project `importPaths` | Platform and forms not found |

The QML file was a temporary diagnostic probe, not part of the working
project or a proposed stand-in. `forms` also has no physical QML components,
but uses a required `plugin`, so it is an independent counterexample to the
optional-plugin hypothesis. The Designer project-storage database indexed
19 platform exports; C++-only metadata is not categorically unsupported.

The observer recorded a found snapshot entry for
`/usr/lib/qml/org/kde/kirigami/platform`, but an unscanned entry for the
project-local platform path when the missing-import diagnostic was emitted.
In the alias case the project import root preceded `/usr/lib/qml`; in the
canonical case the runtime root preceded the project root. With the extra
QML file the alias project's platform entry became found. This supports a
project-path/import-precedence and discovery defect, not an ABI or Puppet
rendering failure. The path spelling changes more than the displayed path:
the observed import-root order also changes, so do not attribute the result
solely to canonicalization of snapshot keys.

In the matching 4.8.2 source, `findNewQmlLibraryInPath` registers a qmldir and
its type information, while `findNewLibraryImports` only scans a direct
library import if it has a valid version. The import scan walks directories,
and QML files can cause their own directory to be scanned. For a qmldir
re-export, `LinkPrivate::importLibrary` uses the **first** existing
`modulePaths` result and fails if that particular path has no valid snapshot
entry; unlike explicit imports it does not try the other candidates.
See [model manager](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/libs/qmljs/qmljsmodelmanagerinterface.cpp#L895-L1027)
and [linker](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/libs/qmljs/qmljslink.cpp#L487-L560).
The precise reason for the different root ordering and project-local scan
coverage remains to be established.

The normal launcher resolves its project directory with `pwd -P` before
passing it to Design Studio, so it avoids the reproduced alias case. An
isolated headless launch of the actual recovered project through that
launcher produced a final `NativeOverview` linker result with no diagnostics.
This is a tested local workaround, not a general upstream fix; verify the
editor diagnostic in the interactive session too.

## Properties and Components

The user confirmed that all three native types render and appear in Navigator,
that editing Heading's `text` updates the canvas and source, and that its
`level` and `type` appear under Exposed Custom Properties. This does not yet
verify editing FormCard or FormSwitchDelegate properties. In an isolated
canonical-path Designer project, storage recorded Heading's inherited
`text`, FormCard's `maximumWidth`, and FormSwitchDelegate's inherited `text`
and `checked`.

The native Components test placed `native.metainfo`, modeled on the
installed Controls metadata, in the project `designer/` and both module
`designer/` directories, and explicitly included metainfo files in the
project. The trace showed no opens of those files and storage had no item
library annotations for the three native types. This does not prove that no
other registration mechanism works, nor does it test drag-and-drop.
In this version the [project manager](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/project/qmldesignerprojectmanager.cpp#L522-L535)
supplies the bundled `itemLibrary` directory for type annotations; the
[updater](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/projectstorageupdater.cpp#L929-L945)
separately scans project-local `designer/` directories for property-editor
QML files. Do not copy metadata into the installed runtime.

### Palette annotation experiment

The normal canonical-path and `/home` alias experiments both indexed all
three native types, opened none of the project `native.metainfo` files and
stored no corresponding item-library annotations. Thus canonicalization
fixes the observed editor-import warning but did not make these tested
metadata locations work. Both experiments included the files in the
`.qmlproject`; an import path or project-file entry alone is not an
annotation root in the inspected implementation.

The matching 4.8.2
[project manager update](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/project/qmldesignerprojectmanager.cpp#L683-L702)
passes only its bundled resource `qmldesigner/itemLibrary` as the annotation
root. The
[annotation updater](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/projectstorageupdater.cpp#L1085-L1131)
recursively scans those roots for `*.metainfo`. The installed Qt Quick
Controls metadata lives there; the module-local `designer/` directories used
in the earlier test are not added to that list. `QDS_QML_IMPORT_OVERRIDE`
changes the QML import override path, not this separate annotation-root
argument. No supported project-local annotation-root setting was found in
the inspected path.

To isolate the root-path question, a **diagnostic-only**, private-ABI
interposition appends the temporary project's `designer/` directory to the
existing root list without modifying the installed files or replacing the
normal launcher. In a fresh traced run, Designer opened that file and attached
three nonempty item-library annotations to the correct native type IDs.
The database contains the expected names, categories, required imports,
tooltips, text defaults and readable icon paths. The test symlinks the
installed Controls label, frame and switch icons as placeholders; they are
not proposed as final Kirigami artwork. Heading's candidate `requiredImport`
is the already-imported umbrella module, while its annotated type remains
`org.kde.kirigami.controls.Heading`. The actual effects of this choice on
drag-and-drop and generated imports have not been verified.

The [Components model](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/components/itemlibrary/itemlibrarymodel.cpp#L434-L530)
retrieves these annotations, checks the resolved type and `QtQuick.Item`
ancestry or visibility hint, and groups entries by required import and
category. The [annotation reader](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/typeannotationreader.cpp#L242-L288)
resolves icon paths relative to the metadata file and currently ignores its
`version` field. An indexed annotation alone does **not** prove an entry is
visible, an icon is rendered, or a drop creates a valid native node.

### Interactive native palette test

Run this exact command from a terminal on the host or inside Qt Creator:

```sh
sh /home/arthur/Programs/copilot-worktrees/topCEC/native-kirigami-design-studio/tools/design-studio-native/diagnostics/run-palette.sh interactive
```

The script prints the temporary `repro.qmlproject` path and isolated state
directory, then opens a **copy** of `NativeOverview.ui.qml` in a separate
Designer instance. It uses the installed Flatpak permissions, creates no
additional filesystem grants, and does not alter the original project,
autosave, normal launcher or runtime. The QML overlay links to the current
runtime. If Designer fails to start, its errors remain visible in the
terminal.

1. In Design > 2D, find the `Native Kirigami Test` category under the
   Kirigami and Kirigami Addons imports (also check unimported components).
   Record whether all three named entries and their placeholder icons appear.
2. Drag **Native Kirigami Heading** onto the canvas and **Native Form Card**
   into the layout; drag **Native Form Switch** inside the card. Record any
   rejected drop or warning.
3. Check Navigator, rendering and generated QML: the created objects should
   resolve to native Heading, FormCard and FormSwitchDelegate, not unrelated
   items. Confirm the Heading and switch text defaults, then edit their
   `text` and the switch's `checked` property. Record generated imports and
   any errors, including errors after saving and reopening the copied file.

The hook temporarily interposes the exported private
`ProjectStorageUpdater::update` function and appends the copied project's
`designer/` directory to its annotation roots. It leaves the bundled roots
intact and does not patch executable or runtime files. Closing the diagnostic
Designer process removes the intervention; its separate copied project and
state remain in the printed ignored `diagnostics/runs/` directory so test
edits can be inspected or the specific directory removed later. The ordinary
launcher never loads the hook. The script refuses an unrecognized app or
runtime commit and verifies the tested Qt Core and Designer Core hashes; this
is a precaution, not a stability guarantee. A Flatpak update deliberately
blocks the diagnostic until the ABI is re-investigated. The exact interactive
launch path was exercised headlessly under `strace`, which verified isolated
state paths and all three stored annotations; only a human interactive test
can establish visibility, rendering and drag-and-drop.

### Project-local native-derived components

The separate `wrappers` experiment adds three plain QML subclasses whose
roots are the native Heading, FormCard and FormSwitchDelegate. With no
interposition, project storage indexed each wrapper as a local directory
export with the expected native prototype; the native types still had no
palette annotations. This is not a test of palette visibility, dropping,
rendering or property editing. Dropped wrappers would introduce project
types, not direct native component declarations.

To inspect this independently, run `sh
tools/design-studio-native/diagnostics/run-palette.sh interactive-wrappers`
from the worktree and look for the three `Palette*` types under My Components.
It opens another disposable project without the hook. This is not a visual
stand-in or a proposed change to production code.

### Longer-term options

The interposition is useful for a targeted experiment, not a maintainable
launcher extension: it relies on private C++ object layout and symbol
interposition, has no ABI guarantee, and must be revalidated after updates.
The installed Flatpak's `flatpak run --app-path` substitutes the **whole**
`/app` tree; `--filesystem` exposes host paths but does not overlay a single
installed item-library directory. There is no identified supported setting
that redirects only the annotation resource root. An alternate `/app` tree
would need to track the complete Designer layout and runtime, so it is not
recommended here; no alternate runtime or persistent permissions were
installed or tested.

A small upstream change is a cleaner candidate: have
`QmlDesignerProjectManager::update()` pass a project-local annotation root
alongside the bundled root, then let the existing updater read it. This is a
source-level proposal, not a tested patch. Upstream would need to define
duplicate-type precedence, project trust and file watching/reload behavior,
and test both palette visibility and drop/import generation. Keep the
existing native launcher until such a supported mechanism is established.

## Reproduce

From the worktree, use `sh tools/design-studio-native/diagnostics/run-platform.sh`
with one of `baseline`, `split`, `plugin`, `unlisted-qml`, `listed-qml`,
`no-prefer`, `versioned-import`, or `runtime-first`. Append `-alias` to open the generated
project through `/home` instead of `/var/home` on this machine. Each launch
has fresh HOME, XDG data/config/cache and settings, verifies opened paths with
`strace`, and stores ignored evidence under `diagnostics/runs/`.

The diagnostic observer is specific to the 4.8.2 x86-64 private Qt Creator
and Qt 6.10 ABI. It logs the editor linker's diagnostic list and snapshot
lookups without modifying them. It is not loaded by the normal launcher.
`QMLJS_LOOKUP` status 0 means not scanned and 2 means found. Generated
diagnostic lines for other documents do not by themselves prove what is shown
in `NativeOverview`; use its final `QMLJS_LINK` line.

Run `sh tools/design-studio-native/diagnostics/run-palette.sh baseline`,
`baseline-alias`, `injected`, or `wrappers` for the palette experiments. The alias case
requires `/home` to resolve to `/var/home` for this project. The injected
experiment uses the private 4.8.2 x86-64 ABI and Qt 6.10.3: do not use it
with a different Designer build or as an interactive launcher. All three use
fresh isolated HOME, XDG data/config/cache and settings; `strace` checks the
opened state paths and the script verifies native exports and annotation
results. These diagnostics do not prove interactive palette behavior.

The project diagnostics above were traced for isolation. A separate
`qtdesignstudio -help` invocation used fresh isolated HOME, XDG and settings
paths but was not traced; it opened no diagnostic project.
