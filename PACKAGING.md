# Packaging and browser setup

See the [README](README.md) for host requirements, first configuration, and
recovery. The [release audit](RELEASE-AUDIT.md) records the findings and fixes.
The first GitHub release ships source and Fedora 44 RPMs. The Flatpak and
browser extensions are optional local builds.

## RPM

On Fedora 44 with `rpm-build` and Python 3 installed, run from the source root:

```sh
bash packaging/build-rpm.sh
```

The builder stages an allowlist of project files and writes binary RPMs and a
source RPM to `dist/`. Set `TOPCEC_RPM_OUTPUT_DIR` to change the output
directory. The version and runtime requirements come from [the spec](packaging/topcec.spec).
The build and installation do not start or enable the service. Do not install
the RPM over a user installation without removing the user unit and launcher
first: they can take precedence over the system copies.

## Flatpak

From the source root, build with either a native `flatpak-builder` or installed
`org.flatpak.Builder` and the user Flathub remote:

```sh
bash packaging/build-flatpak.sh
repo="$(bash packaging/build-flatpak.sh --print-repo)"
mkdir -p dist
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
  "$repo" dist/net.local.topcec.flatpak net.local.topcec
```

The builder selects native `flatpak-builder` when available. Otherwise it uses
the `flathub-build` command from `org.flatpak.Builder`, which installs missing
dependencies into the host user's Flathub installation. That wrapper accepts
only its fixed `repo`/`builddir` layout plus appended arguments, so the builder
runs it from an external work directory. The Flatpak run keeps that work
directory and the source checkout explicitly available while removing the
wrapper's broad inherited host-filesystem override. The absolute manifest path
keeps source paths such as `packaging/flatpak/pyside.yml` relative to the
manifest, not to the external work directory.

By default, Flatpak state, `builddir`, and the generated OSTree repository live
under `${XDG_CACHE_HOME:-$HOME/.cache}/topcec/flatpak/`. A SHA-256 identifier
derived from the canonical checkout path gives each source checkout separate
directories while preserving incremental state across updates. Set
`TOPCEC_FLATPAK_BUILD_DIR` to an absolute base path to relocate that cache:

```sh
TOPCEC_FLATPAK_BUILD_DIR="$HOME/builds/topcec-flatpak" \
  bash packaging/build-flatpak.sh
```

The same override is used by `update-user.sh`. Relative paths, locations
within or containing the source checkout, and symlinked artifact directories
are rejected before the build. In particular, `--force-clean` is applied only
to the checkout-specific external `builddir`. Existing checkout-local
`repo`, `builddir`, and `.flatpak-builder` data is not deleted or migrated;
the legacy ignore rules remain for existing users.

The manifest builds pinned PySide6 against the KDE 6.11 SDK using LLVM 22.
Keep the Qt, PySide/Shiboken and SDK versions compatible when updating it.
If distributing a Flatpak binary, provide the exact topCEC source and the
matching PySide/Shiboken source archive listed in
[the bindings manifest](packaging/flatpak/pyside.yml), together with the build
manifest and applicable notices. The payload includes the license files.
After installing the bundle, verify the actual runtime imports:

```sh
flatpak run --command=python3 net.local.topcec -c 'from PySide6 import QtCore, QtDBus, QtGui, QtQml, QtQuick; print(QtCore.qVersion())'
flatpak run net.local.topcec
```

With local edits, the updater fast-forwards only and installs the resulting
working tree. Git autostash is enabled only when the index is clean. Resolve
any conflicts before retrying. Local edits are not copied to the design worktree.

For a clean Git checkout with an upstream branch, `bash packaging/update-user.sh`
pulls with merge enabled but without rebasing or autostashing
(`--no-rebase --ff --no-edit --no-autostash`), reinstalls and restarts the user
host service, then builds, installs and launches the Flatpak. A failed GUI build
can leave the host at the newer version. Run on the desktop host, or in Toolbx
with `host-spawn`. For a tagged source archive, reinstall from the new archive
instead of using the Git updater.

## Persistent display connector setting

The optional **Keep display connected when powered off** setting is a
per-connector boot configuration feature. It is independent of CEC and does
not alter EDID. `equipment.py` matches the KScreen output name to exactly one
connector under `/sys/class/drm`; missing or ambiguous mappings cannot be
configured. The output's valid DRM connector name is then managed as a
`video=<connector>:e` kernel argument.

`display_connection.py` separates connector and argument validation from the
boot-configuration backend. The initial backend supports an ostree-booted host
with `rpm-ostree`, detected from actual runtime capabilities rather than only a
distribution name. `/proc/cmdline` represents the active boot and
`rpm-ostree kargs` represents the pending configuration, so the GUI can report
**active**, **restart required**, and conflict states independently. Each source
is read without administrator privileges, and a read failure is reported as
unknown without treating the setting as disabled. Existing matching arguments
are recognized as enabled and as externally configured unless topCEC recorded
that it added them. Conflicting or duplicate connector-specific entries are
left unchanged, and unrelated arguments are never replaced.

