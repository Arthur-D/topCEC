# Native Standby design prototype

This is a separate, editable approximation of topCEC's Standby page using
native Kirigami and Kirigami Addons, not a replacement for production QML.
`project/Standby.ui.qml` is the design surface; `mockStandbyData.js` provides
static sample data. The runtime shell provides a visual context, not a full
application: search, navigation, device selection, saving, browser setup and
copy actions do not implement production behavior. Some controls and
disclosures change local visual state only. No topCEC backend or service is
used.

## Open in Qt Design Studio

From a host terminal or Qt Creator terminal, on the tested checkout:

```sh
sh /home/arthur/Programs/copilot-worktrees/topCEC/native-kirigami-design-studio/tools/design-studio-native/standby/launch.sh --palette --widget-app
```

The launcher requests `org.kde.desktop` Controls with a Basic fallback by
default. It explicitly forwards both variables across the Flatpak boundary;
set `QT_QUICK_CONTROLS_STYLE` and `QT_QUICK_CONTROLS_FALLBACK_STYLE` before
launching to choose other styles. The printed values are requests, not proof
that a future runtime or Designer setting honored them.

The user's three-way test found widget-only and widget-plus-KDE visually
indistinguishable. This command requests widget-based Puppet and leaves
platform-theme selection automatic. `--kde-platform` remains available because
the two platform themes can differ in font and desktop integration. The
launcher does not change installed files or persistent settings. The
widget-app setting uses a Designer-specific mechanism; it and the palette hook
remain experimental. Explicit Designer light/dark selection and live theme
changes are not verified. See [styling evidence and warnings](STYLING.md).

The project is
`tools/design-studio-native/standby/project/standby.qmlproject`. The launcher
prints its canonical absolute path and an isolated temporary settings/data/cache
directory, then opens `Standby.ui.qml`. Edits to this project are persistent:
save them deliberately and preserve any existing edits. Open a separate copy
if experimenting with drops.

The design surface includes the production page's `Units.largeSpacing` inset,
but not the surrounding application window, drawer or toolbar. The runtime
shell supplies those and preserves the production-like width cap; use
`--runtime` to compare in that context. Its shell is not the editable design
surface. Designer's apparent fonts and canvas scaling may differ from the
ordinary runtime, so check both instead of adjusting font sizes by eye.

`--palette` is **optional and experimental**. It compiles a temporary
private-ABI interposition hook and adds a temporary annotation root, retaining
the bundled roots. It does not patch installed files. It is guarded by the
tested Designer and runtime commits and library hashes; a Flatpak update can
block it until revalidated. Omitting `--palette` opens the same native project
without the hook:

```sh
sh tools/design-studio-native/standby/launch.sh
```

The launcher creates ignored `project/org/kde` symlinks to the current
Flatpak QML installation and tracks their previous root for updates. It refuses
unrecognized existing paths. No libraries are copied, installed runtime files
changed, or persistent Flatpak permissions added. The original native
launcher is unchanged. Temporary Designer state is retained at the printed
path while the Flatpak instance exists; its temporary directory may disappear
when the instance exits.

The experimental metadata includes the native visual types used across
topCEC, including this page's Heading, Icon, FormCard and FormButtonDelegate.
It reuses Qt Quick Controls icons as placeholders. Registration of those four
types was checked in isolated project storage; interactive palette insertion
and editing in this larger prototype still need confirmation. The earlier
small test confirmed native Heading, FormCard and FormSwitchDelegate rendering,
properties and drag-and-drop with the hook. Multiple delegates stacked inside
an inserted card remain unverified.

The editable file uses unqualified Kirigami imports to work around Designer's
alias-stripping during palette insertion. QtQuick.Controls stays qualified to
reduce name collisions. Imports are file-local; the runtime shell keeps its
qualified imports. Check generated source, imports, and fresh runtime loading
after palette drops: other imported names may still collide.

## Editing workflow

Use a separate worktree for experiments; it starts from the committed version
and does **not** include unsaved or uncommitted edits from this checkout.
Preserve those edits and autosaves separately. From this checkout:

```sh
worktree=$(mktemp -d "$HOME/Programs/copilot-worktrees/topCEC/standby-edit.XXXXXXXX")
git worktree add --detach "$worktree" HEAD
sh "$worktree/tools/design-studio-native/standby/launch.sh" --palette --widget-app
```

