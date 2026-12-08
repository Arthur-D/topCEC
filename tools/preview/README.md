# Visual preview

This developer-only tool loads `cec-tv/topcec.qml` from the checkout into the
installed `net.local.topcec` Flatpak, using an in-memory QObject fixture instead
of `GuiBackend`. It does not rebuild or reinstall the application. Close and
restart the preview after each QML or fixture change.

## Requirements

- The topCEC Flatpak and its KDE runtime must already be installed on the host.
- A checkout accessible to the host is required; interactive mode also needs a
  graphical Wayland or X11 session. The preview uses the installed Qt, PySide6, Kirigami,
  Kirigami Addons and `org.kde.desktop` style. Explicit themes require the runtime's
  `BreezeLight.colors` and `BreezeDark.colors`; fonts remain environment-dependent.
- For Qt Creator running as a Flatpak, host launching with
  `flatpak-spawn --host` must already be available. The checkout and
  `~/.cache/topcec-preview` must be accessible both to Qt Creator and the host.
  The launcher detects a Flatpak caller and forwards to the host; on the host
  it invokes `flatpak` directly.

## Usage

From the checkout, in a host terminal or Qt Creator's terminal:

```sh
# Headless captures and tests are the default; no desktop window is opened.
sh tools/preview/launch.sh --capture --theme light --section standby --scenario inhibitors
sh tools/preview/launch.sh --capture --theme dark --section input --scenario error --width 900 --height 650
sh tools/preview/launch.sh --capture --theme dark --section standby --scroll 1 --scale 1.25
sh tools/preview/launch.sh --capture --theme light --section display --font-scale 2 --width 480 --height 650
sh tools/preview/launch.sh --capture --theme dark --section standby --focus considerInputDevices

# Check the fixture contract, real QML integration and sandbox.
sh tools/preview/launch.sh --self-test
sh tools/preview/launch.sh --self-test --theme light
sh tools/preview/launch.sh --self-test --theme dark

# Explicitly opt into a desktop window, or capture it for comparison.
sh tools/preview/launch.sh --interactive --section overview --scenario normal
sh tools/preview/launch.sh --interactive --capture --section overview
```

In Qt Creator, an external tool or custom executable run configuration can use
`/bin/sh` as the executable, the absolute path to `tools/preview/launch.sh`
followed by the desired options as arguments, and the checkout as working
directory. A capture exits automatically; an interactive preview remains open
until closed. Run `sh tools/preview/launch.sh --help` for options.

Sections: `overview`, `display`, `standby`, `input`, `diagnostics`.
Scenarios: `normal` (connected and monitoring), `inhibitors` (active apps),
`unavailable` (disconnected host), and `error` (input access failure). The
unavailable fixture intentionally shows the production setup screen, which
replaces the normal sections until a connection is available.

## Theme selection and evidence

`--theme light|dark|system` defaults to `system` for compatibility.
Explicit light and dark use the KDE runtime's native Breeze color schemes:
before creating the Qt application, the preview writes the complete selected
scheme (including disabled/inactive effects) into the temporary `kdeglobals`,
sets its `General/ColorScheme` and sets `KDE_COLOR_SCHEME_PATH`. Kirigami and the
KDE desktop controls consume these native settings; no preview-specific QML
color overrides or host theme-changing commands are used.

Explicit modes do not mount host `kdeglobals`, do not search host configuration
directories and deny the desktop settings portal. Each invocation has its own
configuration and can run alongside the opposite theme. Neither host theme nor
production application settings are written. `system` retains the read-only
host `kdeglobals` and settings-portal integration; off-screen platform behavior
means it is not guaranteed to reproduce every desktop theme detail.

Before saving a capture, the preview queries the **production window and form
card's actual Kirigami background/text roles**. Explicit requests must match the
selected runtime scheme's Window colors and the card must inherit those roles;
missing schemes, failed queries or mismatches reject the capture with a nonzero
exit code, rather than silently accepting a fallback. A successful capture
prints `Verified theme` and writes a matching `.json` sidecar with requested
scheme, observed roles, section, scenario, dimensions, focus and scroll position.
`system` records observed roles only; it is not evidence of an explicit light or
dark selection. An argument, environment variable or Qt color-scheme hint alone
is not sufficient evidence. If using `grabWindow()` directly in custom
automation, call `verify_theme(engine, theme, window)` before saving.

For a complete top/bottom matrix:

```sh
for theme in light dark; do
    for section in overview display standby input diagnostics; do
        for scroll in 0 1; do
            sh tools/preview/launch.sh --capture --theme "$theme" \
                --section "$section" --scroll "$scroll"
        done
    done
done
```

Open the PNGs, not just the sidecars. Also inspect `error` in Overview, Input
and Diagnostics, `inhibitors` in Standby, and `unavailable` for disabled
navigation. `--focus <objectName>` gives a visible enabled control keyboard-style
focus before capture and fails if focus cannot be applied; for example,
`considerInputDevices` in Standby. It uses no desktop input. Self-tests exercise
real Tab navigation as well as forced focus. Check text contrast, labeled
status indicators, disabled controls, focus outlines and error explanations in
both themes. Disabled controls retain native disabled roles; disabled content
is exempt from WCAG text contrast thresholds, unlike enabled explanations.