The host monitor exposes status and mutation requests over its session D-Bus
interface. The Flatpak GUI therefore needs no host-filesystem, process-spawn,
or privileged Flatpak permissions. Mutations run in the host installation, not
in the Flatpak sandbox. The unprivileged session service invokes an absolute
executable path such as:

```text
pkexec /usr/bin/rpm-ostree kargs --append=video=HDMI-A-2:e
pkexec /usr/bin/rpm-ostree kargs --delete=video=HDMI-A-2:e
```

This uses KDE's native Polkit authentication dialog and no shell. topCEC never
requests, receives, stores, or logs an administrator password. The connector is
validated before invocation, only connector-specific append and delete
arguments are allowed, and the command runs only for an explicitly requested
change. Cancellation, authorization failure, timeout, and command failure are
reported to the GUI. No reboot is initiated.

The user JSON records desired connectors and which exact arguments topCEC
successfully added. Normal configuration changes remove only arguments marked
topCEC-owned. A manually configured exact `video=<connector>:e` argument can
be removed only after an explicit disabling request that confirms external
removal, and that request still requires Polkit authentication. Conflicting
or duplicate entries remain protected. The same host implementation is used by
source and RPM installations and by the Flatpak GUI through D-Bus. No
additional helper or custom Polkit policy is required; obsolete files from an
earlier topCEC package may remain temporarily and are not consulted. Upgrading
the RPM removes its formerly packaged helper and policy.

Configuration is idempotent and verified after every mutation. It is not applied
during normal monitoring or at every application start, and topCEC does not
reboot automatically. A forced connector can keep a physically disconnected
display logically visible, which is GPU-driver and hardware dependent. Future
boot mechanisms should implement the backend interface rather than bypass the
connector validation and ownership checks.

## Browser media

Enable **Block standby while playing audio** separately for each browser in
**Standby**. When enabled, missing or ambiguous media information can prevent
standby. **Block standby while playing video** is a separate option; turn audio
off for video-only monitoring. It detects playing HTML video, including muted
video, in any tab of the browser window. An inaccessible tab or frame makes
video status unknown and blocks standby on its display. Firefox video monitoring
requires the extension whenever a Firefox window is on a selected display; its
AT-SPI fallback detects audio only.

On the Standby app row, the screen-inhibition reason comes from the application.
Detected media that is blocking standby is shown separately; it reflects the
enabled audio and video monitoring options.

The extensions require access to sites and their frames to inspect video
elements. Browser-restricted pages and inaccessible frames cannot be inspected;
non-HTML players may not be detected. Reload existing tabs after updating so
the Chromium extension can observe closed shadow roots created by the player.
When video status or display matching is unknown, the Standby page shows the
fail-safe reason instead of reporting that no apps are blocking standby.
The extensions send active tab titles and per-tab audio and video flags locally
to topCEC so it can match playback with a KWin display. Firefox also reports the
number of playing video elements per tab when it can inspect every frame. The
extensions do not send URLs or page contents. Reload existing tabs after
installing or updating an extension.
Existing installations must accept the new site-access permissions when updating.

### Chromium canvas detection heuristic (internal)

Chromium extension 0.1.5 also treats a visible canvas within a
`video-player-container` shadow tree as playing video, for Zoom's web app.
Both canvas intrinsic dimensions and its displayed bounding rectangle must
be positive. `checkVisibility({checkVisibilityCSS: true, checkOpacity: true})`
rejects hidden or transparent canvases, including ancestor effects where
supported by Chromium. Nested open shadow trees and captured closed shadow
roots are inspected; ordinary document canvases and unrelated shadow trees
do not activate this fallback. HTML video detection remains based on
`!paused && !ended`, without size, visibility or audio requirements.

This is a presence heuristic, not evidence that canvas frames are changing.
Zoom may keep a visible canvas when every participant camera is disabled;
that possible false positive is accepted pending a real-meeting check.
Other canvas-based players without this container are not detected. Visibility
does not establish that the canvas is on-screen or unobscured. Closed roots
created before the extension hooks `attachShadow` cannot be inspected.
The heuristic runs on existing snapshot queries only: it does not sample
pixels, read canvas contents, intercept WebGL or monitor frames. Native
messaging, D-Bus, display matching and standby settings are unchanged;
muted or silent video still counts.

### Firefox

For Firefox 140 or newer, choose **Install Add-on From File…** in
`about:addons` and select the Mozilla-signed XPI, if available. Private windows
are excluded. The user installer and RPM register the native host. From source
you can register it separately with
`bash packaging/install-firefox-native-host.sh`.

