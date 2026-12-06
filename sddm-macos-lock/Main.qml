import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtQuick.Effects
import QtMultimedia
import "components"

Rectangle {
    id: root
    width: Screen.width
    height: Screen.height
    color: "#0a1020"
    focus: true

    property bool passwordRevealed: false
    property bool authenticating: false
    property string fontFamily: config.fontFamily || "Inter"

    readonly property string cachePath: "/var/cache/macos-lock/login-background"
    readonly property string cacheKindPath: "/var/cache/macos-lock/login-background.kind"
    readonly property string cacheStampPath: "/var/cache/macos-lock/login-background.stamp"
    readonly property string fallbackBg: (config.background && config.background.length > 0) ? config.background : "assets/background.jpg"
    readonly property bool videoEnabled: (String(config.videoEnabled || "true").toLowerCase() !== "false")
    readonly property int liveWallpaperPollMs: Math.max(0, parseInt(config.liveWallpaperPollMs || 2000))

    property string cacheKind: "image" // "image" or "video"
    property bool cacheKindLoaded: false
    property bool useVideo: false
    property bool imageFailed: false
    property bool videoFailed: false
    property string cacheStamp: ""
    property int cacheNonce: 0

    function readTextFile(path) {
        var xhr = new XMLHttpRequest();
        try {
            xhr.open("GET", "file://" + path, false);
            xhr.send();
            if (xhr.status === 200 || xhr.status === 0)
                return (xhr.responseText || "").trim();
        } catch (e) {}
        return "";
    }

    function readCacheKind() {
        var k = readTextFile(cacheKindPath).toLowerCase();
        cacheKind = (k === "video") ? "video" : "image";
        cacheKindLoaded = true;
    }

    function readCacheStamp() {
        var s = readTextFile(cacheStampPath);
        if (s === "") s = readTextFile(cacheKindPath);
        return s;
    }

    function cacheUrl() {
        // Query params can break MediaPlayer/GStreamer for local files; only use nonce for images.
        if (cacheKind === "video")
            return "file://" + cachePath;
        return "file://" + cachePath + "?v=" + cacheNonce;
    }

    function refreshWallpaperSource() {
        readCacheKind();
        var newStamp = readCacheStamp();
        if (newStamp !== cacheStamp || cacheStamp === "") {
            cacheStamp = newStamp;
            cacheNonce = Date.now();
            imageFailed = false;
            videoFailed = false;
        }
        updateMode();
    }

    function effectiveSource() {
        if (useVideo && !videoFailed) return cacheUrl();
        if (!imageFailed && cacheKind !== "video") return cacheUrl();
        return fallbackBg;
    }

    function updateMode() {
        // Decide whether to attempt video: kind says video and enabled, unless failed
        var wantVideo = videoEnabled && cacheKind === "video";
        useVideo = wantVideo && !videoFailed;
        // If we are in image mode but image load fails, fallback handled by imageFailed flag/source binding
    }

    function triggerImageFallback() {
        if (!imageFailed) {
            imageFailed = true;
        }
    }

    function triggerVideoFallback() {
        if (!videoFailed) {
            videoFailed = true;
            useVideo = false;
            // cache is a video; don't try to load it as Image, go straight to fallback asset
            imageFailed = true;
        }
    }

    function getUserField(index, roleNames, fallbacks) {
        var idx = userModel.index(index, 0);
        for (var i = 0; i < fallbacks.length; i++) {
            var v = userModel.data(idx, fallbacks[i]);
            if (v !== undefined && v !== null && v !== "")
                return v;
        }
        return "";
    }

    function refreshCurrentUser() {
        var i = userPanel.currentUserIndex;
        if (userModel.count <= 0) return;
        var name = getUserField(i, ["name"], [257, Qt.UserRole + 1]);
        var real = getUserField(i, ["realName"], [258, Qt.UserRole + 2]);
        var icon = getUserField(i, ["icon"], [260, Qt.UserRole + 4]);
        if (!name && userModel.data) {
            try { name = userModel.data(userModel.index(i,0), "name"); } catch(e) {}
        }
        userPanel.currentUserName = name || userPanel.currentUserName;
        userPanel.currentRealName = real || name || userPanel.currentRealName;
        userPanel.currentIcon = icon || userPanel.currentIcon;
    }

    function revealPassword() {
        if (!passwordRevealed) {
            passwordRevealed = true;
            hintText.visible = false;
            passwordField.reveal();
        } else {
            passwordField.focusInput();
        }
    }

    function doLogin(pw) {
        if (authenticating) return;
        authenticating = true;
        passwordField.busy = true;
        var user = userPanel.currentUserName;
        if (!user || user === "") {
            user = getUserField(userPanel.currentUserIndex, ["name"], [257]);
        }
        sddm.login(user, pw, sessionMenu.currentIndex);
    }

    Connections {
        target: sddm
        function onLoginFailed() {
            authenticating = false;
            passwordField.busy = false;
            passwordField.shakeAndClear();
            passwordField.focusInput();
        }
        function onLoginSucceeded() {
            authenticating = false;
            passwordField.busy = false;
        }
    }

    // ---- Background ----
    Item {
        id: bgLayer
        anchors.fill: parent

        // Image source (cache image or fallback). Used when not showing video.
        Image {
            id: bgImage
            anchors.fill: parent
            source: (!root.useVideo || root.videoFailed)
                    ? (root.imageFailed ? root.fallbackBg : root.cacheUrl())
                    : ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: false
            smooth: true
            mipmap: true
            visible: !root.useVideo || root.videoFailed
            onStatusChanged: {
                if (!root.useVideo && status === Image.Error) {
                    // If loading cache as image failed and kind wasn't explicitly video, fallback
                    root.triggerImageFallback();
                }
                if (root.videoFailed && status === Image.Error) {
                    // even fallback? ensure fallbackBg
                    root.imageFailed = true;
                    source = root.fallbackBg;
                }
            }
        }

        // Video source (QtMultimedia), muted, looping, light path
        MediaPlayer {
            id: bgPlayer
            source: (root.useVideo && !root.videoFailed) ? root.cacheUrl() : ""
            audioOutput: AudioOutput { muted: true; volume: 0.0 }
            videoOutput: bgVideo
            loops: MediaPlayer.Infinite
            autoPlay: true
            onErrorOccurred: function(error, errorString) {
                root.triggerVideoFallback();
            }
            onPlaybackStateChanged: {
                if (root.useVideo && playbackState === MediaPlayer.StoppedState && !root.videoFailed) {
                    // try to keep light; if stopped unexpectedly, attempt play once
                }
            }
        }

        VideoOutput {
            id: bgVideo
            anchors.fill: parent
            fillMode: VideoOutput.PreserveAspectCrop
            visible: root.useVideo && !root.videoFailed
            smooth: true
        }

        // Choose active visual source for blur layer
        ShaderEffectSource {
            id: bgSourceForBlur
            anchors.fill: parent
            sourceItem: (root.useVideo && !root.videoFailed) ? bgVideo : bgImage
            live: true
            hideSource: false
            smooth: true
            visible: false
        }

        // Existing blur/dim layers on top of either source
        MultiEffect {
            id: blurredWallpaper
            anchors.fill: parent
            source: bgSourceForBlur
            blurEnabled: true
            blurMax: 64
            blur: Math.max(0.0, Math.min(1.0, (Number(config.backgroundBlur || 48) / 64.0)))
            autoPaddingEnabled: false
        }

        Rectangle {
            anchors.fill: parent
            color: Qt.rgba(0, 0, 0, parseFloat(config.backgroundDim || 0.12))
        }
    }

    // Subtle top/bottom vignette for readability
    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        height: parent.height * 0.35
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0,0,0,0.18) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        height: parent.height * 0.4
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 1.0; color: Qt.rgba(0,0,0,0.22) }
        }
    }

    property bool batteryAvailable: false
    property int batteryPercent: 0

    function readBattery() {
        var xhr = new XMLHttpRequest();
        try {
            xhr.open("GET", "file:///sys/class/power_supply/BAT0/capacity", false);
            xhr.send();
            if (xhr.status === 200 || xhr.status === 0) {
                var t = (xhr.responseText || "").trim();
                var n = parseInt(t);
                if (!isNaN(n)) {
                    batteryPercent = Math.max(0, Math.min(100, n));
                    batteryAvailable = true;
                    return;
                }
            }
        } catch (e) {}
        batteryAvailable = false;
    }

    Timer {
        interval: 60000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.readBattery()
    }

    // ---- Top right: wifi + battery ----
    Row {
        id: topRight
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.topMargin: 22
        anchors.rightMargin: 28
        spacing: 12
        opacity: 0.85

        Canvas {
            id: wifiIcon
            width: 18; height: 14
            anchors.verticalCenter: parent.verticalCenter
            onPaint: {
                var ctx = getContext("2d");
                ctx.reset();
                ctx.strokeStyle = "white";
                ctx.lineWidth = 1.6;
                ctx.lineCap = "round";
                var cx = width/2, by = height - 1;
                ctx.beginPath(); ctx.arc(cx, by, 12, Math.PI*1.2, Math.PI*1.8); ctx.stroke();
                ctx.beginPath(); ctx.arc(cx, by, 8,  Math.PI*1.22, Math.PI*1.78); ctx.stroke();
                ctx.beginPath(); ctx.arc(cx, by, 4,  Math.PI*1.28, Math.PI*1.72); ctx.stroke();
                ctx.beginPath(); ctx.arc(cx, by, 1.2, 0, Math.PI*2); ctx.fillStyle = "white"; ctx.fill();
            }
            Component.onCompleted: requestPaint()
        }

        Row {
            visible: root.batteryAvailable
            spacing: 6
            anchors.verticalCenter: parent.verticalCenter

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: root.batteryPercent + "%"
                color: "white"
                font.family: root.fontFamily
                font.pixelSize: 13
                font.weight: Font.Medium
            }

            Item {
                width: 24; height: 12
                anchors.verticalCenter: parent.verticalCenter
                Rectangle {
                    x: 0; y: 0; width: 22; height: 12
                    radius: 3
                    color: "transparent"
                    border.color: Qt.rgba(1,1,1,0.9)
                    border.width: 1
                    Rectangle {
                        anchors.left: parent.left
                        anchors.leftMargin: 2
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(2, (parent.width - 4) * root.batteryPercent / 100)
                        height: 6
                        radius: 1.5
                        color: "white"
                    }
                }
                Rectangle {
                    x: 22; y: 4; width: 2; height: 4
                    radius: 1
                    color: Qt.rgba(1,1,1,0.9)
                }
            }
        }
    }

    // ---- Center content ----
    Column {
        id: centerCol
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: parent.height * 0.14
        spacing: 0

        Clock {
            id: clock
            anchors.horizontalCenter: parent.horizontalCenter
            fontFamily: root.fontFamily
        }
    }

    // ---- Left widgets ----
    Widgets {
        id: widgets
        anchors.left: parent.left
        anchors.leftMargin: 60
        anchors.top: parent.top
        anchors.topMargin: parent.height * 0.16
        fontFamily: root.fontFamily
    }

    Column {
        id: bottomCenter
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: parent.height * 0.11
        spacing: 14

        UserPanel {
            id: userPanel
            anchors.horizontalCenter: parent.horizontalCenter
            fontFamily: root.fontFamily
            onUserChanged: {
                passwordField.clear();
                passwordField.focusInput();
                refreshCurrentUser();
            }
        }

        Item {
            width: 280
            height: 44
            anchors.horizontalCenter: parent.horizontalCenter

            Text {
                id: hintText
                anchors.centerIn: parent
                text: "Enter Password"
                color: Qt.rgba(1, 1, 1, 0.42)
                font.family: fontFamily
                font.pixelSize: 13
                visible: !passwordRevealed
                Behavior on opacity { NumberAnimation { duration: 200 } }
            }

            PasswordField {
                id: passwordField
                anchors.centerIn: parent
                onAccepted: function(pw) { doLogin(pw); }
            }
        }
    }

    // ---- Bottom corners ----
    SessionMenu {
        id: sessionMenu
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.leftMargin: 28
        anchors.bottomMargin: 24
    }

    PowerMenu {
        id: powerMenu
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 28
        anchors.bottomMargin: 24
    }

    // ---- Input capture to reveal password ----
    MouseArea {
        anchors.fill: parent
        z: -1
        onClicked: function(mouse) {
            root.forceActiveFocus();
            revealPassword();
            mouse.accepted = false;
        }
    }

    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape) {
            if (passwordField.text === "" && passwordRevealed) {
                passwordRevealed = false;
                passwordField.hideField();
                hintText.visible = true;
            }
            event.accepted = true;
            return;
        }
        if (event.key === Qt.Key_Shift || event.key === Qt.Key_Control ||
            event.key === Qt.Key_Alt || event.key === Qt.Key_Meta ||
            event.key === Qt.Key_CapsLock) {
            return;
        }
        if (!passwordRevealed) {
            revealPassword();
            if (event.text && event.text.length > 0 && event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter) {
                passwordField.text = event.text;
            }
        } else {
            passwordField.focusInput();
        }
    }

    Timer {
        id: liveWallpaperTimer
        interval: root.liveWallpaperPollMs > 0 ? root.liveWallpaperPollMs : 2000
        running: root.liveWallpaperPollMs > 0
        repeat: true
        onTriggered: root.refreshWallpaperSource()
    }

    Component.onCompleted: {
        refreshWallpaperSource();
        refreshCurrentUser();
        root.forceActiveFocus();
    }

    onVideoFailedChanged: updateMode()
    onCacheKindChanged: updateMode()
}
