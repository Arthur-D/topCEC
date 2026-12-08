# SPDX-License-Identifier: GPL-3.0-or-later
"""Contract and safety tests, run with launch.sh --self-test."""
import configparser
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QEventLoop, QMetaObject, QObject, QTimer, QUrl, Qt, qInstallMessageHandler
from PySide6.QtDBus import QDBusConnection
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
from shiboken6 import delete

from fixture import FixtureBackend, SCENARIOS
from preview import PreviewAutomation, SECTIONS, THEMES, prepare_theme, verify_isolation, verify_theme
from topcec_gui import GuiBackend


ROOT = Path(__file__).resolve().parents[1]


def contrast(foreground, background):
    def luminance(color):
        rgb = QColor(color).getRgbF()[:3]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
                  for value in rgb]
        return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
    high, low = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = Path(os.environ["HOME"]).resolve().parent
        verify_isolation(run, headless=True)
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        if cls.app.platformName() != "offscreen":
            raise RuntimeError("Preview tests require the offscreen Qt platform.")

    def test_selected_theme_is_isolated_and_system_is_read_only(self):
        theme = os.environ["TOPCEC_PREVIEW_THEME"]
        run = Path(os.environ["HOME"]).resolve().parent
        local_config = run / "config" / "kdeglobals"
        before = local_config.read_bytes() if local_config.exists() else None
        with patch.dict(os.environ):
            prepare_theme("system", run)
        self.assertEqual(local_config.read_bytes() if local_config.exists() else None, before)
        if theme == "system":
            self.assertNotIn("KDE_COLOR_SCHEME_PATH", os.environ)
            return
        self.assertEqual(os.environ["XDG_CONFIG_DIRS"], "/etc/xdg")
        self.assertEqual(os.environ["KDE_COLOR_SCHEME_PATH"],
                         f"/usr/share/color-schemes/{THEMES[theme]}.colors")
        config = configparser.ConfigParser(interpolation=None)
        config.read(local_config)
        self.assertEqual(config["General"]["ColorScheme"], THEMES[theme])
        info = configparser.ConfigParser(interpolation=None)
        info.read("/.flatpak-info")
        self.assertNotIn("xdg-config/kdeglobals:ro", info.get("Context", "filesystems"))
        with patch("preview.configparser.ConfigParser.read", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "scheme is unavailable"):
                prepare_theme(theme, run)
        self.assertEqual(local_config.read_bytes(), before)

    def test_theme_verification_rejects_opposite_scheme(self):
        theme = os.environ["TOPCEC_PREVIEW_THEME"]
        backend = FixtureBackend("normal")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            for section in SECTIONS:
                ui.navigate(section)
                roles = verify_theme(engine, theme, window)["roles"]
                self.assertGreaterEqual(contrast(roles["windowText"], roles["windowBackground"]), 4.5)
            if theme != "system":
                with self.assertRaisesRegex(RuntimeError, "was not applied"):
                    verify_theme(engine, "dark" if theme == "light" else "light", window)
                with patch("preview.configparser.ConfigParser.read", return_value=[]):
                    with self.assertRaisesRegex(RuntimeError, "scheme is unavailable"):
                        verify_theme(engine, theme, window)
        finally:
            delete(engine)

    def test_theme_sensitive_text_focus_and_disabled_controls(self):
        backend = FixtureBackend("normal")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            context = engine.contextForObject(window)
            background = QQmlExpression(context, window, "Kirigami.Theme.backgroundColor").evaluate()[0]
            ui.navigate("display")
            warning = window.findChild(QObject, "keepDisplayCompatibility")
            self.assertGreaterEqual(contrast(warning.property("color"), background), 4.5)
            ui.navigate("standby")
            ui.focus("considerInputDevices")
            ring = window.findChild(QObject, "considerInputDevices:focusRing")
            self.assertTrue(ring.property("visible"))
            border = QQmlExpression(context, ring, "border.color").evaluate()[0]
            self.assertGreaterEqual(contrast(border, background), 3)
            target = window.findChild(QObject, "considerInputDevices")
            target.setProperty("enabled", False)
            self.app.processEvents()
            label = target.findChild(QObject, "checkBoxLabel")
            disabled = QQmlExpression(context, label, "Kirigami.Theme.disabledTextColor").evaluate()[0]
            self.assertEqual(label.property("color"), disabled)
            with self.assertRaisesRegex(RuntimeError, "Cannot focus"):
                ui.focus("considerInputDevices")
            ui.set_scenario("error")
            ui.navigate("overview")
            explanation = window.findChild(QObject, "manualStandbyDisabledReason")
            self.assertTrue(explanation.property("visible"))
            self.assertGreaterEqual(contrast(explanation.property("color"), background), 4.5)
            self.assertFalse(window.findChild(QObject, "tvStandbyButton").property("enabled"))
            ui.navigate("diagnostics")
            indicators = window.findChildren(QObject, "diagnosticIndicator")
            self.assertEqual(len(indicators), 3)
            for indicator in indicators:
                outline = QQmlExpression(context, indicator, "border.color").evaluate()[0]
                self.assertGreaterEqual(contrast(outline, background), 3)
        finally:
            delete(engine)

    def test_isolation_is_enforced_by_runtime(self):
        run = Path(os.environ["HOME"]).resolve().parent
        verify_isolation(run, headless=True)
        self.assertEqual(self.app.platformName(), "offscreen")
        self.assertFalse(Path("/var/data").exists())
        self.assertFalse(Path("/dev/cec0").exists())
        self.assertTrue(os.statvfs(ROOT / "cec-tv").f_flag & os.ST_RDONLY)
        self.assertTrue(os.statvfs(ROOT / "tools/preview").f_flag & os.ST_RDONLY)
        self.assertTrue(os.statvfs(ROOT / "tests").f_flag & os.ST_RDONLY)
        bus = QDBusConnection.sessionBus()
        self.assertTrue(bus.isConnected())
        from PySide6.QtDBus import QDBusMessage
        message = QDBusMessage.createMethodCall(
            "net.local.CecActivity", "/net/local/CecActivity",
            "org.freedesktop.DBus.Peer", "Ping")
        reply = bus.call(message)
        self.assertEqual(reply.type(), QDBusMessage.MessageType.ErrorMessage)
        self.assertIn(reply.errorName(), ("org.freedesktop.DBus.Error.AccessDenied",
                                           "org.freedesktop.DBus.Error.ServiceUnknown"))
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/not-preview"}):
            with self.assertRaisesRegex(RuntimeError, "XDG_CONFIG_HOME"):
                verify_isolation(run)
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "wayland"}):
            with self.assertRaisesRegex(RuntimeError, "offscreen software"):
                verify_isolation(run, headless=True)

    def test_headless_automation_and_clipboard(self):
        backend = FixtureBackend("normal")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            ui.wait(700)
            ui.click("tvStandbyButton")
            self.assertEqual(backend.powerState, "Off (simulated)")
            ui.navigate("standby")
            self.assertEqual(window.property("currentSection"), 2)
            ui.resize(480, 650)
            self.assertEqual((window.width(), window.height()), (480, 650))
            ui.scroll(1)
            expr = QQmlExpression(engine.rootContext(), window, "previewPage.flickable.contentY")
            position, _ = expr.evaluate()
            self.assertFalse(expr.hasError())
            self.assertGreater(position, 0)
            self.assertFalse(window.grabWindow().isNull())
            ui.set_scenario("unavailable")
            self.assertFalse(backend.backendAvailable)
            self.assertTrue(window.findChild(QObject, "setupPanel").property("visible"))
            ui.set_scenario("error")
            self.assertEqual(backend.serviceStatus, "configuration-only")
            clipboard = self.app.clipboard()
            clipboard.setText("headless-only")
            self.assertEqual(clipboard.text(), "headless-only")
        finally:
            delete(engine)

    def test_qml_backend_contract_matches_production(self):
        qml = (ROOT / "cec-tv" / "topcec.qml").read_text()
        names = set(re.findall(r"\btopcec\.([A-Za-z_]\w*)", qml)) - {"service"}
        production = GuiBackend.staticMetaObject
        fixture = FixtureBackend.staticMetaObject
        for name in sorted(names):
            with self.subTest(name=name):
                prop = production.indexOfProperty(name)
                if prop >= 0:
                    replacement = fixture.indexOfProperty(name)
                    self.assertGreaterEqual(replacement, 0)
                    self.assertEqual(production.property(prop).typeName(),
                                     fixture.property(replacement).typeName())
                    continue
                methods = [production.method(i).methodSignature().data().decode()
                           for i in range(production.methodOffset(), production.methodCount())
                           if production.method(i).name().data().decode() == name]
                self.assertTrue(methods, f"{name} missing from production metaobject")
                for signature in methods:
                    self.assertGreaterEqual(fixture.indexOfMethod(signature), 0, signature)
        for signal in ("appsChanged()", "configurationChanged()", "settingsSaved()", "keepDisplayChanged()"):
            self.assertGreaterEqual(fixture.indexOfSignal(signal), 0)

    def test_actions_and_settings_stay_in_memory(self):
        backend = FixtureBackend("normal")
        backend.requestPower("off")
        backend.setupBrowser("firefox", False, "", True)
        backend.copyText("example")
        backend.setKeepDisplayConnected("HDMI-A-1", True, False)
        backend.rememberInputDraft("/dev/input/by-id/new")
        self.assertIn("simulated", backend.powerState)
        self.assertIn("Preview only", backend.browserSetupMessage)
        self.assertTrue(backend.keepDisplayState("HDMI-A-1")["pending"])
        self.assertFalse(backend.keepDisplayState("DP-1")["pending"])
        self.assertEqual(backend.deviceList(), "/dev/input/by-id/new")
        values = {
            "targetOutput": "HDMI-A-1", "adapter": "/dev/cec0",
            "timeoutMode": "custom", "timeoutMinutes": 12,
            "devices": "/dev/input/by-id/new", "muteLabels": "Mute tab",
            "axisDeadzone": 0, "rzDeadzone": 0,
        }
        backend.applySettings(values)
        self.assertEqual(backend.setting("timeout_seconds"), 720)
        self.assertEqual(backend.deviceList(), "/dev/input/by-id/new")
        fresh = FixtureBackend("normal")
        self.assertEqual(fresh.setting("timeout_seconds"), 300)
        self.assertFalse(fresh.keepDisplayState("HDMI-A-1")["pending"])
        self.assertEqual(fresh.powerState, "On")

    def test_external_link_is_intercepted(self):
        backend = FixtureBackend("unavailable")
        QDesktopServices.setUrlHandler("https", backend, "openUrl")
        try:
            self.assertTrue(QDesktopServices.openUrl(QUrl("https://example.invalid/")))
            self.assertIn("external link was not opened", backend.actionMessage)
        finally:
            QDesktopServices.unsetUrlHandler("https")

    def test_production_controls_use_fixture(self):
        backend = FixtureBackend("normal")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            loop = QEventLoop()
            QTimer.singleShot(500, loop.quit)
            loop.exec()
            button = window.findChild(QObject, "tvStandbyButton")
            self.assertTrue(button.property("enabled"), (
                f"standby button disabled: {backend.backendAvailable}, "
                f"{backend.serviceStatus}, {backend.standbyReason}, "
                f"section={window.property('currentSection')}"))
            self.assertTrue(QMetaObject.invokeMethod(button, "click"))
            self.assertEqual(backend.powerState, "Off (simulated)")
            window.setProperty("currentSection", 2)
            self.app.processEvents()
            self.assertTrue(QMetaObject.invokeMethod(window.findChild(QObject, "considerInputDevices"), "click"))
            loop = QEventLoop()
            QTimer.singleShot(500, loop.quit)
            loop.exec()
            self.assertFalse(backend.setting("consider_input_devices"))
            self.assertFalse(window.property("settingsDirty"))
        finally:
            delete(engine)

    def test_audited_state_explanations_and_independent_policies(self):
        backend = FixtureBackend("error")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            ui.navigate("diagnostics")
            explanation = window.findChild(QObject, "simulationExplanation").property("text")
            self.assertIn("Background monitoring is inactive.", explanation)
            self.assertNotIn("Background monitoring continues.", explanation)
            ui.navigate("overview")
            reason = window.findChild(QObject, "manualStandbyDisabledReason")
            self.assertTrue(reason.property("visible"))
            self.assertIn("Cannot read the selected input device", reason.property("text"))
        finally:
            delete(engine)

        backend = FixtureBackend("inhibitors")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            reason = window.findChild(QObject, "manualStandbyDisabledReason")
            self.assertIn("Firefox is playing audio", reason.property("text"))
            ui.navigate("standby")
            engine.rootContext().setContextProperty("policyRoot", window)
            policies = QQmlExpression(
                engine.rootContext(), window,
                '(policyRoot.setAppGroup(["org.mozilla.firefox"], false, false), '
                'policyRoot.setAppGroup(["org.mozilla.firefox"], true, true))')
            policies.evaluate()
            self.assertFalse(policies.hasError(), policies.error().toString())
            self.assertIn("org.mozilla.firefox",
                          window.property("idleExceptionsDraft").toVariant())
            self.assertIn("org.mozilla.firefox",
                          window.property("forceAppsDraft").toVariant())
        finally:
            delete(engine)

        backend = FixtureBackend("unavailable")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            for name in ("overviewNavigation", "equipmentNavigation", "standbyNavigation",
                         "inputNavigation", "diagnosticsNavigation"):
                with self.subTest(navigation=name):
                    self.assertFalse(window.findChild(QObject, name).property("enabled"))
            self.assertIn("become available after the host connects",
                          window.findChild(QObject, "setupExplanation").property("text"))
        finally:
            delete(engine)

    def test_responsive_layout_and_keyboard_focus_at_large_fonts(self):
        backend = FixtureBackend("normal")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        base_font = QFont(self.app.font())
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            content_width = QQmlExpression(
                engine.rootContext(), window, "previewPage.flickable.contentWidth")
            viewport_width = QQmlExpression(
                engine.rootContext(), window, "previewPage.flickable.width")
            for width, height in ((1060, 700), (480, 650)):
                ui.resize(width, height)
                for scale in (1, 1.5, 2):
                    font = QFont(base_font)
                    font.setPointSizeF(base_font.pointSizeF() * scale)
                    self.app.setFont(font)
                    for section in SECTIONS:
                        ui.navigate(section)
                        actual_content_width, _ = content_width.evaluate()
                        actual_viewport_width, _ = viewport_width.evaluate()
                        self.assertFalse(content_width.hasError(), content_width.error().toString())
                        self.assertFalse(viewport_width.hasError(), viewport_width.error().toString())
                        self.assertLessEqual(
                            actual_content_width,
                            actual_viewport_width + 1,
                            f"horizontal overflow at {width}px, {scale:g}x font, {section}")

            ui.resize(480, 650)
            ui.navigate("standby")
            timeout = window.findChild(QObject, "timeoutMode")
            self.assertEqual(timeout.property("currentText"), "Follow Plasma")
            self.assertTrue(window.findChild(QObject, "plasmaTimeoutDescription").property("visible"))
            ui.navigate("diagnostics")
            self.assertEqual(window.findChild(QObject, "monitoringStatusGrid").property("columns"), 1)
            self.assertEqual(window.findChild(QObject, "copyPageButton").property("text"), "Copy")
            ui.navigate("standby")
            target = window.findChild(QObject, "considerInputDevices")
            label = target.findChild(QObject, "checkBoxLabel")
            self.assertFalse(label.property("activeFocusOnTab"))
            engine.rootContext().setContextProperty("focusTarget", target)
            focus = QQmlExpression(engine.rootContext(), window, "focusTarget.forceActiveFocus()")
            focus.evaluate()
            self.assertFalse(focus.hasError(), focus.error().toString())
            self.app.processEvents()
            ring = window.findChild(QObject, target.objectName() + ":focusRing")
            self.assertTrue(target.property("activeFocus"))
            self.assertTrue(ring.property("visible"))

            navigation = window.findChild(QObject, "navigationButton")
            engine.rootContext().setContextProperty("focusTarget", navigation)
            focus = QQmlExpression(engine.rootContext(), window, "focusTarget.forceActiveFocus()")
            focus.evaluate()
            self.assertFalse(focus.hasError(), focus.error().toString())
            self.app.processEvents()
            found_by_tab = False
            for _ in range(40):
                self.app.sendEvent(window, QKeyEvent(QEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier))
                self.app.processEvents()
                if window.property("activeFocusItem") == target:
                    found_by_tab = True
                    break
            self.assertTrue(found_by_tab, "input checkbox is not reachable by Tab")
        finally:
            self.app.setFont(base_font)
            delete(engine)

    def test_all_scenarios_load_all_sections(self):
        warnings = []
        previous = qInstallMessageHandler(lambda mode, context, message: warnings.append(message))
        try:
            for scenario in SCENARIOS:
                with self.subTest(scenario=scenario):
                    backend = FixtureBackend(scenario)
                    engine = QQmlApplicationEngine()
                    engine.rootContext().setContextProperty("topcec", backend)
                    engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
                    self.assertEqual(len(engine.rootObjects()), 1)
                    window = engine.rootObjects()[0]
                    window.show()
                    for index, name in enumerate(SECTIONS):
                        window.setProperty("currentSection", index)
                        self.app.processEvents()
                        self.assertEqual(window.property("currentSection"), index, name)
                    delete(engine)
            errors = [message for message in warnings
                      if re.search(r"(TypeError|ReferenceError|Cannot assign|is not a function)", message)]
            self.assertEqual(errors, [])
        finally:
            qInstallMessageHandler(previous)


if __name__ == "__main__":
    unittest.main()
