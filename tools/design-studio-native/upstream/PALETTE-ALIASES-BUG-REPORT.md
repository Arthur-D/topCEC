# Palette insertion loses QML import aliases

**Draft for review; not filed.** This is separate from project-local
annotation discovery; no alias patch is included.

## Environment and reproduction

Qt Design Studio 4.8.2, Qt Creator commit
`6a7efe3cb350ece7c6498d252350c09d50f1ecd8`, Flathub
`io.qt.qtdesignstudio` app commit
`13a15c60641b30d778fb5a8c15695b61cab71a52c70fe5ad0b73c5fde5a8e349`,
KDE SDK 6.10 and Qt 6.10.3, Linux x86-64.

The project imports `org.kde.kirigami as Kirigami` and
`org.kde.kirigamiaddons.formcard as FormCard`. Native types render and can be
edited. After adding item-library annotations through a temporary diagnostic
annotation-root intervention, drag Heading, FormCard and FormSwitchDelegate
onto the canvas and save. Despite those imports the inserted declarations
are unqualified, and strict lint and a fresh runtime reject the file.
An exact saved example is `../diagnostics/evidence/InitialPaletteDrop.ui.qml`.
An independent repeat with qualified native-root `QmlSource` templates
produced the same failure, preserved as
`../diagnostics/evidence/TemplatePaletteDrop.ui.qml`. Reproduce the two
saved-file failures with `sh ../diagnostics/run-palette.sh alias-repro` from
this directory. The diagnostic hook only enables annotation discovery; it
does not patch the rewriter.

Expected: inserted declarations resolve to the intended types under the
document's imports after saving and reopening. Actual: `Heading`, `FormCard`
and `FormSwitchDelegate` are emitted despite only qualified imports. A live
canvas alone did not reveal the saved-file failure.

## Source investigation

In the matching source, `ReadingContext::lookup` retains the qualified AST
type and `ModelMerger::createNodeFromNode` copies the representation.
[`QmlTextGenerator::toQml`](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/rewriter/qmltextgenerator.cpp#L185-L219)
splits `Kirigami.Heading`, compares `Kirigami` against import URLs and
file paths rather than aliases, and emits `Heading` if no match is found.
This explains the qualified-template result. Separately,
[`ModelMerger::insertModel`](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/designercoreutils/modelmerger.cpp#L173-L190)
calls `hasImport` while ignoring aliases, so simply keeping a template prefix
does not address destinations using a different alias or alias collisions.
A fix needs tests for matching and different aliases, name collisions, nested
nodes, bindings, unaliased imports and fresh save/reopen.

## Local workaround and limits

The same native palette entries were dropped in a test file with unqualified
Kirigami and FormCard imports. The saved file passes strict lint and loads in
a fresh QML engine; the user reported that the dropped components and native
property editing worked in a fresh isolated Designer copy. The exact file is
`../diagnostics/evidence/UnqualifiedPaletteDrop.ui.qml`. This is a
file-specific workaround, not a general alias fix: module namespaces can
collide, and annotation registration still requires a separate mechanism.
