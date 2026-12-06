import QtQuick
import QtQuick.Controls
import QtQuick.Effects

Item {
    id: root
    width: 320
    height: col.implicitHeight

    property int currentUserIndex: userModel.lastIndex >= 0 ? userModel.lastIndex : 0
    property string currentUserName: ""
    property string currentRealName: ""
    property string currentIcon: ""
    property string fontFamily: "Inter"

    signal userChanged()

    function cycleUser() {
        if (userModel.count <= 1) return;
        currentUserIndex = (currentUserIndex + 1) % userModel.count;
        syncUser();
        userChanged();
    }

    function syncUser() {
        if (userModel.count <= 0) {
            currentUserName = "";
            currentRealName = "";
            currentIcon = "";
            return;
        }
        var idx = Math.max(0, Math.min(currentUserIndex, userModel.count - 1));
        currentUserIndex = idx;
        // SDDM userModel roles: name, realName, homeDir, icon
        currentUserName = userModel.data(userModel.index(idx, 0), Qt.UserRole + 1) || userModel.data(userModel.index(idx, 0), 257) || "";
        currentRealName = userModel.data(userModel.index(idx, 0), Qt.UserRole + 2) || userModel.data(userModel.index(idx, 0), 258) || currentUserName;
        currentIcon = userModel.data(userModel.index(idx, 0), Qt.UserRole + 4) || userModel.data(userModel.index(idx, 0), 260) || "";
        // Some SDDM builds expose role names differently; fallbacks below in Main if empty
    }

    Component.onCompleted: syncUser()

    Connections {
        target: userModel
        function onCountChanged() { root.syncUser(); }
    }

    Column {
        id: col
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 8

        Item {
            width: 72
            height: 72
            anchors.horizontalCenter: parent.horizontalCenter

            Item {
                id: avatarRing
                anchors.centerIn: parent
                width: 48
                height: 48

                Rectangle {
                    id: avatarMask
                    anchors.fill: parent
                    radius: width / 2
                    visible: false
                    layer.enabled: true
                }

                Image {
                    id: avatarImg
                    anchors.fill: parent
                    source: root.currentIcon !== "" ? root.currentIcon : (config.defaultAvatar || "assets/default-avatar.svg")
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    mipmap: true
                    asynchronous: true
                    sourceSize.width: 96
                    sourceSize.height: 96
                    visible: false
                }

                MultiEffect {
                    anchors.fill: parent
                    source: avatarImg
                    maskEnabled: true
                    maskSource: avatarMask
                }

                Rectangle {
                    anchors.fill: parent
                    radius: width / 2
                    color: "transparent"
                    border.color: Qt.rgba(1, 1, 1, 0.35)
                    border.width: 1
                }
            }

            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: userModel.count > 1 ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: {
                    if (userModel.count > 1)
                        picker.visible ? picker.close() : picker.open();
                }
            }
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: root.currentRealName || root.currentUserName || "User"
            color: "white"
            font.family: root.fontFamily
            font.pixelSize: 15
            font.weight: Font.DemiBold
        }
    }

    Popup {
        id: picker
        x: (root.width - width) / 2
        y: col.y + 80
        padding: 8
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            radius: 14
            color: Qt.rgba(0.14, 0.14, 0.16, 0.58)
            border.color: Qt.rgba(1, 1, 1, 0.18)
            border.width: 1
        }

        contentItem: Column {
            spacing: 2
            Repeater {
                model: userModel
                delegate: Rectangle {
                    width: 200
                    height: 34
                    radius: 8
                    property string uname: model.name || ""
                    property string rname: model.realName || model.name || ""
                    property bool isCurrent: index === root.currentUserIndex
                    color: dm.containsMouse ? Qt.rgba(1, 1, 1, 0.16) : "transparent"

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left
                        anchors.leftMargin: 12
                        anchors.right: parent.right
                        anchors.rightMargin: 12
                        text: rname + (isCurrent ? "  ✓" : "")
                        color: "white"
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                    MouseArea {
                        id: dm
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            root.currentUserIndex = index;
                            root.syncUser();
                            root.userChanged();
                            picker.close();
                        }
                    }
                }
            }
        }
    }
}
