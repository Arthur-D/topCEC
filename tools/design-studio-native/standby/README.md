# Native topCEC design workbench

This is a separate, editable approximation of topCEC's Overview, Display,
Standby, Input and Diagnostics pages using native Kirigami and Kirigami Addons,
not a replacement for production QML. Each `project/*.ui.qml` is an individual
design surface; `mockStandbyData.js` provides static sample data for Standby.
The other pages also use static sample data. The runtime shell provides a visual context, not a full
application: search, navigation, device selection, saving, browser setup and
copy actions do not implement production behavior. Some controls and
disclosures change local visual state only. No topCEC backend or service is
used.

## Open in Qt Design Studio

Use a stable checkout of the `native-kirigami-design-studio` branch, not the
temporary Copilot worktree. From its root, in a host terminal:

```sh
sh tools/design-studio-native/launch-workbench.sh --palette
```

The workbench opens Standby initially; open `Overview.ui.qml`, `Display.ui.qml`,
`Input.ui.qml` or `Diagnostics.ui.qml` in the project for the other pages.
The printed project path is
`tools/design-studio-native/standby/project/standby.qmlproject` under that
checkout. Remove `--palette` if the experimental hook rejects a runtime update.

On explicit request, install a KDE Application Launcher entry from the stable
checkout:

```sh
sh tools/design-studio-native/install-desktop-entry.sh
```

This writes only `topcec-design-studio.desktop` under
`${XDG_DATA_HOME:-~/.local/share}/applications`; it refuses an unrecognized
existing entry and can be run again after moving the checkout. The installer
uses the checkout's `cec-tv/net.local.topcec.svg` icon and checks that it is
readable. Reinstall to update an existing managed entry's icon. It requires
`desktop-file-validate` and rejects checkout paths with unsupported
desktop-entry characters. Delete that file to uninstall. No desktop entry is
installed automatically.

The workbench uses Flatpak's per-launch sandbox reset, denies network, devices
and direct D-Bus sockets, and denies the topCEC service. It exposes the design
directory for editing and uses fresh temporary Designer settings, cache and
data. Interactive mode grants X11 access because the installed Designer uses
`xcb`; X11 clients are not isolated from other X11 clients. It does not add
persistent permissions. Headless `--self-test` grants no display socket.
The existing diagnostic launchers remain available, but do not use the
workbench's permission reset. The user confirmed the desktop-menu launch and
native Breeze styling interactively.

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

Each design surface includes the production page's `Units.largeSpacing` inset,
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
and editing on the new pages remain unverified. The earlier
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
sh "$worktree/tools/design-studio-native/launch-workbench.sh" --palette
```

In a copied page:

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
Keep the experimental worktree and its edits until reviewed. The user confirmed that Standby Heading text and ColumnLayout spacing edits
save and reopen. In the preserved saved file, the Heading reads "Idle timeout
test" and the first card's `Units.smallSpacing` binding was replaced by the
literal `16`; Designer also reformatted unrelated lines. This is a meaningful
binding change, not a change to transfer automatically. Reordering, nesting,
and palette insertion on the expanded pages have not been confirmed.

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
        sh tools/design-studio-native/standby/capture.sh "$theme" "$scroll" standby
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
overlap the toolbar. The four added pages use fixed sample states and omit production logic, error
and inhibitor variations. Overview and Diagnostics use simpler mock content
and do not exactly match production details: the power actions and monitoring
status stack vertically in the headless prototype at 1060 pixels, rather
than using the production's horizontal arrangement. Native FormCard delegate
descriptions also look different from production's custom surface components.
Display persistence checkboxes are deliberately disabled. Editing, drag-and-drop and
save/reopen of these pages have not been interactively verified.

Avoid switching diagnostic projects in a running Designer process: one earlier
switch aborted with `ExportedTypeCannotBeInserted{AboutComponent}` and a
vector bounds assertion. Its cause and reproducibility are unknown; a fresh
process opening a copy worked. Close the diagnostic process and start a fresh
one instead.

The separate unsubmitted [annotation-root](../upstream/PALETTE-ANNOTATIONS-BUG-REPORT.md)
and [alias-handling](../upstream/PALETTE-ALIASES-BUG-REPORT.md) reports and
their reproductions remain available for review. The annotation patch is a
draft, not an upstream-ready replacement for the hook.
