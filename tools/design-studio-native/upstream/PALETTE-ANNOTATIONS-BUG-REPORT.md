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

The [separate alias-handling report](PALETTE-ALIASES-BUG-REPORT.md) covers
invalid saved drops when modules are imported under aliases. That issue is
independent of annotation discovery and is not fixed by this draft patch.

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
