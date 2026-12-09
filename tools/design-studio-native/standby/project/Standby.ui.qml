// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami
import org.kde.kirigamiaddons.formcard
import "mockStandbyData.js" as Sample

Item {
    id: root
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

        Heading { level: 3; text: qsTr("Idle timeout") }
        FormCard {
            objectName: "standbyFormCard"
            Layout.fillWidth: true
            padding: Units.smallSpacing
            maximumWidth: width

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= timeoutLabel.implicitWidth + timeoutMode.implicitWidth
                        + columnSpacing ? 2 : 1
                    columnSpacing: Units.smallSpacing
                    Controls.Label {
                        id: timeoutLabel
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: qsTr("Idle timeout")
                    }
                    Controls.ComboBox {
                        id: timeoutMode
                        objectName: "timeoutMode"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Accessible.name: qsTr("Idle timeout")
                        Accessible.description: Sample.plasmaTimeoutLabel
                        model: [qsTr("Follow Plasma"), qsTr("Custom"), qsTr("Disabled")]
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: timeoutMode.currentIndex === 0
                    text: Sample.plasmaTimeoutLabel
                    wrapMode: Text.Wrap
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= durationLabel.implicitWidth + timeoutMinutes.implicitWidth
                        + durationUnits.implicitWidth + columnSpacing * 2 ? 3 : 1
                    columnSpacing: Units.smallSpacing
                    visible: timeoutMode.currentIndex === 1
                    Controls.Label {
                        id: durationLabel
                        Layout.fillWidth: true
                        text: qsTr("Put TV in standby after")
                    }
                    Controls.SpinBox {
                        id: timeoutMinutes
                        Accessible.name: qsTr("Minutes")
                        editable: true
                        from: 1
                        to: 1440
                        value: 5
                    }
                    Controls.Label { id: durationUnits; text: qsTr("minutes") }
                }
            }
        }

        Heading { level: 3; text: qsTr("Input activity") }
        FormCard {
            objectName: "standbyInputCard"
            Layout.fillWidth: true
            padding: Units.smallSpacing
            maximumWidth: width
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                Controls.CheckBox {
                    objectName: "considerInputDevices"
                    text: qsTr("Consider input devices")
                    checked: true
                }
                Controls.Label {
                    Layout.fillWidth: true
                    text: qsTr("Selected input devices can prevent standby. Mouse movement also requires a selected mouse.")
                    wrapMode: Text.Wrap
                }
                Controls.Button { text: qsTr("Choose input devices…") }
            }
        }

        Heading { level: 3; text: qsTr("Displays used for activity") }
        FormCard {
            objectName: "activityDisplaysCard"
            Layout.fillWidth: true
            padding: Units.smallSpacing
            maximumWidth: width
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                Controls.Label {
                    Layout.fillWidth: true
                    text: qsTr("Choose displays where movement from a selected mouse can prevent standby. App activity is also considered on these displays.")
                    wrapMode: Text.Wrap
                }
                Controls.CheckBox { text: Sample.primaryDisplay; checked: true }
                Controls.CheckBox { text: Sample.secondaryDisplay }
            }
        }

        Heading { level: 3; text: qsTr("Apps") }
        Heading { level: 4; text: qsTr("Can block screen standby") }
        FormCard {
            objectName: "appPolicyCard"
            Layout.fillWidth: true
            padding: Units.smallSpacing
            maximumWidth: width
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                Controls.Label {
                    Layout.fillWidth: true
                    text: qsTr("Apps can keep the TV awake when they request screen-idle inhibition. Choose exceptions below.")
                    wrapMode: Text.Wrap
                }
                FormButtonDelegate {
                    id: helpToggle
                    Layout.fillWidth: true
                    text: qsTr("How app policies work")
                    checkable: true
                    trailingLogo.direction: checked ? Qt.DownArrow : Qt.RightArrow
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: helpToggle.checked
                    text: qsTr("Allow standby exempts an app's screen-idle request. Keep awake while visible is independent and can coexist with that exception; when both apply, keeping the TV awake takes precedence. Unidentified PowerDevil requests appear by inhibition type and reason. These options control TV standby only.")
                    wrapMode: Text.Wrap
                }
                Controls.CheckBox {
                    text: qsTr("Allow standby when app or browser status is unknown")
                    Accessible.description: qsTr("By default, unknown status blocks standby as a safety precaution.")
                }
                Controls.CheckBox { text: qsTr("Show all installed apps") }
                Controls.TextField {
                    Layout.fillWidth: true
                    placeholderText: qsTr("Search apps currently requesting screen inhibition")
                    Accessible.name: placeholderText
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: content.width < Units.gridUnit * 36 ? 1 : 2
                    columnSpacing: Units.smallSpacing
                    RowLayout {
                        Layout.preferredWidth: Units.gridUnit * 12
                        Layout.maximumWidth: Units.gridUnit * 12
                        Icon {
                            Layout.preferredWidth: Units.iconSizes.medium
                            Layout.preferredHeight: Units.iconSizes.medium
                            source: "firefox"
                            fallback: "internet-web-browser"
                            Accessible.ignored: true
                        }
                        Controls.Label { Layout.fillWidth: true; text: Sample.primaryApp; font.bold: true }
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: content.width < Units.gridUnit * 24 ? 1 : 2
                        columnSpacing: Units.smallSpacing
                        Controls.CheckBox { text: qsTr("Allow standby") }
                        Controls.CheckBox { text: qsTr("Keep awake while visible") }
                    }
                    Item { visible: parent.columns === 2 }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: content.width < Units.gridUnit * 36 ? 1 : 2
                        columnSpacing: Units.smallSpacing
                        Controls.CheckBox { text: qsTr("Block standby while playing audio"); checked: true }
                        Controls.CheckBox { text: qsTr("Block standby while playing video") }
                    }
                    RowLayout {
                        Layout.preferredWidth: Units.gridUnit * 12
                        Layout.maximumWidth: Units.gridUnit * 12
                        Icon {
                            Layout.preferredWidth: Units.iconSizes.medium
                            Layout.preferredHeight: Units.iconSizes.medium
                            source: "haruna"
                            fallback: "applications-multimedia"
                            Accessible.ignored: true
                        }
                        Controls.Label { Layout.fillWidth: true; text: Sample.secondaryApp; font.bold: true }
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.width < Units.gridUnit * 24 ? 1 : 2
                        columnSpacing: Units.smallSpacing
                        Controls.CheckBox { text: qsTr("Allow standby"); checked: true }
                        Controls.CheckBox { text: qsTr("Keep awake while visible") }
                    }
                }
            }
        }

        FormButtonDelegate {
            id: browserSetup
            Layout.fillWidth: true
            text: qsTr("Set up a browser extension")
            checkable: true
            trailingLogo.direction: checked ? Qt.DownArrow : Qt.RightArrow
        }
        FormCard {
            Layout.fillWidth: true
            visible: browserSetup.checked
            padding: Units.smallSpacing
            maximumWidth: width
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Units.smallSpacing
                Controls.Label {
                    Layout.fillWidth: true
                    text: qsTr("Choose your browser and installation type. Firefox uses an optional add-on.")
                    wrapMode: Text.Wrap
                }
                Controls.Label {
                    Layout.fillWidth: true
                    text: qsTr("No TV or CEC adapter is needed to configure or test the extension. Keep CEC disabled while testing.")
                    wrapMode: Text.Wrap
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: content.width < Units.gridUnit * 36 ? 1 : 3
                    Controls.ComboBox {
                        id: browserChoice
                        Accessible.name: qsTr("Browser")
                        model: [qsTr("Firefox"), qsTr("Chromium")]
                        currentIndex: -1
                        displayText: currentIndex < 0 ? qsTr("Select browser") : currentText
                    }
                    Controls.ComboBox {
                        id: installationChoice
                        Accessible.name: qsTr("Browser installation type")
                        model: [qsTr("Flatpak"), qsTr("Native")]
                        currentIndex: -1
                        displayText: currentIndex < 0 ? qsTr("Installation type") : currentText
                    }
                    Controls.Button {
                        text: qsTr("Prepare extension")
                        enabled: browserChoice.currentIndex >= 0 && installationChoice.currentIndex >= 0
                    }
                }
            }
        }
        FormButtonDelegate {
            id: muteLabels
            Layout.fillWidth: true
            text: qsTr("Mute tab labels")
            checkable: true
            trailingLogo.direction: checked ? Qt.DownArrow : Qt.RightArrow
        }
        FormCard {
            Layout.fillWidth: true
            visible: muteLabels.checked
            padding: Units.smallSpacing
            maximumWidth: width
            ColumnLayout {
                Layout.fillWidth: true
                Controls.Label { Layout.fillWidth: true; text: qsTr("One label per line") }
                Controls.TextArea {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 56
                    Accessible.name: qsTr("Firefox mute-tab labels (one per line)")
                    selectByMouse: true
                }
            }
        }
        Heading { level: 4; text: qsTr("Currently blocking standby") }
        Controls.Label { Layout.fillWidth: true; text: Sample.blockingStatus; wrapMode: Text.Wrap }
    }
}
