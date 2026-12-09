import QtQuick

Item {
    Loader {
        source: "NativeOverview.ui.qml"
        onStatusChanged: {
            if (status === Loader.Error) {
                console.error("Saved document failed to load")
                Qt.exit(1)
            } else if (status === Loader.Ready) {
                console.log("Saved document loaded in a fresh QML engine")
                Qt.quit()
            }
        }
    }
}
