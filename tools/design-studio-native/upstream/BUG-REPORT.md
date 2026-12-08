# Design Studio 4.8.2 project storage does not index external QML imports

**Status:** draft; not filed. The reproduced failure is code-model type
resolution. The user subsequently confirmed interactive rendering of the
native symlink-overlay proof of concept. Components entries and Properties
editing are separate and have not been established by this reproduction.

## Environment

- Flathub `io.qt.qtdesignstudio` 4.8.2, commit
  `13a15c60641b30d778fb5a8c15695b61cab71a52c70fe5ad0b73c5fde5a8e349`;
  KDE SDK 6.10 and Qt 6.10.3, Linux x86_64.
- The [Flathub manifest](https://github.com/flathub/io.qt.qtdesignstudio/blob/15be2db52cd3/io.qt.qtdesignstudio.yaml)
  identifies Qt Creator `qds/v4.8.2`, commit
  `6a7efe3cb350ece7c6498d252350c09d50f1ecd8`.
- Headless Designer uses `QT_QPA_PLATFORM=offscreen` and
  `QT_QUICK_BACKEND=software`; it reports `QRhi is only compatible with default
  adaptation`. Do not use this run as proof of canvas rendering.
- HOME, XDG data/config/cache, settings, project and the persisted diagnostic
  project-storage database are under a fresh per-run directory.

## Reproduction

This directory contains a minimal pure-QML test under `minimal/`. It is not a
Kirigami replacement: it isolates module discovery from binary plugins.
`minimal/outside/repro.qmlproject` declares `../external` in `importPaths`.
That directory contains `Example/Native/qmldir`, `NativeHeading.qml` and a
`designer/example.metainfo`. `Case.ui.qml` imports the module as `Example`
and derives from `Example.NativeHeading`.

From the host, in this directory:

```sh
root="$(pwd -P)"
flatpak run --filesystem="$root" --command=sh io.qt.qtdesignstudio \
  "$root/run-minimal.sh" "$root" outside report-outside
flatpak run --filesystem="$root" --command=sh io.qt.qtdesignstudio \
  "$root/run-minimal.sh" "$root" inside report-inside
```

Each command creates a new project and state in `runs/minimal-*`; use fresh
run labels if repeating, for example append `outside-repeat1` as the third
script argument. Both runs deliberately terminate the event loop with timeout,
so status 124 is expected. The `inside` control copies the same module below
the project root and changes `importPaths` to `["."]`.

Expected: both project layouts expose the same type to Design mode. Actual:

- The normal QML runtime resolves `Example.NativeHeading` from the external
  path, and Designer's file trace opens the external `qmldir` and QML source.
  The runtime was stopped after four seconds; the trace is not a screenshot.
- With the external import, Designer reports
  `Skipping node with unknown type "Example.NativeHeading"`; its project
  storage has no `Example.Native/NativeHeading` export and records the
  `Case.ui.qml` prototype as `-1`.
- With the same module under the project root, no such warning occurs; project
  storage contains `Example.Native/NativeHeading` and a resolved prototype
  for `Case.ui.qml`.
- `designer/example.metainfo` was not opened even with an explicit project
  `Files` filter in a separate run. Consequently its palette registration was
  not verified. The file follows the structure of the installed
  `qtquickcontrols2.metainfo`.
- One initial, parallel versioned-import diagnostic exited 139 under the
  tracing harness. A later fresh single-file versioned test reached the
  expected timeout and reproduced the same unknown-type warning; the initial
  crash was not attributed to Designer itself.

## Native Kirigami evidence

Installed `org.kde.kirigami` re-exports
`org.kde.kirigami.controls`, whose `qmldir` exports `Heading 2.0`. Neither the
Kirigami nor Kirigami Addons module qmldir files declare `designersupported`.
Separate fresh tests of parent versus direct controls import, qualified versus
unqualified and explicit 2.0 imports all logged an unknown Heading type when
using installed external modules. A native FormCard switch also failed lookup.

With the same native module trees made visible below the project root, project
storage recorded `Heading` and `FormSwitchDelegate`, their document prototypes
resolved, and the unknown-type warnings disappeared. The parent module's
`moduleExportedImports` also contains the controls module. A project-local
symlink overlay to the installed modules produced the same type-model result
without copying libraries or changing installed files. The user confirmed
that Heading, FormCard and FormSwitchDelegate render interactively with this
overlay; property editing and palette registration remain separate questions.
The editor still reports a missing implicit `org.kde.kirigami.platform` import
in the user's session. A separate [editor-model investigation](../diagnostics/README.md)
reproduces this with a `/home` project alias and avoids it in isolated runs
using the canonical `/var/home` project path; interactive confirmation is
still pending. This is separate from the Designer storage reproduction above.

In copies of the native module trees with and without `designersupported`,
both resolved the native root types in project storage. That comparison does
not prove how the flag affects a graphical Puppet renderer. Qt 6.10.3's
[`QQmlImports::importExtension`](https://github.com/qt/qtdeclarative/blob/v6.10.3/src/qml/qml/qqmlimport.cpp#L895-L913)
only rejects a missing declaration when designer support is explicitly
required.

## Likely cause

In the matching 4.8.2 source,
[`qtQmldirPaths` and `directories`](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/project/qmldesignerprojectmanager.cpp#L471-L507)
construct a fixed list of Qt module directories.
[`QmlDesignerProjectManager::update`](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/project/qmldesignerprojectmanager.cpp#L679-L704)
passes those directories and the project root, not project `importPaths`, to
the storage updater. The
[updater](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/projectstorageupdater.cpp#L350-L388)
indexes those Qt directories and the project tree. This explains the storage
results, even though the separate QML tooling/runtime can read external files.
The [rewriter](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/rewriter/texttomodelmerger.cpp#L475-L493)
asks the model for type metadata and emits the
[warning](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/rewriter/texttomodelmerger.cpp#L861-L875)
when the metadata is invalid.

The same update supplies the bundled item-library path for type annotations;
the project-local metainfo test above was not consumed. This may warrant a
separate issue.

**Reset Code Model:** the 4.8.2
[action](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmljstools/qmljstoolsplugin.cpp#L54-L58)
resets the QML/JS
[snapshots and import scan](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/libs/qmljs/qmljsmodelmanagerinterface.cpp#L1794-L1813).
It was not tested interactively and should not be assumed to rebuild the
separate Designer storage with external roots. Fresh state reproduces the
problem without relying on stale caches.

**Suggested fix to investigate upstream:** populate Designer project storage
from the effective project import roots, respecting module precedence and
avoiding duplicate or conflicting URIs, and define how module designer
annotations are indexed. Add tests for an external module, a re-export, and a
project-local control. The symlink approach is a diagnostic workaround, not a
substitute for a fix.
