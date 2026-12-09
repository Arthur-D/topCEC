// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick

QtObject {
    id: root
    property Preview preview: Preview {}
    property var sections: ["overview", "display", "standby", "input", "diagnostics"]
    property int index: 0
    property Timer readinessTimer: Timer {
        interval: 500
        running: true
        repeat: true
        onTriggered: {
            if (!root.preview.visible || root.preview.width !== 1060 || root.preview.height !== 700
                    || root.preview.pageStatus !== Loader.Ready || !root.preview.pageItem
                    || root.preview.pageImplicitHeight <= 0) {
                console.error("Design runtime page was not ready:", root.preview.section)
                Qt.exit(1)
                return
            }
            if (root.index >= root.sections.length) {
                console.log("Design runtime pages are responsive")
                Qt.quit()
            } else {
                root.preview.section = root.sections[root.index++]
            }
        }
    }
}
