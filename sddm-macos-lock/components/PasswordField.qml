import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    width: 280
    height: 44
    opacity: 0
    visible: opacity > 0
    scale: 0.98

    property alias text: input.text
    property string placeholder: "Enter Password"
    property bool busy: false

    signal accepted(string password)
    signal textEdited()

    function reveal() {
        showAnim.start();
        input.forceActiveFocus();
    }

    function hideField() {
        hideAnim.start();
    }

    function clear() {
        input.text = "";
    }

    function shakeAndClear() {
        shakeAnim.restart();
    }

    function focusInput() {
        input.forceActiveFocus();
    }

    Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
    Behavior on scale { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

    ParallelAnimation {
        id: showAnim
        NumberAnimation { target: root; property: "opacity"; to: 1; duration: 240; easing.type: Easing.OutCubic }
        NumberAnimation { target: root; property: "scale"; to: 1.0; duration: 240; easing.type: Easing.OutCubic }
    }

    ParallelAnimation {
        id: hideAnim
        NumberAnimation { target: root; property: "opacity"; to: 0; duration: 200; easing.type: Easing.InCubic }
        NumberAnimation { target: root; property: "scale"; to: 0.98; duration: 200; easing.type: Easing.InCubic }
    }

    SequentialAnimation {
        id: shakeAnim
        NumberAnimation { target: container; property: "x"; to: -10; duration: 45; easing.type: Easing.InOutQuad }
        NumberAnimation { target: container; property: "x"; to: 10; duration: 45; easing.type: Easing.InOutQuad }
        NumberAnimation { target: container; property: "x"; to: -7; duration: 40; easing.type: Easing.InOutQuad }
        NumberAnimation { target: container; property: "x"; to: 7; duration: 40; easing.type: Easing.InOutQuad }
        NumberAnimation { target: container; property: "x"; to: 0; duration: 35; easing.type: Easing.InOutQuad }
        ScriptAction { script: input.text = "" }
    }

    Rectangle {
        id: container
        anchors.fill: parent
        radius: height / 2
        color: Qt.rgba(1, 1, 1, 0.18)
        border.color: Qt.rgba(1, 1, 1, 0.22)
        border.width: 1

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 6
            spacing: 8

            TextInput {
                id: input
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                color: "white"
                selectionColor: Qt.rgba(1, 1, 1, 0.35)
                selectedTextColor: "white"
                font.pixelSize: 15
                font.family: config.fontFamily || "Inter"
                echoMode: TextInput.Password
                passwordCharacter: "•"
                clip: true
                verticalAlignment: TextInput.AlignVCenter
                enabled: !root.busy

                Text {
                    anchors.fill: parent
                    anchors.leftMargin: 0
                    verticalAlignment: Text.AlignVCenter
                    text: root.placeholder
                    color: Qt.rgba(1, 1, 1, 0.45)
                    font: input.font
                    visible: !input.text && !input.activeFocus
                }

                Keys.onReturnPressed: submit()
                Keys.onEnterPressed: submit()
                onTextChanged: root.textEdited()

                function submit() {
                    if (input.text.length > 0 && !root.busy)
                        root.accepted(input.text);
                }
            }

            Rectangle {
                id: submitBtn
                Layout.preferredWidth: 30
                Layout.preferredHeight: 30
                Layout.alignment: Qt.AlignVCenter
                radius: 15
                color: input.text.length > 0 ? Qt.rgba(1, 1, 1, 0.28) : Qt.rgba(1, 1, 1, 0.12)
                border.color: Qt.rgba(1, 1, 1, 0.18)
                border.width: 1
                opacity: root.busy ? 0.5 : 1.0

                Behavior on color { ColorAnimation { duration: 150 } }

                Text {
                    anchors.centerIn: parent
                    text: "→"
                    color: "white"
                    font.pixelSize: 16
                    font.weight: Font.Medium
                }

                MouseArea {
                    anchors.fill: parent
                    enabled: input.text.length > 0 && !root.busy
                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: input.submit()
                }
            }
        }
    }
}
