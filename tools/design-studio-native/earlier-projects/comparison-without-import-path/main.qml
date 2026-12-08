import QtQuick
import QtQuick.Controls as Controls

Controls.ApplicationWindow {
    width: 600
    height: 360
    visible: true
    title: qsTr("Designer component comparison")

    DirectTypes {
        anchors.fill: parent
    }
}
