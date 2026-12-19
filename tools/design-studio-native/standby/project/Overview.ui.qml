// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami
import org.kde.kirigamiaddons.formcard

Item {
    width: 900
    height: implicitHeight
    implicitHeight: content.implicitHeight + Units.largeSpacing * 2

    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Units.largeSpacing
        spacing: Units.mediumSpacing

        FormCard {
            objectName: "prototypeThemeCard"
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            GridLayout {
                Layout.fillWidth: true
                columns: width >= Units.gridUnit * 36 ? 2 : 1
                columnSpacing: Units.mediumSpacing
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Units.smallSpacing
                    Heading { level: 2; text: qsTr("TV power") }
                    RowLayout {
                        Controls.Label { text: qsTr("Monitoring,") }
                        Controls.Label { text: qsTr("On"); font.bold: true }
                    }
                }
                RowLayout {
                    Controls.Button { text: qsTr("Turn on"); icon.name: "system-shutdown" }
                    Controls.Button { text: qsTr("Standby"); icon.name: "system-suspend" }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Units.smallSpacing
            RowLayout {
                Layout.fillWidth: true
                Heading { Layout.fillWidth: true; level: 3; text: qsTr("Equipment and standby") }
                Kirigami.ContextualHelpButton {
                    toolTipText: qsTr("Configure the TV display and CEC adapter, and review which activity currently blocks automatic standby.")
                }
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= Units.gridUnit * 36 ? 2 : 1
                columnSpacing: Units.mediumSpacing
                rowSpacing: Units.mediumSpacing
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    spacing: Units.smallSpacing
                    Heading { level: 4; text: qsTr("Display") }
                    FormCard {
                        Layout.fillWidth: true
                        maximumWidth: width
                        padding: 0
                        FormButtonDelegate { text: qsTr("TV display"); description: qsTr("HDMI-A-1"); icon.name: "video-display" }
                        FormDelegateSeparator {}
                        FormButtonDelegate { text: qsTr("CEC adapter"); description: qsTr("/dev/cec0"); icon.name: "network-wired" }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    spacing: Units.smallSpacing
                    Heading { level: 4; text: qsTr("Standby activity") }
                    FormCard {
                        Layout.fillWidth: true
                        maximumWidth: width
                        padding: 0
                        FormButtonDelegate { text: qsTr("Automatic standby"); description: qsTr("Follow Plasma"); icon.name: "preferences-system-power-management" }
                        FormDelegateSeparator {}
                        FormButtonDelegate { text: qsTr("Configure input devices…"); description: qsTr("1 selected"); icon.name: "input-keyboard" }
                    }
                }
            }
            Heading { level: 4; text: qsTr("Standby status") }
            FormCard {
                Layout.fillWidth: true
                maximumWidth: width
                padding: 0
                FormButtonDelegate { text: qsTr("View standby details…"); description: qsTr("Automatic standby allowed"); icon.name: "preferences-system-power-management" }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Units.smallSpacing
            RowLayout {
                Layout.fillWidth: true
                Heading { Layout.fillWidth: true; level: 3; text: qsTr("Application") }
                Kirigami.ContextualHelpButton {
                    toolTipText: qsTr("Closing the window keeps topCEC in the tray when a system tray is available. Use the tray menu to quit. Start at login launches the application after login; the host service is managed separately.")
                }
            }
            FormCard {
                Layout.fillWidth: true
                maximumWidth: width
                FormCheckDelegate {
                    text: qsTr("Show tray icon")
                    checked: true
                }
                FormCheckDelegate {
                    text: qsTr("Start at login")
                }
            }
        }
    }
}
