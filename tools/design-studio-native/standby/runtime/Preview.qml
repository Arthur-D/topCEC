// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

Kirigami.ApplicationWindow {
    id: root
    width: 1060
    height: 700
    visible: true
    title: qsTr("topCEC — Design prototype")
    property string section: "standby"
    property alias pageStatus: pageLoader.status
    property alias pageItem: pageLoader.item
    property alias pageImplicitHeight: pageLoader.implicitHeight
    readonly property var sectionTitles: ({
        "overview": qsTr("Overview"),
        "display": qsTr("Display"),
        "standby": qsTr("Standby"),
        "input": qsTr("Input"),
        "diagnostics": qsTr("Diagnostics")
    })
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.None

    background: Rectangle {
        color: Kirigami.Theme.backgroundColor
    }

    globalDrawer: Kirigami.GlobalDrawer {
        id: navigationDrawer
        title: qsTr("topCEC")
        titleIcon: "preferences-system-power-management"
        modal: !root.wideScreen
        handleVisible: false
        onModalChanged: {
            if (!modal) {
                Qt.callLater(() => {
                    if (!navigationDrawer.modal)
                        navigationDrawer.drawerOpen = true
                })
            }
        }
        actions: [
            Kirigami.Action { text: qsTr("Overview"); icon.name: "view-dashboard"; checked: root.section === "overview"; onTriggered: root.section = "overview" },
            Kirigami.Action { text: qsTr("Display"); icon.name: "video-display"; checked: root.section === "display"; onTriggered: root.section = "display" },
            Kirigami.Action { text: qsTr("Standby"); icon.name: "preferences-system-power-management"; checked: root.section === "standby"; onTriggered: root.section = "standby" },
            Kirigami.Action { text: qsTr("Input"); icon.name: "input-keyboard"; checked: root.section === "input"; onTriggered: root.section = "input" },
            Kirigami.Action { text: qsTr("Diagnostics"); icon.name: "utilities-log-viewer"; checked: root.section === "diagnostics"; onTriggered: root.section = "diagnostics" }
        ]
    }

    pageStack.initialPage: FormCard.FormCardPage {
        objectName: "settingsPage"
        title: root.sectionTitles[root.section]
        header: Controls.ToolBar {
            contentItem: RowLayout {
                Controls.ToolButton {
                    icon.name: "application-menu"
                    text: qsTr("Show navigation")
                    display: Controls.AbstractButton.IconOnly
                    Accessible.name: text
                    onClicked: navigationDrawer.drawerOpen = !navigationDrawer.drawerOpen
                }
                Kirigami.Heading { Layout.fillWidth: true; level: 2; text: root.sectionTitles[root.section] }
                Controls.Button { text: qsTr("Copy page text"); icon.name: "edit-copy"; flat: true }
            }
        }
        Loader {
            id: pageLoader
            Layout.fillWidth: true
            Layout.maximumWidth: Kirigami.Units.gridUnit * 60 + Kirigami.Units.largeSpacing * 2
            Layout.alignment: Qt.AlignHCenter
            source: {
                switch (root.section) {
                case "overview": return "../project/Overview.ui.qml"
                case "display": return "../project/Display.ui.qml"
                case "standby": return "../project/Standby.ui.qml"
                case "input": return "../project/Input.ui.qml"
                case "diagnostics": return "../project/Diagnostics.ui.qml"
                default: return ""
                }
            }
            onStatusChanged: {
                if (status === Loader.Error)
                    console.error("Could not load design page:", source)
            }
        }
    }
}
