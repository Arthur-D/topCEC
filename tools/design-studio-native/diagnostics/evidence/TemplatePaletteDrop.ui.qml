import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

Item {
    width: 400
    height: 240

    ColumnLayout {
        anchors.fill: parent

        Kirigami.Heading {
            text: qsTr("Test")
        }

        FormCard.FormCard {
            Layout.fillWidth: true

            FormCard.FormSwitchDelegate {
                text: qsTr("Test")
                checked: true
            }
        }
    }

    Heading {
        id: kirigamiHeading
        x: 148
        y: 64
        text: qsTr("Heading")
    }

    FormCard {
        id: formCard
        x: 67
        y: 84
        width: 320
        height: Math.max(100, implicitHeight)
        Layout.minimumHeight: 100

        FormSwitchDelegate {
            id: formSwitch
            x: 27
            y: 93
            text: qsTr("Switch")
        }
    }
}
