# topCEC

topCEC uses HDMI-CEC to put one TV on standby after inactivity and wake it when
you return. It runs in a KDE Plasma 6 Wayland session on Linux. You can choose
which displays, input devices and apps keep the TV awake.

## Install and configure

The **host service** runs outside any sandbox and handles hardware, Plasma
activity and settings. Use the user installer or the Fedora 44 RPM for the host.
The optional Flatpak is a GUI for that service.

On the desktop host, make sure you have a CEC adapter supported by libCEC and a
TV with HDMI-CEC enabled. The host needs systemd user services, session D-Bus,
Python 3 with dbus-python, PyGObject, evdev and pyatspi, and the commands
`cec-client`, Qt 6 `qdbus` (for example, `qdbus-qt6` on Fedora),
`/usr/bin/kreadconfig6`, `kscreen-doctor` and `gdbus`. The native GUI also needs PySide6,
Kirigami and Kirigami Addons (FormCard), and Qt Quick Controls and Layouts.

For a user installation, unpack the source from [GitHub Releases](https://github.com/Arthur-D/topCEC/releases)
or clone the repository. From the source root:

```sh
bash packaging/install-user.sh
systemctl --user enable --now topcec.service
~/.local/bin/topcec-gui
```

For Fedora 44, download both binary RPMs, install them together with
`sudo dnf install ./topcec-*.noarch.rpm`, then run
`systemctl --user daemon-reload`, enable the service as above and open
`topcec-gui`. Remove a previous user installation before switching to the RPM.

On first start, the host accepts settings with CEC off. In **Display**, select
the TV output and CEC adapter to enable it. If discovery misses your hardware,
enter its output name or path manually. In **Input**, choose any devices to
monitor; prefer stable `/dev/input/by-id/` or `/dev/input/by-path/` paths.
An empty input list is valid. In **Standby**, choose the timeout and displays
where mouse movement and app activity should count. Mouse movement within a
selected display keeps the TV awake. To wake the TV by mouse, move the pointer
from another display into a selected display.
The wake log includes the crossing coordinates. When the service can read
pointer devices, recent movement is correlated by their resolved input-device
identity and adds source and confidence details to the same entry.

Run the service as your desktop user. That user needs read/write access to the
CEC adapter and read access to the selected input devices. Disable any older
CEC controller that manages the same TV. After the service connects, check
**Diagnostics** and verify wake and standby from **Overview**. The simulation
buttons only preview manual GUI actions; they do not pause background standby.
At startup and after replacing the selected adapter, the host reads the TV's
current CEC power status without changing it.

You can also [build the optional Flatpak GUI](PACKAGING.md#flatpak). The build
state and OSTree repository stay outside the checkout under
`${XDG_CACHE_HOME:-$HOME/.cache}/topcec/flatpak/` (isolated per checkout).
Build the bundle with `bash packaging/build-flatpak.sh` and the commands in
that guide. Start the host first, then install and open the GUI:

```sh
flatpak install --user ./net.local.topcec.flatpak
flatpak run net.local.topcec
```

The bundle needs KDE Platform 6.11 from Flathub. The GUI can configure the host
after it connects and has no direct access to CEC or input devices. Use **Retry
Connection** after starting or updating the host. If the host is not installed,
expand **Install the host service** for setup commands. If the desktop menu
opens the native GUI instead, use `flatpak run net.local.topcec` explicitly.

For a hardware-free developer UI preview and screenshot workflow, see
[Visual preview](tools/preview/README.md), including isolated
`--theme light|dark|system` selection.

To update an existing checkout, reinstall the host files, restart the service,
build/install the user Flatpak, and launch it, run:

```sh
./packaging/update-user.sh
```

The updater requires a clean checkout. Commit or stash local changes first.
It pulls the current branch's upstream and merges diverging histories, keeping
existing commits. If Git stops for a conflict, the updater aborts its merge
before installation. Merge the upstream branch manually and rerun the updater.
If the optional native Qt Design Studio workbench is installed using its
managed `topcec-design-studio.desktop` entry, the updater also advances that
linked design worktree to the same successfully installed topCEC revision.
The design checkout must be a Git linked worktree of the main repository,
as created with `git worktree add`; independent clones are left untouched.
Close Qt Design Studio before updating. Tracked edits in the design worktree
cause its update to be skipped with instructions; no local changes are
stashed, reset or discarded. Untracked Designer project files and autosaves
are preserved, and a conflicting untracked path safely prevents the
fast-forward. Designer preferences remain in the user's normal application
data. If the optional workbench is not installed, no extra action is taken.
Use `./packaging/update-user.sh --skip-design-workbench` to skip this step.
The desktop entry is not reinstalled during updates.
It uses native
`flatpak-builder` when available, otherwise `flathub-build` from the
`org.flatpak.Builder` Flatpak, and downloads missing build dependencies from
the host user's Flathub remote. Set `TOPCEC_FLATPAK_BUILD_DIR` to an absolute
path to use a different artifact base; checkout-specific subdirectories remain
isolated. It installs the built app from the external OSTree repository through
the host's Flatpak command. From Toolbx it forwards
to the desktop host using `host-spawn`. A failed step stops the update; if the
Flatpak build fails, the host service has already been updated. After a successful
build it closes any running topCEC Flatpak and launches the installed version.
The script stays attached to the GUI until it exits.

## Standby settings

- **Displays used for activity:** Select each display where mouse and app
  activity should count. This is separate from **Display** connection
  persistence, which can be configured independently for each display.
- **Timeout:** By default, topCEC follows Plasma's AC display timeout. If it
  cannot read the setting, the fallback is five minutes. If the Plasma timeout
  is explicitly disabled, automatic standby stays disabled. You can also set
  a custom timeout or disable automatic standby in topCEC.
- **Input:** The input device toggle ignores selected devices without clearing
  the list. You can set per-device, per-axis deadzones for controllers. Mouse
  movement counts only on the displays selected in **Standby** and only when
  it can be reliably attributed to a selected pointer device. KWin continues
  to track cursor position and display crossings while pointer wakeups are
  suppressed. Excluded pointers are observed only for attribution; their
  activity neither wakes the TV nor resets the inactivity timer. If no
  pointer is selected, or if recent input is unknown or ambiguous (including
  multiple devices moving in the correlation window), the KWin activity is
  ignored. Attribution is limited to pointer events the service can read and
  correlate shortly before KWin reports cursor movement.
- **Apps:** A Plasma screen-idle request blocks TV standby by default when the
  app is on a selected display. With **Show all installed apps** unchecked,
  the list shows current screen-idle requests and identifiable open fullscreen
  windows, with or without a search. A fullscreen window is not necessarily an
  inhibition request; its **Allow standby** rule cannot exempt another app's
  request (for example Steam's). Older KWin bridges must be reloaded to report
  fullscreen windows.
  Historical requests and saved policies remain stored but are not listed
  unless active or associated with a fullscreen window; sleep-only requests
  are excluded. Check **Show all installed
  apps** to discover and configure inactive applications.
  Check **Allow standby** to save an exception
  for that app. This setting only affects topCEC. Use **Keep awake while visible**
  to keep the TV awake while an app has a window on a selected display. These
  policies are independent; keeping the TV awake takes precedence when both apply.
  PowerDevil may omit the application name. When possible, topCEC observes the
  original session-bus portal request, verifies the portal request path and
  forwarding backend, resolves that connection's PID and stable process
  metadata, and associates the backend's PowerDevil `AddInhibition` reply cookie
  with the active inhibition. Flatpak and desktop-entry IDs are preferred,
  followed by locally verified Steam App IDs and executable identity. Steam
  game names and icons are read from local library manifests, shortcuts, and
  caches; Steam and its game remain separate policy entries. Resolved
  application metadata is cached and persists without storing PIDs or D-Bus
  connection names.

  If the request began before topCEC, monitoring is unavailable, process
  metadata is incomplete, or multiple requests are ambiguous, topCEC retains
  an **Unknown application — reason** entry without requiring **Show all
  installed apps**. Its persistent fallback policy is namespaced by PowerDevil
  source, inhibition type, and exact reason. Identical fallback keys cannot be
  distinguished further, and generic policies are never silently migrated to
  a specific application. Named and resolved apps still use normal installed-
  app and KWin window identity matching. An explicit fallback exception takes
  effect live; otherwise unidentified requests retain the fail-safe default.
  Explicit application policies take precedence for reliably identified
  requests. A force policy takes precedence over fallback exceptions and the
  global unknown-status allowance. These policies never change KDE's
  inhibition requests.
  See [browser setup](PACKAGING.md#browser-media) for browser audio and video
  options. Stale or ambiguous data keeps the TV awake by default. Enable
  **Allow standby when app or browser status is unknown** to ignore only
  uncertain app, browser, or display status; confirmed blockers still apply.
  Check **Currently blocking standby** and **Diagnostics** for the reason.

Settings save automatically after a short pause. A running host applies the
changes without restarting. An offline native GUI saves for the next start.
Saved hardware paths are retained when hardware disappears; choose a replacement
or explicitly remove unlisted inputs in **Input**. A missing selected input can
prevent settings from being applied: reconnect it or remove its unlisted path.
Devices without a stable alias may appear as `/dev/input/eventN`; those numbers
can change on reconnect or restart, so check the selection before saving.
If saving fails, the draft and error remain visible without repeatedly retrying.
Correct the settings or use **Retry saving** after resolving the error.
Diagnostics also keeps a recent host event log, including status changes,
settings, monitoring recovery events, and CEC wake requests with their trigger
and confirmed TV status. Input triggers identify the device and, for axes,
movement and threshold; keyboard key codes are not recorded. Recent events are
held in memory and cleared when the host service restarts.

On rpm-ostree hosts with `rpm-ostree`, **Display** can keep each detected DRM
connector logically available while the physical display is off or briefly
disconnected. Status is readable without administrator privileges. Changes use
the standard system Polkit dialog through the host service; topCEC does not ask
for or handle your password and never reboots automatically. Manually configured
arguments are shown as enabled but remain owned outside topCEC. Disabling one
requires explicit confirmation in the GUI, followed by normal Polkit
authentication. GPU driver or hardware compatibility may vary.

## Configure without the GUI

The host reads `${XDG_CONFIG_HOME:-$HOME/.config}/topcec/config.json`; `start.py`
also accepts `--config PATH`. Create the `topcec` directory first. Replace
the example display and adapter with your actual values:

```json
{
  "schema_version": 1,
  "target_output": "HDMI-A-1",
  "cec_port": "/dev/ttyACM0",
  "cec_enabled": true,
  "devices": [],
  "mouse_outputs": ["HDMI-A-1"],
  "kde_timeout": true,
  "timeout_seconds": 300
}
```

Use `kscreen-doctor -o` to find the KWin output name. The display and adapter
have no hardware defaults. Set `kde_timeout` to `false` to use
`timeout_seconds` directly; use `null` for no custom timeout or fallback.
An empty `mouse_outputs` list selects no displays; omitted or `null` falls
back to the legacy `mouse_output`, then `target_output`. The
[configuration schema](cec-tv/configuration.py) lists the remaining keys and
defaults. Unknown keys and invalid values are rejected. Restart the service
after editing JSON by hand. Keep `cec_enabled` false to start without CEC
commands. Selecting a CEC adapter in the GUI enables CEC. A connected adapter
is only needed for TV power control; settings and suspend-blocker diagnostics
do not require one.

## Recover, update or remove

If the host reports **configuration-only** mode, settings and suspend-blocker
diagnostics remain available even without a connected CEC adapter. Check
**Diagnostics** for app blockers and equipment errors, then fix the missing or
unreadable input path in the GUI and save. If the saved paths are already
correct, choose **Diagnostics → Retry monitoring**. Neither a Flatpak device
override nor running the GUI as root fixes host device permissions.

If **Diagnostics** offers an input-group command for your device, run it from
a host terminal. On Atomic desktops such as Bazzite, use the command the GUI
provides for an `input` group defined in `/usr/lib/group`. Joining `input`
grants access to other input events, including keyboard events; ask your
administrator about a per-device permission if that is too broad. Log out
fully and back in (or reboot if the user manager persists), then retry
monitoring. If no group command is offered, check the device's ownership and
access rules.

For connection failures, check the service and its current-boot logs:

```sh
systemctl --user status topcec.service
journalctl --user -b -u topcec.service
```

Use **Copy diagnostics** for reports; logs may contain window or tab titles.
If the GUI reports an older host, update both installations. For a user
installation, rerun the installer from the updated source and then run
`systemctl --user restart topcec.service`. Updating only the Flatpak leaves
the host unchanged. See [Packaging](PACKAGING.md) for the checkout updater.

Remove a user installation with `bash packaging/uninstall-user.sh`. Remove RPM
packages with your package manager after disabling and stopping the user unit.
Remove the Flatpak with `flatpak uninstall --user net.local.topcec`. User
configuration is kept; remove optional browser extensions and overrides
separately.

topCEC is licensed under [GPL-3.0-or-later](LICENSE). See
[Packaging](PACKAGING.md) for builds and tests, and
[Provenance](PROVENANCE.md) for the source history and licensing scope.

### Application tray and login startup

Overview → Application contains **Show tray icon** (on by default) and
**Start at login** (off by default). These are GUI preferences, separate from
the host service configuration. With a system tray available, closing the
window leaves topCEC in the tray. Click the icon to show or hide the window
(a minimized window is restored). The menu offers **Show topCEC** to restore it
and **Quit topCEC** to exit. With the tray disabled or unavailable,
closing the window exits the GUI. Quitting the GUI does not stop the host service.

Login startup launches the GUI with `--background`, hiding the window only when
the tray is enabled and available. Native installations manage a user XDG
autostart entry; Flatpak requests autostart through the desktop Background
portal. The desktop may ask for permission; cancellation or denial preserves the last
confirmed autostart preference.
The Flatpak must be rebuilt with the Qt Widgets PySide module for tray support.
Developer previews simulate these preferences in memory and never create a real
tray icon or change login startup.
