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
        RowLayout {
            Layout.fillWidth: true
            Heading { Layout.fillWidth: true; level: 3; text: qsTr("Monitoring status") }
            Kirigami.ContextualHelpButton {
                toolTipText: qsTr("Monitoring status shows whether the host service is connected and whether standby activity is currently being evaluated.")
            }
        }
        FormCard {
            objectName: "prototypeThemeCard"
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            GridLayout {
                Layout.fillWidth: true
                readonly property real minimumStateWidth: Theme.defaultFont.pointSize * 15
                columns: width >= minimumStateWidth * 3 + columnSpacing * 2
                         ? 3 : (width >= minimumStateWidth * 2 + columnSpacing ? 2 : 1)
                columnSpacing: Units.mediumSpacing
                ColumnLayout {
                    Layout.fillWidth: true
                    Controls.Label { text: qsTr("Host service") }
                    Controls.Label { text: qsTr("Connected"); font.bold: true }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Controls.Label { text: qsTr("Monitoring") }
                    Controls.Label { text: qsTr("Active"); font.bold: true }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Controls.Label { text: qsTr("TV power") }
                    Controls.Label { text: qsTr("On"); font.bold: true }
                }
            }
        }
        Controls.Label { text: qsTr("Automatic standby allowed") }
        RowLayout {
            Layout.fillWidth: true
            Heading { Layout.fillWidth: true; level: 3; text: qsTr("Simulate power actions") }
            Kirigami.ContextualHelpButton {
                toolTipText: qsTr("Manual power actions are simulated; no CEC command is sent. Background monitoring remains active.")
            }
        }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            ColumnLayout {
                Layout.fillWidth: true
                RowLayout {
                    Controls.Button { text: qsTr("Simulate on"); icon.name: "system-shutdown" }
                    Controls.Button { text: qsTr("Simulate standby"); icon.name: "system-suspend" }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Heading { Layout.fillWidth: true; level: 3; text: qsTr("Detected devices") }
            Controls.Button { text: qsTr("Open Display"); flat: true }
        }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            FormTextDelegate { text: qsTr("Displays"); description: qsTr("Living Room TV · HDMI-A-1\nDesktop Monitor · DP-1") }
            FormDelegateSeparator {}
            FormTextDelegate { text: qsTr("CEC adapter"); description: qsTr("USB CEC adapter · /dev/cec0") }
            FormDelegateSeparator {}
            FormButtonDelegate { text: qsTr("Input devices · 2 detected · 1 selected") }
        }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            FormButtonDelegate { text: qsTr("Host service status") }
        }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            FormButtonDelegate { text: qsTr("Recent events") }
            Controls.TextArea {
                Layout.fillWidth: true
                readOnly: true
                Accessible.name: qsTr("Recent host service events")
                text: qsTr("12:00:00  Preview monitoring started\n12:05:00  TV is on")
                font.family: "monospace"
            }
        }
    }
}
