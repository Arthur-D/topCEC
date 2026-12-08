import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.kde.kirigami
import org.kde.kirigamiaddons.formcard

Item {
    Heading {
        id: heading
        text: qsTr("Unqualified heading")
        level: 2
    }

    FormCard {
        id: card
        width: 320

        FormSwitchDelegate {
            id: formSwitch
            text: qsTr("Unqualified switch")
            checked: true
        }
    }

    NativeOverview { id: overview }

    Component.onCompleted: Qt.callLater(() => {
        if (heading.text !== qsTr("Unqualified heading") || heading.level !== 2
                || card.width !== 320 || !formSwitch.checked
                || formSwitch.text !== qsTr("Unqualified switch")
                || overview.width !== 400) {
            console.error("Unqualified native component probe failed")
            Qt.exit(1)
            return
        }
        console.log("Unqualified native components instantiated with expected properties")
        Qt.quit()
    })
}
