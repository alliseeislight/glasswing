import QtQuick

Row {
    id: root
    spacing: 10

    component PowerButton: Item {
        id: btn
        property string icon: ""
        property string tip: ""
        property bool enabledAction: true
        signal triggered()
        width: 36
        height: 36
        visible: enabledAction
        opacity: area.containsMouse ? 0.9 : 0.35
        Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

        Rectangle {
            anchors.fill: parent
            radius: 18
            color: Qt.rgba(1, 1, 1, area.containsMouse ? 0.18 : 0.08)
            Behavior on color { ColorAnimation { duration: 150 } }
            Text {
                anchors.centerIn: parent
                text: btn.icon
                color: "white"
                font.pixelSize: 15
            }
        }

        MouseArea {
            id: area
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: btn.triggered()
        }
    }

    PowerButton {
        icon: "⏾"
        tip: "Suspend"
        enabledAction: sddm.canSuspend
        onTriggered: sddm.suspend()
    }
    PowerButton {
        icon: "↺"
        tip: "Reboot"
        enabledAction: sddm.canReboot
        onTriggered: sddm.reboot()
    }
    PowerButton {
        icon: "⏻"
        tip: "Shut Down"
        enabledAction: sddm.canPowerOff
        onTriggered: sddm.powerOff()
    }
}
