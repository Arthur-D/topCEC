import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import org.kde.kirigamiaddons.formcard as FormCard
import "templates" as Palette

Window {
    width: 400
    height: 600

    Palette.FormCard {
        id: standaloneCard
    }

    ColumnLayout {
        anchors.fill: parent

        Palette.FormCard {
            id: layoutCard

            FormCard.FormSwitchDelegate { text: qsTr("First") }
            FormCard.FormSwitchDelegate { text: qsTr("Second") }
            FormCard.FormSwitchDelegate { text: qsTr("Third") }
            FormCard.FormSwitchDelegate { text: qsTr("Fourth") }
        }
    }

    Component.onCompleted: Qt.callLater(() => {
        if (standaloneCard.width !== 320 || standaloneCard.height < 100
                || layoutCard.height < 100 || layoutCard.height < layoutCard.implicitHeight
                || layoutCard.implicitHeight <= 100) {
            console.error("Form card sizing failed:", standaloneCard.width, standaloneCard.height,
                          layoutCard.height, layoutCard.implicitHeight)
            Qt.exit(1)
            return
        }
        console.log("Form card sizing:", standaloneCard.width, standaloneCard.height,
                    layoutCard.height, layoutCard.implicitHeight)
        Qt.quit()
    })
}
