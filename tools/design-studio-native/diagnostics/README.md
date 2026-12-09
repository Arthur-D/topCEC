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
annotations to the native type IDs. The current metadata covers Heading,
Icon, InlineMessage, FormCard, FormCardPage, FormSwitchDelegate,
FormButtonDelegate, FormCheckDelegate, FormTextDelegate,
FormSpinBoxDelegate and FormDelegateSeparator. These cover the visual native
types used by topCEC, plus the previously tested switch. The nonvisual
Action, application-root ApplicationWindow and contextual GlobalDrawer are
not exposed as arbitrary canvas items. The test reuses installed Controls
icons; they are placeholders, not final Kirigami artwork.

The [Components model](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/components/itemlibrary/itemlibrarymodel.cpp#L434-L530)
retrieves these annotations, checks the resolved type and `QtQuick.Item`
ancestry or visibility hint, and groups entries by required import and
category. The [annotation reader](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/typeannotationreader.cpp#L242-L288)
resolves icon paths relative to the metadata file and currently ignores its
`version` field. An indexed annotation alone does not prove a drop creates
valid QML.

The user confirmed that the original Heading, FormCard and switch entries
were visible, draggable, rendered and exposed native properties in Designer.
After the user saved the result, however, the newly inserted declarations were
unqualified `Heading`, `FormCard` and `FormSwitchDelegate`, despite the
document having only aliased Kirigami imports. `qmllint` reports all three
unresolved, and a fresh isolated QML runtime fails to load the file (reporting
an unresolved dropped type in observed runs). The exact saved file is preserved at
`evidence/InitialPaletteDrop.ui.qml`; the original interactive file and
user changes were not altered. Thus the original palette drops are **not
valid reusable QML**, even though they rendered in the open session.

The user tested native-root `QmlSource` templates using the same aliases in
a second disposable project. The templates influenced the inserted
properties, but the saved declarations were again unqualified and reopened
with unknown-component errors. The exact saved file is preserved at
`evidence/TemplatePaletteDrop.ui.qml`; `alias-repro` checks both snapshots
with strict lint and a fresh runtime. Do not use these palette drops as valid
QML or treat the templates as a fix.

The matching source explains the template failure: the
[reader](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/rewriter/texttomodelmerger.cpp#L480-L496)
retains the qualified type in the model, and
[ModelMerger](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/designercoreutils/modelmerger.cpp#L151-L190)
copies that representation. However,
[QmlTextGenerator::toQml](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/rewriter/qmltextgenerator.cpp#L185-L219)
splits `Kirigami.Heading`, compares `Kirigami` with import URLs or file
paths rather than existing import aliases, and emits only `Heading` when
there is no match. The same applies to `FormCard.FormCard`.
Separately, ModelMerger considers imports equivalent while ignoring aliases:
if the destination imports the same module under a different alias, merely
preserving the template's prefix can still create an unresolved type. A
complete fix must reconcile source and destination imports and avoid alias
collisions, including nested nodes and bindings. No such fix is validated.

The FormCard template starts at 320 by at least 100 logical pixels, rather
than the native empty card's 2 by 2. Its height grows with `implicitHeight`;
`Layout.minimumHeight` retains a useful empty size in layouts. A headless
native QML geometry probe measured an empty card at 320 by 100 and a card
with four native switches at 162 pixels high. Native FormCard already
forwards its default `delegates` property into its internal ColumnLayout;
this avoids adding a visual stand-in or an extra layout in production.
The user confirmed the inserted card had a reasonable size and one switch
could be nested in Navigator. Multiple-delegate stacking and the effect of
the minimum height remain unverified, and the saved QML is invalid.

### Unqualified-import experiment

`sh tools/design-studio-native/diagnostics/run-palette.sh unqualified` makes
a disposable copy of the test project, changes only that copy to unqualified
Kirigami and FormCard imports, and additionally imports QtQuick.Controls
unqualified to exercise the wider namespace. With the guarded annotation
hook and isolated Designer state, the baseline file passes strict `qmllint`
and a fresh headless QML engine instantiates native Heading, FormCard and
FormSwitchDelegate with the expected properties. This does **not** verify
Designer canvas rendering, property editing or a palette-generated file.
Templates still contain qualified imports; this experiment tests whether the
destination's unqualified imports make the generated unqualified names work.

In the interactive experiment the user initially saw a prohibited-drop
cursor, then reported that dropping worked. The saved file contains direct
unqualified Heading, FormCard and FormSwitchDelegate declarations, with no
added Kirigami aliases. An exact snapshot is
`evidence/UnqualifiedPaletteDrop.ui.qml`. Strict lint and a fresh QML engine
load pass with the Flatpak's `/app/lib/qml` also on the lint path: the user
added a Designer RectangleItem, which brought in QtQuick.Studio imports.
Those Studio modules are not necessarily available outside Design Studio.
In a fresh isolated Designer launched directly on a copy of the snapshot, the
user reported the three dropped components and native property editing
seemed to work. A card and switch were dropped separately; inserting and
stacking multiple delegates inside the new card remains unverified.

The script also compares distinct indexed type IDs for QtQuick, Layouts,
Controls Basic (the installed default style), Kirigami and its qmldir
re-exports, and FormCard. It found `Action`, `ApplicationWindow`, `Dialog`
and `Page` in both Controls Basic and Kirigami, and `AboutPage` in Kirigami
and FormCard; other overlaps were `AboutItem`, `InputMethod`, `WheelEvent`
and `WheelHandler`. This is an indexed-name comparison, not proof of QML
resolution priority or exhaustive coverage of every Controls style or
transitive dependency. The three types in the baseline probe resolve and
instantiate, but adding unqualified modules can change the meaning of other
names. topCEC already qualifies Controls, Kirigami and FormCard; keeping
Controls qualified in any prospective designable file reduces collisions.
Imports are file-local, so such a file can coexist with qualified imports in
other files. Whether that arrangement is safe and useful for a particular
file depends on its complete imports, names, generated code and runtime;
no production conversion is proposed.

For the remaining interactive test, run:

```sh
sh /home/arthur/Programs/copilot-worktrees/topCEC/native-kirigami-design-studio/tools/design-studio-native/diagnostics/run-palette.sh interactive-unqualified
```

The printed `repro.qmlproject` is a new copy with fresh isolated settings.
The installed runtime, original project, autosave and ordinary launcher are
not modified. The same temporary ABI-specific annotation hook is used as in
the previous experiment. Keep the printed project path:

1. Confirm the three existing native components render. Drag Heading and
   FormCard from Components and a FormSwitchDelegate into the new card.
2. Edit the new Heading's `text` and `level`, and the switch's `text` and
   `checked`; confirm the canvas, Navigator and source update. Note any
   import changes and unexpected controls.
3. Save the copy. To check a fresh Designer session without switching
   projects within a running process, close that diagnostic instance and
   launch a new disposable copy of the saved file:

   ```sh
   sh /home/arthur/Programs/copilot-worktrees/topCEC/native-kirigami-design-studio/tools/design-studio-native/diagnostics/run-palette.sh interactive-unqualified-reopen /path/printed/by/launcher/project/NativeOverview.ui.qml
   ```

   Confirm the drops render and remain editable, and imports resolve without
   errors. The source saved file is copied, not edited.
4. On the host or in Qt Creator, run this with the printed saved file path:

   ```sh
   sh /home/arthur/Programs/copilot-worktrees/topCEC/native-kirigami-design-studio/tools/design-studio-native/diagnostics/validate-unqualified.sh /path/printed/by/launcher/project/NativeOverview.ui.qml
   ```

The validator copies the saved file into a fresh isolated runtime overlay,
then runs strict lint and loads the copy in a fresh QML engine. It does not
reopen Designer or prove visual rendering; retain its output and the original
saved path. Runtime loading without warnings is not a substitute for
checking the actual generated types and edited values.

Opening another diagnostic project in an already running diagnostic Designer
process caused an abort for the user, with `ExportedTypeCannotBeInserted
{AboutComponent}` and a subsequent vector bounds assertion. The cause is not
established. Do not infer this crash was caused by unqualified imports or the
hook; avoid the project-switch procedure. A fresh isolated headless launch of
the saved snapshot stayed running for the test timeout, and the fresh
interactive copy was usable. Separately, warnings shown in a regular Designer
window referred to the older `palette-interactive.RWj81A` project, not the
new unqualified test; they do not establish its reopen result.

### Interactive native palette test

The following remains a diagnostic only: both tested insertion paths produce
invalid saved QML. Run it from a terminal on the host or inside Qt Creator:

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

1. In Design > 2D, find the `Kirigami` and `Kirigami Forms` categories under
   the Kirigami and Kirigami Addons imports (also check unimported components).
   Record which of the 11 entries and their placeholder icons appear.
2. Drag **Kirigami Heading** onto the canvas and **Form Card** into the
   layout; drag **Form Switch**, **Form Button** and **Form Separator** into
   the card. Check its initial size and whether the delegates stack correctly.
3. Check Navigator, rendering and generated QML: the created objects should
   resolve to native Heading, FormCard and FormSwitchDelegate, not unrelated
   items. Confirm the Heading and switch text defaults, then edit their
   `text` and the switch's `checked` property. Record generated imports and
   any errors, including errors after saving and reopening the copied file.
   The generated types must be qualified by the imports that actually exist.
   Keep this experiment in the disposable project until it passes.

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

A small upstream change is a cleaner candidate: add a project-local annotation
root alongside the bundled root and let the existing updater read it. A
[draft patch and regression test](../upstream/project-local-annotations.patch)
and [unfiled report](../upstream/PALETTE-ANNOTATIONS-BUG-REPORT.md) are
provided for review. The patch applies to the matching source but is not
built or upstream-ready: type-ID collisions can violate storage uniqueness.
Upstream needs to define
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
experiment uses the private 4.8.2 x86-64 ABI and Qt 6.10.3 and must not be
used with a different Designer build. All four use
fresh isolated HOME, XDG data/config/cache and settings; `strace` checks the
opened state paths and the script verifies native exports and annotation
results. The injected mode also lints the templates and runs the native
FormCard sizing probe; it does not prove valid Designer-generated QML.
`sh tools/design-studio-native/diagnostics/run-palette.sh alias-repro`
replays the saved original drop using isolated QML tools; its unresolved-type
and runtime errors are expected and printed.

The project diagnostics above were traced for isolation. A separate
`qtdesignstudio -help` invocation used fresh isolated HOME, XDG and settings
paths but was not traced; it opened no diagnostic project.
