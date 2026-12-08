# Project-local item-library annotations are not discovered

**Draft for review; not filed.** The accompanying
`project-local-annotations.patch` is a preliminary source-level experiment,
not an upstream-ready fix.

## Environment

Qt Design Studio 4.8.2, Qt Creator commit
`6a7efe3cb350ece7c6498d252350c09d50f1ecd8`, Flathub
`io.qt.qtdesignstudio` app commit
`13a15c60641b30d778fb5a8c15695b61cab71a52c70fe5ad0b73c5fde5a8e349`,
KDE SDK 6.10 and Qt 6.10.3, Linux x86-64.

## Reproduction and observations

The accompanying `../project` uses the real runtime Kirigami modules through
project-local symlinks. `../diagnostics/run-palette.sh baseline` creates a
fresh copy, places the item-library metadata in its project and module
`designer/` directories, lists `*.metainfo` in the `.qmlproject`, and launches
Designer with isolated HOME, XDG data/config/cache and settings. The trace
shows no opens of that metadata; project storage indexes the native types but
has no corresponding item-library annotations. A canonical project path and
the `/home` path alias gave the same result.

For comparison, `../diagnostics/run-palette.sh injected` uses a version- and
commit-guarded diagnostic interposition to append the project's `designer/`
directory to the updater's existing annotation roots. The trace shows the
metadata opened, and project storage records the native type annotations.
The user confirmed that the **original three** metadata entries appeared in
Components, could be dropped, appeared in Navigator, rendered, and exposed
native properties in the live Designer session.

The saved result, preserved as
`../diagnostics/evidence/InitialPaletteDrop.ui.qml`, reveals a **separate
drop/import bug**: the file imports Kirigami and FormCard only as aliases,
but the drop creates unqualified `Heading`, `FormCard` and
`FormSwitchDelegate`. `qmllint` reports all three unresolved; a fresh QML
runtime fails with an unresolved dropped type (the first reported type varies
between runs). Live
canvas rendering did not establish that the generated document was valid.
This defect is not fixed by the annotation-root patch.

An interactive repeat using native `QmlSource` templates with the same
qualified aliases also produced unqualified declarations and unknown
components after reopen. The second exact saved result is
`../diagnostics/evidence/TemplatePaletteDrop.ui.qml`. Template defaults did
affect the generated properties, including the card's size.

In the matching source, `ReadingContext::lookup` retains the qualified AST
type and `ModelMerger::createNodeFromNode` copies it. But
[`QmlTextGenerator::toQml`](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/rewriter/qmltextgenerator.cpp#L185-L219)
interprets the prefix of `Kirigami.Heading` as an import URL or file and,
when no import matches, emits only `Heading`. Separately,
`ModelMerger::insertModel` asks `hasImport` to ignore aliases, so a template
and destination using different aliases need explicit reconciliation even
after the generator is corrected. Test same and different aliases, alias
collisions, nested components and unaliased imports through save and reopen.

## Expected and actual

Expected: an external type's project-local, documented item-library metadata
is discoverable without writing into the Designer installation.

Actual: in this build
[`QmlDesignerProjectManager::update()`](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/project/qmldesignerprojectmanager.cpp#L683-L702)
provides only the bundled `itemLibrary` annotation root. The
[updater](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/projectstorageupdater.cpp#L1085-L1131)
scans the roots it is given; project-local `designer/` scanning for property
editor files is a separate mechanism.

## Patch status and open questions

The draft patch appends `<project>/designer` to the annotation roots and
adds a unit test with a temporary project and `.metainfo` file. It applies to
the identified source revision, but the upstream test binary has not been
built or run. It is intentionally **not ready for submission**: the storage
table is keyed by type ID, and the draft does not define or test what happens
when a project annotation conflicts with an existing bundled or other
annotation. Priority, error reporting, removal/reload and trusted-project
behavior need a proper design and regression tests. The saved-document
alias bug also requires a separate fix and test.

Do not install the patch into the Flatpak or copy runtime libraries. The
diagnostic interposition is not a supported or ABI-stable deployment method.
