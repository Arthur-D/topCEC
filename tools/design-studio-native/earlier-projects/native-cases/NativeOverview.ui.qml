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
            text: qsTr("Native heading")
        }

        FormCard.FormCard {
            Layout.fillWidth: true

            FormCard.FormSwitchDelegate {
                text: qsTr("Native switch")
                checked: true
            }
        }
    }
}
