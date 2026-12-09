import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.kde.kirigami
import org.kde.kirigamiaddons.formcard
import QtQuick.Studio.Components
import QtQuick.Studio.LogicHelper

Item {
    width: 400
    height: 240

    ColumnLayout {
        anchors.fill: parent

        Heading {
            text: qsTr("Test2")
        }

        FormCard {
            Layout.fillWidth: true

            FormSwitchDelegate {
                text: qsTr("Test")
                checked: true
            }
        }
    }

    Heading {
        id: kirigamiHeading
        x: -108
        y: 198
        text: qsTr("Heading")
    }

    Heading {
        id: kirigamiHeading1
        x: -117
        y: 227
        text: qsTr("Heading")
    }

    Heading {
        id: kirigamiHeading2
        x: -127
        y: 189
        text: qsTr("Heading")
    }

    Heading {
        id: kirigamiHeading3
        x: -119
        y: 215
        text: qsTr("Heading")
    }

    Heading {
        id: kirigamiHeading4
        x: -81
        y: 219
        text: qsTr("Heading")
    }

    Heading {
        id: kirigamiHeading5
        x: -67
        y: 162
        text: qsTr("Heading")
    }

    Heading {
        id: kirigamiHeading6
        x: 104
        y: 201
        text: qsTr("Test")
    }

    FormCard {
        id: formCard
        x: -116
        y: 232
        width: 320
        height: Math.max(100, implicitHeight)
        Layout.minimumHeight: 100
    }

    FormSwitchDelegate {
        id: formSwitch
        x: -126
        y: 238
        text: qsTr("Switch")
    }

    RectangleItem {
        id: rectangle
        x: 54
        y: 19
        adjustBorderRadius: true
    }
}
