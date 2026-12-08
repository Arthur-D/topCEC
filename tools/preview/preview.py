# SPDX-License-Identifier: GPL-3.0-or-later
"""Launch the real QML against the isolated preview backend."""
import argparse
import configparser
import json
import os
from pathlib import Path
import re
import sys

from PySide6.QtCore import QEventLoop, QMetaObject, QObject, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
from PySide6.QtQuick import QQuickWindow
from shiboken6 import delete


SECTIONS = ("overview", "display", "standby", "input", "diagnostics")
URL_SCHEMES = ("http", "https", "file")
THEMES = {"light": "BreezeLight", "dark": "BreezeDark"}


def prepare_theme(theme, run_dir):
    """Configure KDE before constructing QGuiApplication; never write host settings."""
    if theme == "system":
        return
    scheme = Path("/usr/share/color-schemes") / f"{THEMES[theme]}.colors"
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    if not config.read(scheme):
        raise RuntimeError(f"KDE color scheme is unavailable: {scheme}")
    config["General"]["ColorScheme"] = THEMES[theme]
    with (run_dir / "config" / "kdeglobals").open("w") as stream:
        config.write(stream, space_around_delimiters=False)
    os.environ["XDG_CONFIG_DIRS"] = "/etc/xdg"
    os.environ["KDE_COLOR_SCHEME_PATH"] = str(scheme)


def verify_theme(engine, theme, window):
    """Read actual Kirigami roles, not just the requested name or Qt colorScheme hint."""
    actual = {}
    card = window.findChild(QObject, "inputFormCard")
    for color_set, target in (("window", window), ("card", card)):
        if target is None:
            raise RuntimeError(f"Cannot find production {color_set} theme target.")
        for role, name in (("backgroundColor", "Background"), ("textColor", "Text")):
            expression = QQmlExpression(
                engine.contextForObject(window), target, f"Kirigami.Theme.{role}")
            color, _ = expression.evaluate()
            if expression.hasError() or not isinstance(color, QColor) or not color.isValid():
                raise RuntimeError(f"Cannot read production {color_set} {role}: "
                                   f"{expression.error().toString()}")
            actual[color_set + name] = color.name()
    if theme != "system":
        config = configparser.ConfigParser(interpolation=None)
        scheme = Path("/usr/share/color-schemes") / f"{THEMES[theme]}.colors"
        if not config.read(scheme):
            raise RuntimeError(f"KDE color scheme is unavailable: {scheme}")
        for role, key in (("Background", "BackgroundNormal"), ("Text", "ForegroundNormal")):
            rgb = [int(value) for value in config["Colors:Window"][key].split(",")]
            expected = QColor(*rgb).name()
            name = "window" + role
            if actual[name] != expected:
                raise RuntimeError(
                    f"Requested {theme} theme was not applied: {name}={actual[name]}, expected {expected}")
        if actual["cardBackground"] != actual["windowBackground"] or actual["cardText"] != actual["windowText"]:
            raise RuntimeError("The production form card did not inherit the requested Kirigami theme.")
    return {"requested": theme, "scheme": THEMES.get(theme, "system"), "roles": actual}