In the copied `Standby.ui.qml`:

1. Select an existing native Heading in Navigator. Change its literal `text`
   and `level` in Properties, and check the canvas and QML source. Do not
   replace an existing binding just to test a property.
2. Try reordering siblings within the same `ColumnLayout` using Navigator.
   Check the resulting source order, layout parent and `Layout.*` properties.
3. Add a Kirigami Heading and Form Card from Components. Try inserting two
   Form Switch delegates into the card and check their parent, order and native
   properties. Multiple delegates in a palette-inserted card are not yet
   interactively verified; stop if nesting or generated QML is wrong.
4. Save, inspect imports, bindings and the complete diff, then close Designer.
   Run the same launcher command again and confirm that the saved components
   render and remain editable. Check the saved file in a fresh QML engine:

   ```sh
   git -C "$worktree" diff --check
   git -C "$worktree" diff -- tools/design-studio-native/standby/project/Standby.ui.qml
   sh "$worktree/tools/design-studio-native/standby/launch.sh" --self-test --palette --widget-app
   ```

The self-test checks this prototype's expected controls and palette metadata;
it is not a general proof that arbitrary Designer edits preserved behavior.
Keep the experimental worktree and its edits until reviewed. Visual editing,
reordering and save/reopen of this larger prototype with the widget option
remain to be confirmed interactively.

To transfer an approved visual change, review the prototype diff and apply only
the corresponding layout or property change to `cec-tv/topcec.qml`; do not
replace its production tree with the mock. Production uses qualified
`Kirigami`/`FormCard` imports, `SelectableHeading`, `SurfaceFrame`, and backend
bindings and handlers that differ from the prototype. Preserve those imports,
object names, `Layout.*` constraints, bindings, signals, accessibility and
application logic. Review the production diff and use the isolated
`tools/preview/launch.sh` with relevant themes, states and scroll positions
before accepting the transfer.

## Runtime and checks

```sh
sh tools/design-studio-native/standby/launch.sh --runtime
sh tools/design-studio-native/standby/launch.sh --self-test
sh tools/design-studio-native/standby/launch.sh --self-test --palette --widget-app
sh tools/design-studio-native/standby/launch.sh --self-test --palette --kde-platform --widget-app
```

`--runtime` runs the prototype in an ordinary QML engine in the Designer
Flatpak, not the Designer or topCEC backend. Self-tests copy the project to
temporary state, run strict QML lint and a responsive runtime probe, and trace
an isolated headless Designer startup. The palette test also verifies that the
four Standby type annotations were indexed; indexing alone does not prove a
visible palette or valid generated QML. With the default style the Designer
import trace must also show Puppet resolving the prototype's checkbox, button
and combo box to the KDE style. `--kde-platform` checks for the KDE platform
plugin in the Puppet log.

To reproduce headless light/dark comparisons at 1060 x 700 and scale 1:

```sh
for theme in light dark; do
    for scroll in 0 1; do
        sh tools/design-studio-native/standby/capture.sh "$theme" "$scroll"
        sh tools/preview/launch.sh --capture --theme "$theme" --section standby \
            --scenario inhibitors --scroll "$scroll" --scale 1
    done
done
```

Both use the installed topCEC Flatpak and the existing preview isolation and
theme verification; neither connects to the service. Their printed PNGs and
JSON role evidence are under `~/.cache/topcec-preview/screenshots`. The
prototype uses semantic fallback icons when the sample app icons are missing;
the application window icon is still generic. Headless navigation selection,
shadows and control outlines can differ on the desktop; scrolled content may
overlap the toolbar. Interactive Designer appearance, editing, palette
insertion and saved/reopened QML for this prototype remain to be checked.

Avoid switching diagnostic projects in a running Designer process: one earlier
switch aborted with `ExportedTypeCannotBeInserted{AboutComponent}` and a
vector bounds assertion. Its cause and reproducibility are unknown; a fresh
process opening a copy worked. Close the diagnostic process and start a fresh
one instead.

The separate unsubmitted [annotation-root](../upstream/PALETTE-ANNOTATIONS-BUG-REPORT.md)
and [alias-handling](../upstream/PALETTE-ALIASES-BUG-REPORT.md) reports and
their reproductions remain available for review. The annotation patch is a
draft, not an upstream-ready replacement for the hook.
