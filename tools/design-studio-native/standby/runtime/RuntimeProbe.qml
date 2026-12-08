// SPDX-License-Identifier: GPL-3.0-or-later
import QtQml

QtObject {
    property Preview preview: Preview {}
    property Timer readinessTimer: Timer {
        interval: 2500
        running: true
        onTriggered: {
            if (!preview.visible || preview.width !== 1060 || preview.height !== 700) {
                console.error("Standby runtime window was not ready")
                Qt.exit(1)
                return
            }
            console.log("Standby runtime event loop is responsive")
            Qt.quit()
        }
    }
}