def verify_isolation(run_dir, headless=False):
    info = configparser.ConfigParser(interpolation=None)
    if not info.read("/.flatpak-info") or info.get("Application", "name", fallback="") != "net.local.topcec":
        raise RuntimeError("Preview must run in the installed topCEC Flatpak.")
    if not info.getboolean("Instance", "sandbox", fallback=False):
        raise RuntimeError("Flatpak permission reset is required.")
    sockets = info.get("Context", "sockets", fallback="").split(";")
    if "session-bus" in sockets or "system-bus" in sockets:
        raise RuntimeError("Direct D-Bus sockets are forbidden.")
    if headless and ({"wayland", "x11", "fallback-x11"} & set(sockets)):
        raise RuntimeError("Headless preview must not have display sockets.")
    session_policy = dict(info.items("Session Bus Policy")) if info.has_section("Session Bus Policy") else {}
    expected_policy = ({"org.freedesktop.portal.desktop": "talk"}
                       if os.environ.get("TOPCEC_PREVIEW_THEME", "system") == "system" else {})
    if session_policy != expected_policy:
        raise RuntimeError(f"Unexpected session bus policy: {session_policy}")
    if info.has_section("System Bus Policy") and info.items("System Bus Policy"):
        raise RuntimeError("System bus policy must be empty.")
    if not info.getboolean("Instance", "session-bus-proxy", fallback=False):
        raise RuntimeError("The session bus must be proxied.")
    for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
                "XDG_STATE_HOME", "PYTHONUSERBASE"):
        value = os.environ.get(key)
        if not value or not Path(value).resolve().is_relative_to(run_dir):
            raise RuntimeError(f"{key} must be inside the preview run directory.")
    if Path("/var/data").exists():
        raise RuntimeError("Persistent Flatpak application data must not be mounted.")
    if headless and (os.environ.get("QT_QPA_PLATFORM") != "offscreen"
                     or os.environ.get("QT_QUICK_BACKEND") != "software"
                     or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise RuntimeError("Headless preview requires the offscreen software platform without a desktop display.")


class PreviewAutomation:
    """Drive the isolated QML window without desktop input."""

    def __init__(self, engine, window, backend):
        self.engine, self.window, self.backend = engine, window, backend
        self.engine.rootContext().setContextProperty("previewPage", window.findChild(QObject, "settingsPage"))

    def wait(self, milliseconds=300):
        loop = QEventLoop()
        QTimer.singleShot(milliseconds, loop.quit)
        loop.exec()

    def click(self, name):
        obj = self.window.findChild(QObject, name)
        if obj is None:
            raise RuntimeError(f"Cannot find control {name!r}")
        if not obj.property("enabled"):
            raise RuntimeError(f"Control {name!r} is disabled")
        if not QMetaObject.invokeMethod(obj, "click"):
            raise RuntimeError(f"Control {name!r} has no invokable click method")
        self.wait()

    def navigate(self, section):
        self.window.setProperty("currentSection", SECTIONS.index(section))
        self.wait()

    def resize(self, width, height):
        if width < 380 or height < 500:
            raise ValueError("The production window requires width >= 380 and height >= 500.")
        self.window.resize(width, height)
        self.wait()

    def set_scenario(self, scenario):
        self.backend.set_scenario(scenario)
        self.wait()

    def scroll(self, fraction):
        if not 0 <= fraction <= 1:
            raise ValueError("Scroll fraction must be between 0 and 1.")
        expression = QQmlExpression(
            self.engine.rootContext(), self.window,
            f"previewPage.flickable.contentY = Math.max(0, previewPage.flickable.contentHeight - previewPage.flickable.height) * {fraction}")
        expression.evaluate()
        if expression.hasError():
            raise RuntimeError(expression.error().toString())
        self.wait()

    def focus(self, name):
        target = self.window.findChild(QObject, name)
        if target is None or not target.property("enabled") or not target.property("visible"):
            raise RuntimeError(f"Cannot focus visible, enabled control {name!r}")
        self.engine.rootContext().setContextProperty("previewFocusTarget", target)
        expression = QQmlExpression(
            self.engine.rootContext(), self.window,
            "previewFocusTarget.forceActiveFocus(Qt.TabFocusReason)")
        expression.evaluate()
        self.wait()
        if expression.hasError() or not target.property("activeFocus"):
            raise RuntimeError(f"Keyboard focus was not applied to {name!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--run-dir", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--screenshots", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--section", choices=SECTIONS, default="overview")
    parser.add_argument("--theme", choices=("light", "dark", "system"), default="system",
                        help="Isolated KDE Breeze scheme, or host integration (default: system)")
    parser.add_argument("--focus", help="Give a named control keyboard focus before capture")
    parser.add_argument("--scenario", choices=("normal", "inhibitors", "unavailable", "error"), default="normal")
    parser.add_argument("--width", type=int, default=1060)
    parser.add_argument("--height", type=int, default=700)
    parser.add_argument("--capture", action="store_true", help="Capture a PNG after rendering, then exit")
    parser.add_argument("--self-test", action="store_true", help="Run preview contract and isolation tests")
    parser.add_argument("--interactive", action="store_true", help="Show a desktop window (never used by self-tests)")
    parser.add_argument("--scroll", type=float, default=0, help="Capture scroll position as a fraction from 0 to 1")
    parser.add_argument("--scale", type=float, help="Off-screen device pixel ratio (default: Qt off-screen default)")
    parser.add_argument("--font-scale", type=float, default=1.0,
                        help="Scale the application font independently of device pixel ratio")
    args = parser.parse_args()
    if args.width < 380 or args.height < 500:
        parser.error("The production window requires width >= 380 and height >= 500.")
    if args.interactive and args.self_test:
        parser.error("Self-tests must run headlessly.")
    if not args.interactive and not (args.capture or args.self_test):
        parser.error("Choose --capture, --self-test, or --interactive.")
    if not 0 <= args.scroll <= 1 or (args.scroll and not args.capture):
        parser.error("--scroll requires --capture and a fraction between 0 and 1.")
    if args.focus and not args.capture:
        parser.error("--focus requires --capture.")
    if args.scale is not None:
        if args.interactive or not 0.25 <= args.scale <= 4:
            parser.error("--scale requires headless mode and a value between 0.25 and 4.")
        os.environ["QT_SCALE_FACTOR"] = str(args.scale)
    if not 0.5 <= args.font_scale <= 3:
        parser.error("--font-scale must be between 0.5 and 3.")
    os.environ["TOPCEC_PREVIEW_THEME"] = args.theme
    try:
        verify_isolation(args.run_dir.resolve(), headless=not args.interactive)
    except RuntimeError as error:
        print(f"Preview isolation error: {error}", file=sys.stderr)
        return 1
    try:
        prepare_theme(args.theme, args.run_dir.resolve())
    except (OSError, KeyError, configparser.Error, RuntimeError) as error:
        print(f"Preview theme error: {error}", file=sys.stderr)
        return 1

    sys.path.insert(0, str(args.root / "cec-tv"))
    if args.self_test:
        import unittest
        sys.path.insert(0, str(args.root / "tests"))
        import test_preview
        result = unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromModule(test_preview))
        return 0 if result.wasSuccessful() else 1

    from fixture import FixtureBackend
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("topCEC Preview")
    if args.font_scale != 1:
        font = app.font()
        if font.pointSizeF() <= 0:
            print("Cannot scale the application font: it has no point size.", file=sys.stderr)
            return 1
        font.setPointSizeF(font.pointSizeF() * args.font_scale)
        app.setFont(font)
    backend = FixtureBackend(args.scenario)
    for scheme in URL_SCHEMES:
        QDesktopServices.setUrlHandler(scheme, backend, "openUrl")
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("topcec", backend)
    engine.load(QUrl.fromLocalFile(str(args.root / "cec-tv" / "topcec.qml")))
    if not engine.rootObjects() or not isinstance(engine.rootObjects()[0], QQuickWindow):
        print("Failed to load the production QML window.", file=sys.stderr)
        return 1
    window = engine.rootObjects()[0]
    window.setTitle(f"topCEC Preview — {args.scenario}")
    window.setProperty("currentSection", SECTIONS.index(args.section))
    window.resize(args.width, args.height)
    automation = PreviewAutomation(engine, window, backend)
    frames = [0]
    window.frameSwapped.connect(lambda: frames.__setitem__(0, frames[0] + 1))
    window.show()

    if args.capture:
        def capture():
            if not window.isExposed() or not frames[0]:
                print("Screenshot failed: window not exposed or no frames rendered.", file=sys.stderr)
                app.exit(1)
                return
            if (window.width(), window.height()) != (args.width, args.height):
                print(f"Screenshot failed: compositor resized window to {window.width()}x{window.height()}; "
                      "choose dimensions that fit the screen.", file=sys.stderr)
                app.exit(1)
                return
            automation.scroll(args.scroll)
            try:
                if args.focus:
                    automation.focus(args.focus)
                theme = verify_theme(engine, args.theme, window)
            except RuntimeError as error:
                print(f"Screenshot rejected: {error}", file=sys.stderr)
                QTimer.singleShot(0, lambda: app.exit(1))
                return
            image = window.grabWindow()
            suffix = f"-scroll{args.scroll:g}" if args.scroll else ""
            suffix += f"-scale{args.scale:g}" if args.scale is not None else ""
            suffix += f"-font{args.font_scale:g}x" if args.font_scale != 1 else ""
            suffix += "-windowed" if args.interactive else ""
            suffix += f"-theme-{args.theme}"
            suffix += "-focus-" + re.sub(r"[^A-Za-z0-9_.-]", "_", args.focus) if args.focus else ""
            path = args.screenshots / f"{args.scenario}-{args.section}-{args.width}x{args.height}{suffix}.png"
            if image.isNull() or not image.save(str(path)):
                print(f"Screenshot failed: cannot save {path}", file=sys.stderr)
                app.exit(1)
                return
            theme.update(section=args.section, scenario=args.scenario, scroll=args.scroll,
                         focus=args.focus, platform=app.platformName(),
                         logicalSize=[window.width(), window.height()],
                         imageSize=[image.width(), image.height()])
            path.with_suffix(".json").write_text(json.dumps(theme, indent=2) + "\n")
            print(f"Verified theme: {json.dumps(theme)}", flush=True)
            print(f"Screenshot: {path}", flush=True)
            print(f"Window: {window.width()}x{window.height()} logical; image: {image.width()}x{image.height()} pixels", flush=True)
            app.quit()

        QTimer.singleShot(2000, capture)
        QTimer.singleShot(12000, lambda: app.exit(1))

    result = app.exec()
    delete(engine)
    for scheme in URL_SCHEMES:
        QDesktopServices.unsetUrlHandler(scheme)
    return result


if __name__ == "__main__":
    sys.exit(main())
