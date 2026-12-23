# SPDX-License-Identifier: GPL-3.0-or-later
"""In-memory implementation of the QML-facing backend; no service or hardware access."""
from copy import deepcopy

from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot
from PySide6.QtGui import QIcon

from configuration import DEFAULT_CONFIG
from topcec_gui import DesktopPreferences, application_icon, config_from_settings, theme_application_icon


SCENARIOS = ("normal", "inhibitors", "unavailable", "error")


class FixtureBackend(QObject):
    desktopPreferences = Property(QObject, lambda self: self._desktop_preferences, constant=True)
    changed = Signal()
    appsChanged = Signal()
    equipmentChanged = Signal()
    configurationChanged = Signal()
    settingsSaved = Signal()
    settingsEnabledChanged = Signal()
    keepDisplayChanged = Signal()

    def __init__(self, scenario):
        super().__init__()
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown preview scenario: {scenario}")
        self._desktop_preferences = DesktopPreferences(self, memory=True)
        self.scenario = scenario
        self.config = deepcopy(DEFAULT_CONFIG)
        self.config.update(target_output="HDMI-A-1", cec_port="/dev/cec0",
                           cec_enabled=True, devices=["/dev/input/by-id/preview-keyboard"])
        if scenario == "inhibitors":
            self.config["firefox_audio_blocks_standby"] = True
            self.config["chromium_audio_blocks_standby"] = ["chrome"]
            self.config["chromium_video_blocks_standby"] = ["chrome"]
        self._draft = None
        self._clipboard = ""
        self._message = ""
        self._browser_message = ""
        self._power = "On"
        self._keep = {}

    def set_scenario(self, scenario):
        if scenario not in SCENARIOS:
            raise ValueError(f"Unknown preview scenario: {scenario}")
        self.scenario = scenario
        self.changed.emit()
        self.appsChanged.emit()
        self.equipmentChanged.emit()
        self.settingsEnabledChanged.emit()

    def _value(name, kind, signal=changed):
        return Property(kind, lambda self: self.values()[name], notify=signal)

    applicationIcon = Property(QIcon, lambda self: application_icon(), constant=True)
    serviceStatus = _value("serviceStatus", str)
    connectionState = _value("connectionState", str)
    connectionMessage = _value("connectionMessage", str)
    backendAvailable = _value("backendAvailable", bool)
    dbusOnly = _value("dbusOnly", bool)
    automaticIdleInhibition = _value("automaticIdleInhibition", bool)
    powerState = _value("powerState", str)
    standbyReason = _value("standbyReason", str)
    inputPermissionMessage = _value("inputPermissionMessage", str)
    inputPermissionCommand = _value("inputPermissionCommand", str)
    blockedInputPath = _value("blockedInputPath", str)
    monitoringRetryAvailable = _value("monitoringRetryAvailable", bool)
    diagnostics = _value("diagnostics", str)
    actionMessage = _value("actionMessage", str)
    settingsEnabled = _value("settingsEnabled", bool)
    configurationSource = _value("configurationSource", str)
    detectedOutputs = _value("detectedOutputs", "QVariantList")
    detectedAdapters = _value("detectedAdapters", "QVariantList")
    detectedInputs = _value("detectedInputs", "QVariantList")
    keepDisplayStates = _value("keepDisplayStates", "QVariantList")
    keepDisplayBusy = _value("keepDisplayBusy", bool)
    keepDisplayActionMessage = _value("keepDisplayActionMessage", str)
    equipmentMessage = _value("equipmentMessage", str)
    equipmentAvailabilityKnown = _value("equipmentAvailabilityKnown", bool)
    equipmentRecoveryCommands = _value("equipmentRecoveryCommands", str)
    compatibilityMessage = _value("compatibilityMessage", str)
    plasmaTimeoutLabel = _value("plasmaTimeoutLabel", str)
    firefoxPlaybackActive = _value("firefoxPlaybackActive", bool)
    firefoxAudioStatusMessage = _value("firefoxAudioStatusMessage", str)
    firefoxAccessibilityHelp = _value("firefoxAccessibilityHelp", str)
    chromiumAudioStatusMessage = _value("chromiumAudioStatusMessage", str)
    browserSetupMessage = _value("browserSetupMessage", str)
    browserSetupPath = _value("browserSetupPath", str)
    browserSetupPending = _value("browserSetupPending", bool)
    browserExtensionReports = _value("browserExtensionReports", "QVariant")
    installedApps = _value("installedApps", "QVariantList")
    observedApps = _value("observedApps", "QVariantList")
    activeInhibitorApps = _value("activeInhibitorApps", "QVariantList")
    fullscreenApps = _value("fullscreenApps", "QVariantList")
    inhibitionHistoryMessage = _value("inhibitionHistoryMessage", str)
    appDiscoveryMessage = _value("appDiscoveryMessage", str)
    blockingApps = _value("blockingApps", "QVariantList")
    eventLog = _value("eventLog", str)
    inhibitionsMessage = _value("inhibitionsMessage", str)
    standbyBlockMessage = _value("standbyBlockMessage", str)
    del _value

    def values(self):
        available = self.scenario != "unavailable"
        error = self.scenario == "error"
        inhibited = self.scenario == "inhibitors"
        apps = [
            {"id": "org.mozilla.firefox", "name": "Firefox", "icon": "firefox"},
            {"id": "org.kde.haruna", "name": "Haruna", "icon": "haruna"},
        ]
        chrome = {"id": "com.google.Chrome.desktop", "name": "Google Chrome",
                  "icon": "google-chrome", "inhibition_reason": "Playing audio"}
        game = {"id": "steam_app_553850.desktop", "name": "HELLDIVERS 2",
                "steam_id": "553850", "icon": "applications-games"}
        if inhibited:
            apps.extend([chrome, game])
        displays = [{"path": "HDMI-A-1", "label": "Living Room TV",
                     "connector": "HDMI-A-1", "aliases": []},
                    {"path": "DP-1", "label": "Desktop Monitor",
                     "connector": "DP-1", "aliases": []}]
        return {
            "serviceStatus": "configuration-only" if error else ("running" if available else "unavailable"),
            "connectionState": "connected" if available else "unavailable",
            "connectionMessage": "Connected to the host service." if available else "Host service unavailable (preview fixture).",
            "backendAvailable": available, "dbusOnly": True,
            "automaticIdleInhibition": True, "powerState": self._power if available else "unknown",
            "standbyReason": ("Automatic standby blocked: Firefox is playing audio" if inhibited
                              else "Automatic standby allowed"),
            "inputPermissionMessage": "Cannot read the selected input device (preview fixture)." if error else "",
            "inputPermissionCommand": "",
            "blockedInputPath": "/dev/input/by-id/preview-keyboard" if error else "",
            "monitoringRetryAvailable": error, "diagnostics": (
                "Preview fixture: input access denied; monitoring paused." if error
                else "Preview fixture: service connected, monitoring active." if available
                else "Preview fixture: host service unavailable."),
            "actionMessage": self._message or ("Monitoring paused: input access denied." if error else ""),
            "settingsEnabled": available, "configurationSource": "saved",
            "detectedOutputs": displays if available else [],
            "detectedAdapters": [{"path": "/dev/cec0", "label": "USB CEC adapter", "aliases": []}] if available else [],
            "detectedInputs": [{"path": "/dev/input/by-id/preview-keyboard", "label": "Wireless Keyboard",
                                "aliases": [], "axes": []},
                               {"path": "/dev/input/by-id/preview-controller", "label": "Game Controller",
                                "aliases": [], "axes": [{"code": 0, "name": "X"}]}] if available else [],
            "keepDisplayStates": [self.keepDisplayState(item["path"]) for item in displays] if available else [],
            "keepDisplayBusy": False, "keepDisplayActionMessage": "",
            "equipmentMessage": "" if available else "Equipment detection unavailable.",
            "equipmentAvailabilityKnown": available, "equipmentRecoveryCommands": "",
            "compatibilityMessage": "", "plasmaTimeoutLabel": "Follow Plasma power setting (5 minutes)",
            "firefoxPlaybackActive": inhibited, "firefoxAudioStatusMessage": "",
            "firefoxAccessibilityHelp": "", "chromiumAudioStatusMessage": "",
            "browserSetupMessage": self._browser_message, "browserSetupPath": "",
            "browserSetupPending": False, "browserExtensionReports": {},
            "installedApps": apps if available else [], "observedApps": apps if inhibited else [],
            "activeInhibitorApps": ["org.mozilla.firefox", chrome["id"]] if inhibited else [],
            "fullscreenApps": [game] if inhibited else [],
            "inhibitionHistoryMessage": "", "appDiscoveryMessage": "" if available else "Installed apps unavailable.",
            "blockingApps": [{"app": "Firefox", "reason": "Audio", "identityUnknown": False,
                              "locationUnknown": False},
                             {"app": "Google Chrome", "reason": "Audio and video",
                              "mediaReason": "Audio and video", "identityUnknown": False,
                              "locationUnknown": False}] if inhibited else [],
            "eventLog": "12:00:00  Preview monitoring started\n12:05:00  TV is on",
            "inhibitionsMessage": "" if available else "Plasma idle-inhibition status is unavailable.",
            "standbyBlockMessage": "",
        }

    @Slot(str, result="QVariant")
    def setting(self, key):
        return deepcopy(self.config.get(key))

    @Slot(result=int)
    def timeoutMinutes(self):
        return max(1, round((self.config["timeout_seconds"] or 300) / 60))

    @Slot(result=bool)
    def usesKdeTimeout(self):
        return self.config["kde_timeout"]

    @Slot(result=str)
    def deviceList(self):
        return self._draft if self._draft is not None else "\n".join(self.config["devices"])

    @Slot(str)
    def rememberInputDraft(self, devices):
        self._draft = devices

    @Slot(result=str)
    def muteLabelList(self):
        return "\n".join(self.config["mute_labels"])

    @Slot("QVariantMap")
    def applySettings(self, values):
        try:
            self.config = config_from_settings(self.config, values)
        except (ValueError, KeyError, TypeError) as error:
            self._message = f"Preview settings error: {error}"
            self.changed.emit()
            return
        self._draft = None
        self._message = "Settings saved in preview memory."
        self.changed.emit()
        self.settingsSaved.emit()

    @Slot(str, result="QVariant")
    def keepDisplayState(self, display):
        enabled = self._keep.get(display, False)
        return {"output": display, "connector": display, "state": "enabled" if enabled else "disabled",
                "active": enabled, "pending": enabled, "active_known": True,
                "pending_known": True, "mutable": True, "capability_message": "",
                "message": "Preview setting; no system changes."}

    @Slot(str, bool, bool)
    def setKeepDisplayConnected(self, display, enabled, remove_external):
        self._keep[display] = enabled
        self.keepDisplayChanged.emit()
        self.changed.emit()

    @Slot(str)
    def requestPower(self, action):
        self.simulatePower(action)

    @Slot(str)
    def simulatePower(self, action):
        if action not in ("on", "off"):
            self._message = f"Unsupported preview power action: {action}"
        else:
            self._power = ("On" if action == "on" else "Off") + " (simulated)"
            self._message = "Preview only; no hardware command sent."
        self.changed.emit()

    @Slot(str)
    def copyText(self, text):
        self._clipboard = text
        self._message = "Copied to preview memory only."
        self.changed.emit()

    @Slot(QUrl)
    def openUrl(self, url):
        self._message = "Preview only; external link was not opened."
        self.changed.emit()

    @Slot()
    def refresh(self):
        self._message = "Preview refreshed; fixture state unchanged."
        self.changed.emit()

    @Slot()
    def retryConnection(self):
        self.refresh()

    @Slot()
    def retryMonitoring(self):
        self.refresh()

    @Slot()
    def resetBrowserSetup(self):
        self._browser_message = ""
        self.changed.emit()

    @Slot(str, bool, str, bool)
    def setupBrowser(self, browser, flatpak, extension_id, grant_access):
        self._browser_message = "Preview only; browser setup was not performed."
        self.changed.emit()

    @Slot(str, str, result=QIcon)
    def policyApplicationIcon(self, source, exported_file):
        return theme_application_icon(source)
