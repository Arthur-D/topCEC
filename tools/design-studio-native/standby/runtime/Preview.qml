// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard
import "../project" as Prototype

Kirigami.ApplicationWindow {
    id: root
    width: 1060
    height: 700
    visible: true
    title: qsTr("topCEC — Standby prototype")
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
            Kirigami.Action { text: qsTr("Overview"); icon.name: "view-dashboard" },
            Kirigami.Action { text: qsTr("Display"); icon.name: "video-display" },
            Kirigami.Action { text: qsTr("Standby"); icon.name: "preferences-system-power-management"; checked: true },
            Kirigami.Action { text: qsTr("Input"); icon.name: "input-keyboard" },
            Kirigami.Action { text: qsTr("Diagnostics"); icon.name: "utilities-log-viewer" }
        ]
    }

    pageStack.initialPage: FormCard.FormCardPage {
        objectName: "settingsPage"
        title: qsTr("Standby")
        header: Controls.ToolBar {
            contentItem: RowLayout {
                Controls.ToolButton {
                    icon.name: "application-menu"
                    text: qsTr("Show navigation")
                    display: Controls.AbstractButton.IconOnly
                    Accessible.name: text
                    onClicked: navigationDrawer.drawerOpen = !navigationDrawer.drawerOpen
                }
                Kirigami.Heading { Layout.fillWidth: true; level: 2; text: qsTr("Standby") }
                Controls.Button { text: qsTr("Copy page text"); icon.name: "edit-copy"; flat: true }
            }
        }
        Prototype.Standby {
            Layout.fillWidth: true
            Layout.maximumWidth: Kirigami.Units.gridUnit * 60 + Kirigami.Units.largeSpacing * 2
            Layout.alignment: Qt.AlignHCenter
        }
    }
}
