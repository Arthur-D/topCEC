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
        RowLayout {
            Layout.fillWidth: true
            Heading { Layout.fillWidth: true; level: 3; text: qsTr("Detected input devices") }
            Controls.Label { text: qsTr("1 selected") }
        }
        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: qsTr("Choose the devices that can prevent TV standby. Input monitoring is controlled in Standby settings.")
        }
        Controls.Button { text: qsTr("Open Standby settings"); flat: true }
        FormCard {
            objectName: "prototypeThemeCard"
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                Controls.CheckBox { text: qsTr("Wireless Keyboard"); checked: true }
                Controls.CheckBox { text: qsTr("Game Controller") }
            }
        }
        Heading { level: 3; text: qsTr("Advanced input settings") }
        FormButtonDelegate {
            id: paths
            Layout.fillWidth: true
            text: qsTr("Manual device paths")
            checkable: true
            trailingLogo.direction: checked ? Qt.DownArrow : Qt.RightArrow
        }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            visible: paths.checked
            ColumnLayout {
                Layout.fillWidth: true
                Controls.Label { text: qsTr("One device path per line") }
                Controls.TextArea { Layout.fillWidth: true; Layout.preferredHeight: Units.gridUnit * 4; Accessible.name: qsTr("Input device paths (one per line)") }
                Controls.Button { text: qsTr("Copy paths"); enabled: false }
            }
        }
        FormButtonDelegate {
            id: deadzones
            Layout.fillWidth: true
            text: qsTr("Controller deadzones")
            checkable: true
            trailingLogo.direction: checked ? Qt.DownArrow : Qt.RightArrow
        }
        FormCard {
            Layout.fillWidth: true
            maximumWidth: width
            padding: Units.smallSpacing
            visible: deadzones.checked
            Controls.Label { text: qsTr("No axes detected on selected input devices."); wrapMode: Text.Wrap }
        }
    }
}
