# SPDX-License-Identifier: GPL-3.0-or-later
"""Contract and safety tests, run with launch.sh --self-test."""
import configparser
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QEventLoop, QMetaObject, QObject, QTimer, QUrl, Qt, qInstallMessageHandler
from PySide6.QtDBus import QDBusConnection, QDBusMessage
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

    def test_browser_media_blocker_keeps_inhibition_reason_separate(self):
        backend = GuiBackend(dbus_only=True)
        backend._service_data = {'blocking_apps': [
            {'app': 'Google Chrome', 'reason': 'Audio',
             'identityUnknown': False, 'locationUnknown': False},
            {'app': 'Google Chrome', 'reason': 'Video', 'mediaPlayback': True,
             'identityUnknown': False, 'locationUnknown': False},
        ]}
        self.assertEqual(backend.blockingApps[0]['mediaReason'], 'Video')
        backend._service_data['blocking_apps'].append({
            'app': 'Google Chrome', 'reason': 'Audio', 'mediaPlayback': True,
            'identityUnknown': False, 'locationUnknown': False})
        self.assertEqual(backend.blockingApps[0]['mediaReason'], 'Audio and video')
        backend._service_data['blocking_apps'] = backend._service_data['blocking_apps'][:1]
        self.assertEqual(backend.blockingApps[0]['mediaReason'], '')

        fixture = FixtureBackend("inhibitors")
        values = fixture.values()
        values['blockingApps'] = backend.blockingApps
        fixture.values = lambda: values
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", fixture)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, fixture)
            ui.navigate("standby")
            engine.rootContext().setContextProperty(
                "mediaAppList", window.findChild(QObject, "installedAppsScroll"))
            row = QQmlExpression(engine.rootContext(), window,
                                 "mediaAppList.itemAtIndex(1)").evaluate()[0]
            media = row.findChild(QObject, "appMediaReason:com.google.Chrome.desktop")
            self.assertFalse(media.property("visible"))
            backend._service_data['blocking_apps'].append({
                'app': 'Google Chrome', 'reason': 'Video', 'mediaPlayback': True,
                'identityUnknown': False, 'locationUnknown': False})
            values['blockingApps'] = backend.blockingApps
            fixture.changed.emit()
            self.app.processEvents()
            row = QQmlExpression(engine.rootContext(), window,
                                 "mediaAppList.itemAtIndex(1)").evaluate()[0]
            media = row.findChild(QObject, "appMediaReason:com.google.Chrome.desktop")
            self.assertEqual(media.property("text"), "Media blocking standby: Video")
            self.assertTrue(media.property("visible"))
        finally:
            delete(engine)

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
            choices = window.findChild(QObject, "keepDisplayChoices")
            self.assertGreater(choices.property("count"), 0)
            engine.rootContext().setContextProperty("displayChoices", choices)
            row = QQmlExpression(context, window, "displayChoices.itemAt(0)").evaluate()[0]
            status = row.findChild(QObject, "keepDisplayStatus:HDMI-A-1")
            self.assertIsNotNone(status)
            self.assertTrue(status.property("visible"))
            self.assertTrue(status.property("text"))
            card = window.findChild(QObject, "keepDisplayFormCard")
            card_background = QQmlExpression(
                context, card, "Kirigami.Theme.backgroundColor").evaluate()[0]
            self.assertGreaterEqual(contrast(status.property("color"), card_background), 4.5)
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

    def test_standby_app_filter_tracks_active_requests_with_any_search(self):
        backend = FixtureBackend("normal")
        game = {"id": "steam:1086940", "name": "Baldur's Gate 3",
                "icon": "steam", "icon_file": "/mock/bg3.png"}
        browser = {"id": "firefox.desktop", "name": "Mozilla Firefox"}
        editor = {"id": "editor.desktop", "name": "Editor",
                  "launcher_group": "editor.desktop"}
        editor_alias = {**editor, "id": "editor-menu.desktop"}
        values = backend.values()
        values.update(installedApps=[game, browser, editor, editor_alias],
                      observedApps=[game, browser, editor], activeInhibitorApps=[])
        backend.values = lambda: values
        backend.config.update(idle_inhibition_apps=[game["id"]],
                              idle_inhibition_exceptions=[browser["id"]],
                              force_inhibition_apps=[editor["id"]])
        original_config = dict(backend.config)
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            window.show()
            ui = PreviewAutomation(engine, window, backend)
            ui.navigate("standby")
            app_list = window.findChild(QObject, "installedAppsScroll")
            search = window.findChild(QObject, "appSearch")
            expression = QQmlExpression(
                engine.rootContext(), window, "JSON.stringify(appChoices())")

            def choices():
                result, _ = expression.evaluate()
                self.assertFalse(expression.hasError(), expression.error().toString())
                return json.loads(result)

            for show_all in (False, True, False):
                window.findChild(QObject, "showAllApps").setProperty("checked", show_all)
                for query in ("", "gate", "firefox", "editor-menu", "missing"):
                    search.setProperty("text", query)
                    for active in ([], [game["id"]], [browser["id"]],
                                   [editor_alias["id"]], []):
                        with self.subTest(show_all=show_all, query=query, active=active):
                            values["activeInhibitorApps"] = active
                            backend.changed.emit()
                            ui.wait(30)
                            expected = [
                                entry for entry in (game, editor, browser)
                                if (show_all or entry["id"] in active
                                    or (entry is editor and editor_alias["id"] in active))
                                and (not query or query in (
                                    entry["name"] + " " + entry["id"]
                                    + (" " + editor_alias["id"] if entry is editor else "")
                                ).lower())
                            ]
                            actual = choices()
                            self.assertEqual([entry["id"] for entry in actual],
                                             [entry["id"] for entry in expected])
                            self.assertEqual(app_list.property("count"), len(expected))
                            if actual and actual[0]["id"] == game["id"]:
                                self.assertEqual(actual[0]["icon"], game["icon"])
                                self.assertEqual(actual[0]["iconFile"], game["icon_file"])
                            if not expected:
                                message = (
                                    "No installed apps match this search." if show_all else
                                    "No fullscreen apps or current screen inhibitors match this search."
                                ) if query else (
                                    "No fullscreen apps or current screen inhibitors. "
                                    "Show all installed apps to choose one.")
                                self.assertTrue(any(
                                    label.property("visible") and label.property("text") == message
                                    for label in window.findChildren(QObject)))
            self.assertEqual(backend.config, original_config)
            self.assertIn(game["id"], window.property("retainedAppIds").toVariant())
            window.findChild(QObject, "showAllApps").setProperty("checked", False)
            search.setProperty("text", "")
            values["fullscreenApps"] = [game]
            values["activeInhibitorApps"] = []
            backend.changed.emit()
            ui.wait(30)
            self.assertEqual([entry["id"] for entry in choices()], [game["id"]])
            self.assertTrue(choices()[0]["fullscreen"])
            self.assertEqual(choices()[0]["inhibitionReason"], "")
            values["fullscreenApps"] = []
            backend.changed.emit()
            ui.wait(30)
            self.assertEqual(choices(), [])
        finally:
            delete(engine)

    def test_active_inhibitor_property_notifies_on_status_poll_start_and_end(self):
        backend = GuiBackend(dbus_only=True)
        backend._status_poll_timer.stop()
        backend._service_data = {"observed_apps": [
            {"id": "steam:1086940", "name": "Baldur's Gate 3"}],
            "active_inhibitor_apps": []}
        notifications = []
        backend.changed.connect(lambda: notifications.append(backend.activeInhibitorApps))
        meta = backend.metaObject()
        prop = meta.property(meta.indexOfProperty("activeInhibitorApps"))
        self.assertEqual(bytes(prop.notifySignal().name()), b"changed")
        for active in ([], [{"id": "steam:1086940", "name": "Baldur's Gate 3"}], []):
            reply = Mock(type=lambda: QDBusMessage.MessageType.ReplyMessage,
                         arguments=lambda: [json.dumps({"active_inhibitor_apps": active})])
            backend._status_poll_reply(backend._refresh_generation, reply)
            self.assertEqual(backend.activeInhibitorApps, [entry["id"] for entry in active])
            self.assertEqual(notifications[-1], backend.activeInhibitorApps)
            self.assertEqual(backend.observedApps[0]["id"], "steam:1086940")
        self.assertEqual(len(notifications), 3)

    def test_desktop_preferences_are_simulated_in_preview(self):
        backend = FixtureBackend("normal")
        preferences = backend.desktopPreferences
        self.assertTrue(preferences.trayEnabled)
        self.assertFalse(preferences.autostartEnabled)
        with patch("topcec_gui.QSettings") as settings, \
                patch.object(preferences, "_request_autostart") as portal:
            preferences.setTrayEnabled(False)
            preferences.setAutostartEnabled(True)
            self.assertFalse(preferences.trayEnabled)
            self.assertTrue(preferences.autostartEnabled)
            settings.assert_not_called()
            portal.assert_not_called()

    def test_native_autostart_and_preference_persistence(self):
        import tempfile
        from topcec_gui import DesktopPreferences, APP_ID
        from PySide6.QtCore import QSettings, QStandardPaths
        with tempfile.TemporaryDirectory() as temporary:
            settings = QSettings(str(Path(temporary) / "preferences.ini"),
                                 QSettings.Format.IniFormat)
            with patch("topcec_gui.QSettings", return_value=settings):
                preferences = DesktopPreferences()
                self.assertTrue(preferences.trayEnabled)
                self.assertFalse(preferences.autostartEnabled)
                preferences.setTrayEnabled(False)
            # A native install writes only to its user autostart directory.
            with patch("topcec_gui.Path.exists", return_value=False), \
                    patch.object(QStandardPaths, "writableLocation", return_value=temporary), \
                    patch("shutil.which", return_value="/opt/top CEC/bin/topcec-gui"):
                preferences.setAutostartEnabled(True)
                entry = Path(temporary) / "autostart" / (APP_ID + ".desktop")
                self.assertIn('Exec="/opt/top CEC/bin/topcec-gui" --background', entry.read_text())
                self.assertTrue(preferences.autostartEnabled)
                preferences.setAutostartEnabled(False)
                self.assertFalse(preferences.autostartEnabled)
            self.assertFalse(entry.exists())
            self.assertFalse(settings.value("trayEnabled", True, type=bool))
            self.assertFalse(settings.value("autostartEnabled", True, type=bool))

    def test_portal_request_is_typed_and_errors_leave_toggle_unchanged(self):
        from unittest.mock import Mock
        from topcec_gui import DesktopPreferences
        from PySide6.QtDBus import QDBusArgument
        preferences = DesktopPreferences(memory=True)
        bus = Mock()
        bus.baseService.return_value = ":1.42"
        watcher = Mock()
        with patch("topcec_gui.QDBusConnection.sessionBus", return_value=bus), \
                patch("topcec_gui.QDBusPendingCallWatcher", return_value=watcher):
            preferences._request_autostart(True)
        request = bus.asyncCall.call_args.args[0]
        options = request.arguments()[1]
        self.assertTrue(options["autostart"])
        self.assertIsInstance(options["commandline"], QDBusArgument)
        self.assertEqual(options["commandline"].currentSignature(), "as")
        self.assertTrue(preferences.busy)
        reply = QDBusMessage.createError("org.test.Error", "Portal unavailable")
        watcher.reply.return_value = reply
        preferences._autostart_requested(watcher)
        self.assertFalse(preferences.busy)
        self.assertFalse(preferences.autostartEnabled)
        self.assertIn("Portal unavailable", preferences.message)

    def test_tray_close_show_disable_and_quit(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        from topcec_gui import DesktopPreferences, TrayController
        tray_type = Mock()
        tray_type.isSystemTrayAvailable.return_value = True
        tray_type.ActivationReason = SimpleNamespace(Trigger=1, DoubleClick=2)
        widgets = SimpleNamespace(QSystemTrayIcon=tray_type, QMenu=Mock())
        preferences = DesktopPreferences(memory=True)
        window, app = Mock(), Mock()
        # Use the existing application as QObject parent; mock application actions.
        with patch.dict(sys.modules, {"PySide6.QtWidgets": widgets}):
            controller = TrayController(self.app, window, preferences)
            controller.app = app
            close = QEvent(QEvent.Type.Close)
            self.assertTrue(controller.eventFilter(window, close))
            self.assertFalse(close.isAccepted())
            window.hide.assert_called_once()
            window.isVisible.return_value = False
            controller.activate(1)
            window.showNormal.assert_called_once()
            window.isVisible.return_value = True
            window.windowState.return_value = Qt.WindowState.WindowNoState
            controller.activate(1)
            self.assertEqual(window.hide.call_count, 2)
            controller.activate(2)
            controller.activate(3)  # Context menu activation must not toggle.
            self.assertEqual(window.hide.call_count, 2)
            self.assertEqual(window.showNormal.call_count, 1)
            window.windowState.return_value = Qt.WindowState.WindowMinimized
            controller.activate(1)
            self.assertEqual(window.showNormal.call_count, 2)
            window.isVisible.return_value = False
            preferences.setTrayEnabled(False)
            app.setQuitOnLastWindowClosed.assert_called_with(True)
            self.assertEqual(window.showNormal.call_count, 3)
            controller.quit()
            app.quit.assert_called_once()
            preferences.setTrayEnabled(True)
            tray_type.isSystemTrayAvailable.return_value = False
            controller.update()
            app.setQuitOnLastWindowClosed.assert_called_with(True)
            # A normal event is delegated when no tray is available.
            real_window = QObject()
            controller.window = real_window
            self.assertFalse(controller.eventFilter(real_window, QEvent(QEvent.Type.Close)))

    def test_autostart_portal_denial_and_grant(self):
        from topcec_gui import DesktopPreferences
        preferences = DesktopPreferences(memory=True)
        preferences._busy = True
        preferences._autostart_response(1, {})
        self.assertFalse(preferences.busy)
        self.assertFalse(preferences.autostartEnabled)
        self.assertIn("denied", preferences.message)
        preferences._autostart_response(0, {"autostart": True})
        self.assertTrue(preferences.autostartEnabled)
        preferences._autostart_response(0, {"autostart": False})
        self.assertFalse(preferences.autostartEnabled)

    def test_desktop_controls_update_fixture(self):
        backend = FixtureBackend("normal")
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("topcec", backend)
        try:
            engine.load(QUrl.fromLocalFile(str(ROOT / "cec-tv" / "topcec.qml")))
            window = engine.rootObjects()[0]
            ui = PreviewAutomation(engine, window, backend)
            ui.navigate("overview")
            ui.click("trayEnabled")
            ui.click("autostartEnabled")
            self.assertFalse(backend.desktopPreferences.trayEnabled)
            self.assertTrue(backend.desktopPreferences.autostartEnabled)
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
            self.assertTrue(timeout.property("displayText").startswith(
                "Follow Plasma's \"Turn off screen\" timeout"))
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