The optional add-on can also be loaded temporarily from topCEC's **Standby** page:
open **Set up a browser extension**, select **Mozilla Firefox** and an
installation type, then select **Prepare extension**. In Firefox, open
`about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on**, and
select `manifest.json` from the displayed folder. Firefox removes temporary
add-ons when it closes; a Mozilla-signed XPI is required for persistent
installation. For Firefox Flatpak, native messaging also requires proxy support.

To prepare the optional add-on for distribution:

1. Run `bash packaging/build-firefox-extension.sh`.
2. Submit `dist/topcec-firefox-media.zip` to the
   [Mozilla Add-ons Developer Hub](https://addons.mozilla.org/developers/) under
   **On your own**. Explain what the native host receives and that it stays local.
3. Download the signed XPI. For temporary development testing, use
   `about:debugging#/runtime/this-firefox` and load `firefox-extension/manifest.json`.

Firefox Flatpak needs a version with native messaging proxy support (the
documented target is Firefox 157 or later), a working host proxy and permission
to talk to `org.freedesktop.NativeMessagingProxy`. In `about:config`, set
`widget.use-xdg-desktop-portal.native-messaging-proxy` to `2` (auto-detect) if
disabled, then restart Firefox.

If the extension is unavailable, topCEC can read Firefox's AT-SPI **Mute tab**
label. For a localized Firefox, set the exact label in `mute_labels` in the
host JSON. Finish any first-run Firefox welcome screens, set
`accessibility.force_disabled` to `-1` if needed, and fully restart Firefox.
If the Flatpak's AT-SPI tree is still unavailable, try
`flatpak run --env=GNOME_ACCESSIBILITY=1 org.mozilla.firefox`.
Check **Diagnostics** for detection status.

For Firefox Picture-in-Picture, topCEC uses the player's AT-SPI play/pause
state and the KWin display of its floating window. A paused player does not
block standby by itself. If playing and paused players with identical window
metadata span several displays, topCEC keeps standby blocked on displays that
could contain the playing video. Extension 0.1.5 or later lets topCEC avoid
counting a detached video again on the source tab's display when it has a
complete count.

### Chromium, Chrome, Brave, Edge and Vivaldi

Open **Set up a browser extension** in topCEC's **Standby** page, select the
browser and its installation type, then select **Prepare extension**. On the
browser's extensions page, enable Developer mode and load the displayed folder
as an unpacked extension. Copy the ID back into topCEC and select
**Register native host**. For a Flatpak browser, check the box granting access
to the browser-media D-Bus service and fully restart the browser.

No TV or CEC adapter is needed to configure or test the extension. Keep CEC
disabled while testing; the setup panel reports when it receives fresh media
snapshots from the selected browser. After loading and enabling the extension,
restart the browser to verify that reports reach the host without sending TV
commands.

For command-line setup after a user installation:

```sh
python3 ~/.local/share/topcec/packaging/setup-chromium-extension.py chromium --flatpak
```

Use `chrome`, `brave`, `edge` or `vivaldi` as appropriate and omit
`--flatpak` for a native browser. For an RPM install, the script is under
`/usr/share/topcec/packaging/`. Load the printed directory, then append
`--extension-id ID` to the same command and rerun it. With a custom
`--user-data-dir`, place the generated manifest in that directory's
`NativeMessagingHosts`. For Flatpak, run the override printed by the script
and restart the browser. It grants access to `net.local.topcec.BrowserMedia`;
the browser environment needs `python3` and `gdbus`. The topCEC uninstaller
leaves the browser extension, its Chromium registration and any override in
place.

For an extension-only source update of an already working installation, wait
until any meeting has ended, then copy the new extension files into the same
unpacked directory:

```sh
cp chromium-extension/manifest.json chromium-extension/*.js /path/to/installed/extension/
```

In `chrome://extensions`, select **Reload** on the existing topCEC card and
confirm version **0.1.5**. Reload the Zoom tab before testing another meeting
so both content scripts and the closed-shadow-root hook are refreshed.
Keep the same directory and extension ID; no native-host re-registration,
permission change, service restart or Chrome restart is needed.

## Hardware-free checks

Run from the source root with Bash; GUI and bridge tests need PySide6 and the
GUI's QML modules, including QtTest for the GUI suite. Equipment tests need
evdev. Chromium integration tests need dbus-python, PyGObject, `gdbus` and
`dbus-run-session`; Node.js can also check the extension code.

```sh
for suite in self-test cec-power cec-power-state activity-policy providers \
  firefox-media chromium-media standby-apps configuration equipment display-connection gui \
  live-settings license packaging test_cec_live.py test_kde_settings.py \
  check_fixed.py check_cec.py; do
  python3 -B tests/run.py "$suite" || exit 1
done
python3 -B tests/test_activity_bridge.py
```

The [validation history](VALIDATION.md) records older live and mocked checks.
The test runner does not replace a clean desktop install and HDMI-CEC smoke test.
