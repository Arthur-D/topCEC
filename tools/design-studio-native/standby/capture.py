# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture the native prototype using the production preview's isolation."""
import configparser
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
from PySide6.QtQuick import QQuickWindow

root, run, output, theme, scroll, section = sys.argv[1:]
sys.path.insert(0, root + "/tools/preview")
from preview import prepare_theme, verify_isolation, PreviewAutomation

os.environ["TOPCEC_PREVIEW_THEME"] = theme
verify_isolation(Path(run).resolve(), headless=True)
prepare_theme(theme, Path(run).resolve())
app = QGuiApplication(sys.argv[:1])
engine = QQmlApplicationEngine()
engine.load(QUrl.fromLocalFile(root + "/tools/design-studio-native/standby/runtime/Preview.qml"))
if not engine.rootObjects() or not isinstance(engine.rootObjects()[0], QQuickWindow):
    raise RuntimeError("Prototype window did not load")
window = engine.rootObjects()[0]
window.setProperty("section", section)
window.resize(1060, 700)
window.show()
automation = PreviewAutomation(engine, window, None)


def capture():
    try:
        automation.scroll(float(scroll))
        card = window.findChild(QObject, "standbyInputCard" if section == "standby" else "prototypeThemeCard")
        if card is None:
            raise RuntimeError("Prototype card not found")
        roles = {}
        for label, item in (("window", window), ("card", card)):
            for role, suffix in (("backgroundColor", "Background"), ("textColor", "Text")):
                expression = QQmlExpression(
                    engine.contextForObject(window), item, "Kirigami.Theme." + role)
                color, _ = expression.evaluate()
                if expression.hasError() or not isinstance(color, QColor) or not color.isValid():
                    raise RuntimeError(f"Invalid {label} {role}: {expression.error().toString()}")
                roles[label + suffix] = color.name()
        scheme = "BreezeLight" if theme == "light" else "BreezeDark"
        config = configparser.ConfigParser(interpolation=None)
        if not config.read("/usr/share/color-schemes/" + scheme + ".colors"):
            raise RuntimeError("Missing selected Breeze scheme")
        for label in ("window", "card"):
            for suffix, key in (("Background", "BackgroundNormal"), ("Text", "ForegroundNormal")):
                expected = QColor(*[int(v) for v in config["Colors:Window"][key].split(",")]).name()
                if roles[label + suffix] != expected:
                    raise RuntimeError(f"{label + suffix}={roles[label + suffix]}, expected {expected}")
        image = window.grabWindow()
        if (window.width(), window.height(), image.width(), image.height()) != (1060, 700, 1060, 700):
            raise RuntimeError("Unexpected window or image dimensions")
        if image.isNull() or not image.save(output):
            raise RuntimeError("Could not save screenshot")
        evidence = {"requested": theme, "scheme": scheme, "roles": roles, "section": section, "scroll": float(scroll),
                    "logicalSize": [window.width(), window.height()],
                    "imageSize": [image.width(), image.height()]}
        Path(output).with_suffix(".json").write_text(json.dumps(evidence, indent=2) + "\n")
        print("Verified theme:", json.dumps(evidence), flush=True)
        print("Screenshot:", output, flush=True)
        app.quit()
    except Exception as error:
        print("Capture failed:", error, file=sys.stderr, flush=True)
        app.exit(1)


QTimer.singleShot(2000, capture)
QTimer.singleShot(12000, lambda: app.exit(1))
sys.exit(app.exec())
