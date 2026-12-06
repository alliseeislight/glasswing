import QtQuick
import QtQuick.Window

Item {
    id: root
    property string timeText: ""
    property string dateText: ""
    property string fontFamily: "Inter"

    implicitWidth: col.implicitWidth
    implicitHeight: col.implicitHeight
    width: implicitWidth
    height: implicitHeight

    readonly property string clockFontFamily: {
        var raw = String(config.clockFont || "Nunito").trim();
        if (raw.length === 0) return "Nunito";
        // Accept legacy comma-separated values; use first family for Qt6 compatibility.
        if (raw.indexOf(",") !== -1) {
            var first = raw.split(",")[0].trim();
            return first.length > 0 ? first : "Nunito";
        }
        return raw;
    }
    readonly property int clockWeight: {
        var w = parseInt(config.clockWeight || 700);
        return isNaN(w) ? Font.Bold : w;
    }
    readonly property real clockSize: {
        var v = Number(config.clockSize || 0);
        if (v > 0) return v;
        return Math.round(Screen.height * 0.26);
    }
    readonly property real clockStretch: {
        var v = Number(config.clockStretch);
        if (isNaN(v) || v <= 0) return 1.0;
        return v;
    }

    function updateClock() {
        var d = new Date();
        root.timeText = Qt.formatTime(d, config.clockFormat || "h:mm");
        root.dateText = Qt.formatDate(d, config.dateFormat || "ddd d MMM");
    }

    Timer {
        interval: 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.updateClock()
    }

    Column {
        id: col
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 10

        Text {
            id: dateLabel
            anchors.horizontalCenter: parent.horizontalCenter
            text: root.dateText
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: root.clockFontFamily
            font.pixelSize: 22
            font.weight: Font.DemiBold
            renderType: Text.NativeRendering

            Text {
                anchors.fill: parent
                z: -1
                text: parent.text
                color: Qt.rgba(0, 0, 0, 0.10)
                font.family: parent.font.family
                font.pixelSize: parent.font.pixelSize
                font.weight: parent.font.weight
                renderType: Text.NativeRendering
                x: 0
                y: 1
            }
        }

        Item {
            id: timeWrap
            width: timeLabel.implicitWidth
            height: Math.round(timeLabel.implicitHeight * root.clockStretch)
            anchors.horizontalCenter: parent.horizontalCenter

            Text {
                id: timeLabel
                anchors.horizontalCenter: parent.horizontalCenter
                y: Math.round((parent.height - height) / 2)
                text: root.timeText
                color: Qt.rgba(1, 1, 1, 0.90)
                font.family: root.clockFontFamily
                font.pixelSize: root.clockSize
                font.weight: root.clockWeight
                font.letterSpacing: -1
                font.preferShaping: true
                font.features: ({ "tnum": 1 })
                renderType: Text.NativeRendering
                transform: Scale {
                    origin.x: timeLabel.width / 2
                    origin.y: timeLabel.height / 2
                    xScale: 1.0
                    yScale: root.clockStretch
                }

                Text {
                    anchors.fill: parent
                    z: -1
                    text: parent.text
                    color: Qt.rgba(0, 0, 0, 0.10)
                    font.family: parent.font.family
                    font.pixelSize: parent.font.pixelSize
                    font.weight: parent.font.weight
                    font.letterSpacing: parent.font.letterSpacing
                    font.features: parent.font.features
                    renderType: Text.NativeRendering
                    x: 0
                    y: 2
                }
            }
        }
    }
}
