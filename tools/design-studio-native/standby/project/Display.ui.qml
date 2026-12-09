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
        spacing: Units.smallSpacing
        Heading { level: 3; text: qsTr("TV hardware") }
        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: qsTr("Select the TV display and CEC adapter used for power control.")
        }
        FormCard {
            objectName: "prototypeThemeCard"
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= displayLabel.implicitWidth + displayChoice.implicitWidth + columnSpacing ? 2 : 1
                    columnSpacing: Units.smallSpacing
                    Controls.Label { id: displayLabel; Layout.fillWidth: true; text: qsTr("TV display") }
                    Controls.ComboBox { id: displayChoice; Layout.fillWidth: true; Accessible.name: qsTr("TV display"); model: [qsTr("Living Room TV"), qsTr("Desktop Monitor")] }
                }
                Controls.Label { text: qsTr("Detected · HDMI-A-1") }
                Controls.CheckBox { text: qsTr("Enter display name manually") }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= adapterLabel.implicitWidth + adapterChoice.implicitWidth + columnSpacing ? 2 : 1
                    columnSpacing: Units.smallSpacing
                    Controls.Label { id: adapterLabel; Layout.fillWidth: true; text: qsTr("CEC adapter") }
                    Controls.ComboBox { id: adapterChoice; Layout.fillWidth: true; Accessible.name: qsTr("CEC adapter"); model: [qsTr("USB CEC adapter")] }
                }
                Controls.Label { text: qsTr("Detected · /dev/cec0") }
                Controls.CheckBox { text: qsTr("Enter adapter path manually") }
            }
        }
        Heading { level: 3; text: qsTr("Display connection persistence") }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: qsTr("Choose which displays stay available to the operating system when powered off or temporarily disconnected. This can prevent display topology changes and interruptions to screen capture.")
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: qsTr("A physically disconnected display may remain logically available. Compatibility depends on the GPU driver and display hardware. Changes take effect after a restart when indicated.")
                }
                FormDelegateSeparator { Layout.fillWidth: true }
                Heading { level: 4; text: qsTr("Living Room TV") }
                Controls.CheckBox { text: qsTr("Keep display connected when powered off"); enabled: false }
                Controls.Label { text: qsTr("Disabled: Preview setting; no system changes.") }
                FormDelegateSeparator { Layout.fillWidth: true }
                Heading { level: 4; text: qsTr("Desktop Monitor") }
                Controls.CheckBox { text: qsTr("Keep display connected when powered off"); enabled: false }
                Controls.Label { text: qsTr("Disabled: Preview setting; no system changes.") }
            }
        }
    }
}
