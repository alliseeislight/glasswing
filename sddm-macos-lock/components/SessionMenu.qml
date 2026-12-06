import QtQuick
import QtQuick.Controls

Item {
    id: root
    width: 36
    height: 36
    property int currentIndex: sessionModel.lastIndex >= 0 ? sessionModel.lastIndex : 0
    property alias hovered: mouse.containsMouse

    opacity: mouse.containsMouse || popup.visible ? 0.9 : 0.35
    Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

    Rectangle {
        anchors.fill: parent
        radius: 18
        color: Qt.rgba(1, 1, 1, mouse.containsMouse ? 0.18 : 0.08)
        Behavior on color { ColorAnimation { duration: 150 } }

        Text {
            anchors.centerIn: parent
            text: "⚙"
            color: "white"
            font.pixelSize: 15
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: popup.visible ? popup.close() : popup.open()
    }

    Popup {
        id: popup
        x: 0
        y: -implicitHeight - 8
        padding: 8
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent

        background: Rectangle {
            radius: 12
            color: Qt.rgba(0.12, 0.12, 0.14, 0.55)
            border.color: Qt.rgba(1, 1, 1, 0.18)
            border.width: 1
        }

        contentItem: Column {
            spacing: 2
            Repeater {
                model: sessionModel
                delegate: Rectangle {
                    width: 180
                    height: 30
                    radius: 8
                    color: delegateMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.16) : "transparent"
                    property bool isCurrent: index === root.currentIndex

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left
                        anchors.leftMargin: 10
                        anchors.right: parent.right
                        anchors.rightMargin: 10
                        text: (name || "") + (isCurrent ? "  ✓" : "")
                        color: "white"
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }

                    MouseArea {
                        id: delegateMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            root.currentIndex = index;
                            popup.close();
                        }
                    }
                }
            }
        }
    }
}