The default window is 1060 × 700 logical pixels; the production minimum is
380 × 500. In interactive mode the compositor must allow the requested size.
`--capture` waits for rendering, checks the actual window size, captures via
`QQuickWindow.grabWindow()` and prints the path and physical pixel dimensions.
Screenshots are overwritten predictably at:

```
~/.cache/topcec-preview/screenshots/<scenario>-<section>-<width>x<height>[suffix].png
```

The suffix records nonzero `--scroll`, explicit `--scale`, non-default
`--font-scale`, `--interactive`, then always `-theme-<theme>` and optional
`-focus-<objectName>` (filename-unsafe focus-name characters become underscores).
Light, dark and system captures never overwrite each other. For example:
`normal-display-1060x700-theme-dark.png`.
`--scroll` takes a fraction between 0 (top) and 1 (bottom). `--scale` sets
Qt's device pixel ratio for headless capture; use the desktop scale for a
like-for-like comparison. `--font-scale` scales the Qt application font
independently of device scale. Without an explicit device scale Qt's
off-screen platform typically uses 1×, independent of the desktop's scaling.

The path printed by the launcher is canonical and host-accessible. Open the PNG
with an image viewer or agent image-reading tool; check layout, clipping,
states, typography and visual hierarchy. Capture relevant sections and
scenarios again after changes rather than relying on source inspection alone.
Use `--scroll` to inspect below the initial viewport.

For richer automated interaction, extend `tests/test_preview.py` or use
`PreviewAutomation` from `preview.py` inside the isolated launcher: `click`
invokes an enabled named control, `navigate` selects a section, `resize`
changes logical dimensions, `scroll` sets a fractional position, `focus` focuses
an enabled visible control, and
`set_scenario` changes the in-memory fixture while preserving its existing
settings. `wait` processes events; use `window.grabWindow()` to capture.
These operations do not inject desktop input. Control names are the QML
`objectName` values. PySide6.QtTest is not installed in this runtime.

## Isolation and limitations

Each launch uses Flatpak's `--sandbox` permission reset, explicitly denies
`net.local.CecActivity`, removes direct D-Bus sockets and device access, and
allows only the desktop settings portal in `system` mode on the proxied session
bus (no permitted destinations in explicit theme modes). The
checkout's QML, preview tooling and tests are mounted read-only. HOME, XDG data,
config, cache, state and Python user data point to a fresh temporary directory
outside the checkout, removed when the launcher exits. The installed Flatpak's
persistent app-data directory is not mounted. Screenshots and their sidecars are the only
intentionally retained output. Persistent Flatpak permissions are not changed.
The host `kdeglobals` file is exposed read-only only in `system` mode.
Headless runs explicitly remove Wayland and X11 sockets, clear display
environment variables, force `QT_QPA_PLATFORM=offscreen` and
`QT_QUICK_BACKEND=software`, select the KDE platform theme, and verify isolation before constructing
the application. Qt's off-screen clipboard is process-local; it cannot reach
the desktop clipboard through a display connection. Self-tests cannot run in
interactive mode.

The fixture never instantiates the production backend: settings, input drafts,
power requests, browser setup, copy-page actions and display persistence are
simulated in memory. The existing external repository link is intercepted rather
than launched. In interactive mode standard Qt text-selection/clipboard
interactions may use the desktop clipboard. Fixtures and explicit scheme choices are deterministic, but font rendering,
screen scale and compositor behavior can differ across hosts. GPU access is
disabled by the sandbox. Headless output is not pixel-identical to a desktop:
on the tested KDE Plasma setup, fonts, colors and layout were similar at a
matching 1.25× scale with the KDE platform theme, but selected navigation was more saturated and card
shadows were absent. Native selected-navigation text and unchecked-control
outlines can have weak contrast in off-screen output; theme-role checks do not
certify every rendered pixel or native control as WCAG-compliant. At the bottom
of Standby, scrolled content can also overlap the toolbar in this runtime.
These platform/layout limitations occur in both themes and are not corrected
with production color overrides. Interactive comparison is an explicit opt-in,
not part of headless theme validation. Desktop settings and scale are not automatically
reproduced by the off-screen platform, and results can vary across hosts.
This tool does not exercise real service, hardware, clipboard integration, or
system configuration behavior; use the existing tests for those contracts.
It is a restart-based workflow, not hot reload or QML Live Preview.

When adding a QML backend property or action, update the fixture and run the
contract test. Run self-tests separately with `--theme light`, `--theme dark`
and `--theme system`: themes are initialized before Qt and require a restart.
The tests compare the production and fixture Qt metaobjects against the QML
references and exercise UI interactions, sandbox isolation, native scheme
selection, rejection of the opposite scheme and missing schemes, enabled
explanatory-text contrast (at least 4.5:1), custom focus-outline contrast (at
least 3:1), status-indicator outline contrast, and disabled roles.

Application-owned explanatory and error text uses the normal semantic text
role instead of low-contrast orange/red body text. Status remains explicit in
the wording and warning icons; diagnostic dots retain semantic status fills
with a normal-text-colored outline. Custom checkbox focus outlines use the
same high-contrast role. This does not replace native control styling.
