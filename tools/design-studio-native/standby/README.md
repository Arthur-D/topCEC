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
sh /home/arthur/Programs/copilot-worktrees/topCEC/native-kirigami-design-studio/tools/design-studio-native/standby/launch.sh --palette
```

The project is
`tools/design-studio-native/standby/project/standby.qmlproject`. The launcher
prints its canonical absolute path and an isolated temporary settings/data/cache
directory, then opens `Standby.ui.qml`. Edits to this project are persistent:
save them deliberately and preserve any existing edits. Open a separate copy
if experimenting with drops.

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
path for diagnosis.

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

## Runtime and checks

```sh
sh tools/design-studio-native/standby/launch.sh --runtime
sh tools/design-studio-native/standby/launch.sh --self-test
sh tools/design-studio-native/standby/launch.sh --self-test --palette
```

`--runtime` runs the prototype in an ordinary QML engine in the Designer
Flatpak, not the Designer or topCEC backend. Self-tests copy the project to
temporary state, run strict QML lint and a responsive runtime probe, and trace
an isolated headless Designer startup. The palette test also verifies that the
four Standby type annotations were indexed; indexing alone does not prove a
visible palette or valid generated QML.

Headless light/dark captures at 1060 x 700 were compared with the production
preview at the top and bottom of Standby. The prototype uses a generic window
icon and the available icon theme may render app icons differently. Headless
navigation selection, shadows and control outlines can differ on the desktop;
the scrolled content may overlap the toolbar. Interactive Designer appearance,
editing, palette insertion and saved/reopened QML for this prototype remain
to be checked.

Avoid switching diagnostic projects in a running Designer process: one earlier
switch aborted with `ExportedTypeCannotBeInserted{AboutComponent}` and a
vector bounds assertion. Its cause and reproducibility are unknown; a fresh
process opening a copy worked. Close the diagnostic process and start a fresh
one instead.

The separate unsubmitted [annotation-root](../upstream/PALETTE-ANNOTATIONS-BUG-REPORT.md)
and [alias-handling](../upstream/PALETTE-ALIASES-BUG-REPORT.md) reports and
their reproductions remain available for review. The annotation patch is a
draft, not an upstream-ready replacement for the hook.
