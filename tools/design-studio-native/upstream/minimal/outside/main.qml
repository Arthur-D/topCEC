import QtQuick
import QtQuick.Window
import Example.Native as Example

Window {
    width: 400
    height: 200
    visible: true
    Example.NativeHeading { text: qsTr("External module") }
}
