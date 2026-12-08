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
        id: nativeKirigamiHeading
        x: 120
        y: 42
        text: qsTr("Native heading")
    }

    FormCard {
        id: nativeFormCard
        x: 151
        y: 138
    }

    FormSwitchDelegate {
        id: nativeFormSwitch
        x: 57
        y: 68
        text: qsTr("Native switch")
        rotation: -1.131
    }
}
