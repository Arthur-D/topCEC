import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

Rectangle {
    width: 600
    height: 360
    color: "white"

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16

        Controls.Button {
            text: qsTr("Standard button")
        }

        Kirigami.Heading {
            text: qsTr("Kirigami heading")
        }

        FormCard.FormSwitchDelegate {
            Layout.fillWidth: true
            text: qsTr("FormCard switch")
            checked: true
        }

        Item {
            Layout.fillHeight: true
        }
    }
}
