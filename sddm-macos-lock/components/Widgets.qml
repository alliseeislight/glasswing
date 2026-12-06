import QtQuick

Item {
    id: root
    property string fontFamily: "Inter"

    readonly property real widgetScale: {
        var v = Number(config.widgetScale || 1.35);
        return v > 0 ? v : 1.0;
    }

    width: 260 * widgetScale
    height: col.implicitHeight * widgetScale

    readonly property bool masterEnabled: String(config.widgetsEnabled || "true").toLowerCase() !== "false"
    readonly property bool calendarEnabled: String(config.calendarEnabled || "true").toLowerCase() !== "false"
    readonly property bool ringsEnabled: String(config.ringsEnabled || "true").toLowerCase() !== "false"

    readonly property bool weatherEnabled: String(config.weatherEnabled || "true").toLowerCase() !== "false"
    readonly property string weatherCity: String(config.weatherCity || "Karuri")
    readonly property real weatherLat: {
        var v = parseFloat(config.weatherLat);
        return isNaN(v) ? -1.11 : v;
    }
    readonly property real weatherLon: {
        var v = parseFloat(config.weatherLon);
        return isNaN(v) ? 36.84 : v;
    }

    visible: masterEnabled
    opacity: 0.85

    property var monthCells: []
    property int todayDate: 1
    property string monthLabel: ""

    property var ringModel: []
    property var lastCpuSample: null
    property int cpuPercent: -1
    property bool cpuAvailable: false

    property bool weatherVisible: false
    property string weatherTempText: ""
    property string weatherConditionText: ""
    property string weatherHLText: ""

    function readTextFile(path) {
        var xhr = new XMLHttpRequest();
        try {
            xhr.open("GET", "file://" + path, false);
            xhr.send();
            if (xhr.status === 200 || xhr.status === 0)
                return String(xhr.responseText || "");
        } catch (e) {}
        return "";
    }

    function readIntFile(path) {
        var t = readTextFile(path).trim();
        if (t === "") return NaN;
        var n = parseInt(t);
        return isNaN(n) ? NaN : n;
    }

    function buildCalendar() {
        var now = new Date();
        var year = now.getFullYear();
        var month = now.getMonth();
        todayDate = now.getDate();
        monthLabel = Qt.formatDate(now, "MMMM");

        var first = new Date(year, month, 1);
        var startDow = first.getDay();
        var daysInMonth = new Date(year, month + 1, 0).getDate();
        var prevDays = new Date(year, month, 0).getDate();

        var cells = [];
        for (var i = 0; i < 42; i++) {
            var dayNum = i - startDow + 1;
            var inMonth = dayNum >= 1 && dayNum <= daysInMonth;
            var display = dayNum;
            if (dayNum < 1) display = prevDays + dayNum;
            if (dayNum > daysInMonth) display = dayNum - daysInMonth;
            cells.push({ day: display, inMonth: inMonth, isToday: inMonth && dayNum === todayDate });
        }
        monthCells = cells;
    }

    function readBattery() {
        var n = readIntFile("/sys/class/power_supply/BAT0/capacity");
        if (isNaN(n)) return null;
        n = Math.max(0, Math.min(100, n));
        return { label: "BAT", value: n, icon: "bat" };
    }

    function readRam() {
        var txt = readTextFile("/proc/meminfo");
        if (txt === "") return null;
        var total = NaN, avail = NaN;
        var lines = txt.split("\n");
        for (var i = 0; i < lines.length; i++) {
            var line = lines[i];
            if (line.indexOf("MemTotal:") === 0)
                total = parseInt(line.replace(/[^0-9]/g, ""));
            else if (line.indexOf("MemAvailable:") === 0)
                avail = parseInt(line.replace(/[^0-9]/g, ""));
        }
        if (isNaN(total) || isNaN(avail) || total <= 0) return null;
        var usedPct = Math.round(((total - avail) / total) * 100);
        usedPct = Math.max(0, Math.min(100, usedPct));
        return { label: "RAM", value: usedPct, icon: "ram" };
    }

    function sampleCpu() {
        var txt = readTextFile("/proc/stat");
        if (txt === "") { cpuAvailable = false; return; }
        var lines = txt.split("\n");
        var cpuLine = "";
        for (var i = 0; i < lines.length; i++) {
            if (lines[i].indexOf("cpu ") === 0) { cpuLine = lines[i]; break; }
        }
        if (cpuLine === "") { cpuAvailable = false; return; }
        var parts = cpuLine.trim().split(/\s+/);
        if (parts.length < 8) { cpuAvailable = false; return; }
        var vals = [];
        for (var j = 1; j < parts.length; j++) {
            var n = parseFloat(parts[j]);
            vals.push(isNaN(n) ? 0 : n);
        }
        var idle = vals[3] + (vals.length > 4 ? vals[4] : 0); // idle + iowait
        var total = 0;
        for (var k = 0; k < vals.length; k++) total += vals[k];

        if (lastCpuSample) {
            var deltaTotal = total - lastCpuSample.total;
            var deltaIdle = idle - lastCpuSample.idle;
            if (deltaTotal > 0) {
                var pct = Math.round(((deltaTotal - deltaIdle) / deltaTotal) * 100);
                cpuPercent = Math.max(0, Math.min(100, pct));
                cpuAvailable = true;
            }
        }
        lastCpuSample = { total: total, idle: idle };
    }

    function readCpu() {
        if (!cpuAvailable || cpuPercent < 0) return null;
        return { label: "CPU", value: cpuPercent, icon: "cpu" };
    }

    function readBrightness() {
        var candidates = ["intel_backlight", "acpi_video0", "amdgpu_bl0", "amdgpu_bl1"];
        for (var i = 0; i < candidates.length; i++) {
            var b = readIntFile("/sys/class/backlight/" + candidates[i] + "/brightness");
            var m = readIntFile("/sys/class/backlight/" + candidates[i] + "/max_brightness");
            if (!isNaN(b) && !isNaN(m) && m > 0) {
                var pct = Math.round((b / m) * 100);
                pct = Math.max(0, Math.min(100, pct));
                return { label: "BRT", value: pct, icon: "brt" };
            }
        }
        return null;
    }

    function readDisk() {
        // statvfs not reachable from plain QML; skip instead of faking.
        return null;
    }

    function refreshRings() {
        var items = [];
        var b = readBattery(); if (b) items.push(b);
        var r = readRam(); if (r) items.push(r);
        var c = readCpu(); if (c) items.push(c);
        var br = readBrightness(); if (br) items.push(br);
        var d = readDisk(); if (d) items.push(d);
        ringModel = items;
    }

    function weatherCodeText(code) {
        var c = parseInt(code);
        if (isNaN(c)) return "";
        if (c === 0) return "Clear";
        if (c === 1 || c === 2) return "Partly Cloudy";
        if (c === 3) return "Cloudy";
        if (c === 45 || c === 48) return "Fog";
        if (c >= 51 && c <= 57) return "Drizzle";
        if (c >= 61 && c <= 67) return "Rain";
        if (c >= 71 && c <= 77) return "Snow";
        if (c >= 80 && c <= 82) return "Showers";
        if (c >= 95 && c <= 99) return "Thunderstorm";
        return "";
    }

    function fetchWeather() {
        if (!weatherEnabled) { weatherVisible = false; return; }
        var url = "https://api.open-meteo.com/v1/forecast?latitude=" + weatherLat
                + "&longitude=" + weatherLon
                + "&current=temperature_2m,weather_code"
                + "&daily=temperature_2m_max,temperature_2m_min"
                + "&timezone=auto&forecast_days=1";

        var xhr = new XMLHttpRequest();
        var done = false;
        var timer = Qt.createQmlObject('import QtQuick; Timer { interval: 5000; repeat: false }', root);
        timer.triggered.connect(function() {
            if (done) return;
            done = true;
            try { xhr.abort(); } catch (e) {}
            weatherVisible = false;
            timer.destroy();
        });
        timer.start();

        xhr.onreadystatechange = function() {
            if (done) return;
            if (xhr.readyState !== XMLHttpRequest.DONE) return;
            done = true;
            timer.stop();
            timer.destroy();
            if (xhr.status < 200 || xhr.status >= 300) { weatherVisible = false; return; }
            try {
                var obj = JSON.parse(xhr.responseText);
                var cur = obj.current || {};
                var daily = obj.daily || {};
                var t = cur.temperature_2m;
                var code = cur.weather_code;
                var hi = (daily.temperature_2m_max && daily.temperature_2m_max.length > 0) ? daily.temperature_2m_max[0] : NaN;
                var lo = (daily.temperature_2m_min && daily.temperature_2m_min.length > 0) ? daily.temperature_2m_min[0] : NaN;
                var cond = weatherCodeText(code);
                if (t === undefined || t === null || isNaN(parseFloat(t)) || cond === "") {
                    weatherVisible = false; return;
                }
                weatherTempText = Math.round(parseFloat(t)) + "°";
                weatherConditionText = cond;
                if (!isNaN(parseFloat(hi)) && !isNaN(parseFloat(lo)))
                    weatherHLText = "H:" + Math.round(parseFloat(hi)) + "° L:" + Math.round(parseFloat(lo)) + "°";
                else
                    weatherHLText = "";
                weatherVisible = true;
            } catch (e) {
                weatherVisible = false;
            }
        };
        try {
            xhr.open("GET", url, true);
            xhr.send();
        } catch (e) {
            if (!done) { done = true; timer.stop(); timer.destroy(); weatherVisible = false; }
        }
    }

    Component.onCompleted: {
        buildCalendar();
        sampleCpu();
        refreshRings();
        fetchWeather();
    }

    Timer { interval: 60000; running: true; repeat: true; onTriggered: root.buildCalendar() }
    Timer { interval: 2000; running: true; repeat: true; triggeredOnStart: true; onTriggered: { root.sampleCpu(); } }
    Timer { interval: 5000; running: true; repeat: true; triggeredOnStart: true; onTriggered: root.refreshRings() }
    Timer { interval: 1800000; running: root.weatherEnabled; repeat: true; onTriggered: root.fetchWeather() }

    component RingGauge: Item {
        id: gauge
        property real size: 66
        property int value: 0
        property string label: ""
        property string icon: ""
        width: size
        height: size + 18

        Canvas {
            id: canvas
            width: gauge.size
            height: gauge.size
            anchors.horizontalCenter: parent.horizontalCenter
            antialiasing: true
            onPaint: {
                var ctx = getContext("2d");
                ctx.reset();
                var cx = width / 2, cy = height / 2;
                var r = Math.min(width, height) / 2 - 4;

                // translucent disc fill
                ctx.fillStyle = Qt.rgba(1, 1, 1, 0.14);
                ctx.beginPath();
                ctx.arc(cx, cy, r, 0, Math.PI * 2);
                ctx.fill();

                // background stroke
                ctx.lineWidth = 4;
                ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.18);
                ctx.beginPath();
                ctx.arc(cx, cy, r, 0, Math.PI * 2);
                ctx.stroke();

                // value arc
                var p = Math.max(0, Math.min(100, gauge.value)) / 100.0;
                ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.85);
                ctx.lineCap = "round";
                ctx.beginPath();
                ctx.arc(cx, cy, r, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * p);
                ctx.stroke();

                // small icon at top
                ctx.save();
                ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.85);
                ctx.fillStyle = Qt.rgba(1, 1, 1, 0.85);
                ctx.lineWidth = 1.4;
                var iy = cy - r * 0.42;
                if (gauge.icon === "bat") {
                    ctx.strokeRect(cx - 5, iy - 3, 10, 6);
                    ctx.fillRect(cx + 5, iy - 1, 2, 2);
                } else if (gauge.icon === "ram") {
                    ctx.strokeRect(cx - 6, iy - 4, 12, 8);
                    ctx.fillRect(cx - 3, iy - 1, 2, 2);
                    ctx.fillRect(cx + 1, iy - 1, 2, 2);
                } else if (gauge.icon === "cpu") {
                    ctx.strokeRect(cx - 4, iy - 4, 8, 8);
                    ctx.beginPath();
                    ctx.moveTo(cx - 6, iy - 1); ctx.lineTo(cx - 4, iy - 1);
                    ctx.moveTo(cx + 4, iy - 1); ctx.lineTo(cx + 6, iy - 1);
                    ctx.moveTo(cx - 6, iy + 2); ctx.lineTo(cx - 4, iy + 2);
                    ctx.moveTo(cx + 4, iy + 2); ctx.lineTo(cx + 6, iy + 2);
                    ctx.stroke();
                } else if (gauge.icon === "brt") {
                    ctx.beginPath(); ctx.arc(cx, iy, 2.8, 0, Math.PI * 2); ctx.stroke();
                    for (var a = 0; a < 8; a++) {
                        var ang = a * Math.PI / 4;
                        ctx.beginPath();
                        ctx.moveTo(cx + Math.cos(ang) * 4.5, iy + Math.sin(ang) * 4.5);
                        ctx.lineTo(cx + Math.cos(ang) * 6.5, iy + Math.sin(ang) * 6.5);
                        ctx.stroke();
                    }
                } else if (gauge.icon === "dsk") {
                    ctx.beginPath(); ctx.arc(cx, iy, 5, 0, Math.PI * 2); ctx.stroke();
                    ctx.beginPath(); ctx.arc(cx, iy, 1.5, 0, Math.PI * 2); ctx.fill();
                }
                ctx.restore();
            }
            Component.onCompleted: requestPaint()
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
        }

        Text {
            anchors.horizontalCenter: canvas.horizontalCenter
            anchors.verticalCenter: canvas.verticalCenter
            anchors.verticalCenterOffset: 4
            text: String(gauge.value)
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: root.fontFamily
            font.pixelSize: 15
            font.weight: Font.DemiBold
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: canvas.bottom
            anchors.topMargin: 2
            text: gauge.label
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: root.fontFamily
            font.pixelSize: 9
            font.weight: Font.Medium
            font.letterSpacing: 0.5
        }

        onValueChanged: canvas.requestPaint()
    }

    Column {
        id: col
        width: 260
        spacing: 28
        transform: Scale {
            origin.x: 0
            origin.y: 0
            xScale: root.widgetScale
            yScale: root.widgetScale
        }

        // Calendar
        Column {
            visible: root.calendarEnabled
            spacing: 8
            width: parent.width

            Text {
                text: root.monthLabel
                color: Qt.rgba(1, 1, 1, 0.85)
                font.family: root.fontFamily
                font.pixelSize: 14
                font.weight: Font.DemiBold
            }

            Row {
                spacing: 0
                Repeater {
                    model: ["S", "M", "T", "W", "T", "F", "S"]
                    delegate: Text {
                        width: 28; height: 18
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: modelData
                        color: Qt.rgba(1, 1, 1, 0.55)
                        font.family: root.fontFamily
                        font.pixelSize: 10
                        font.weight: Font.Medium
                    }
                }
            }

            Grid {
                columns: 7
                rowSpacing: 2
                columnSpacing: 0
                Repeater {
                    model: root.monthCells
                    delegate: Item {
                        width: 28; height: 28
                        property var cell: modelData
                        Rectangle {
                            anchors.centerIn: parent
                            width: 24; height: 24; radius: 12
                            color: cell.isToday ? Qt.rgba(1, 1, 1, 0.92) : "transparent"
                        }
                        Text {
                            anchors.centerIn: parent
                            text: cell.day
                            color: cell.isToday ? Qt.rgba(0, 0, 0, 0.85)
                                  : cell.inMonth ? Qt.rgba(1, 1, 1, 0.85)
                                  : Qt.rgba(1, 1, 1, 0.25)
                            font.family: root.fontFamily
                            font.pixelSize: 11
                            font.weight: cell.isToday ? Font.DemiBold : Font.Normal
                        }
                    }
                }
            }
        }

        // Real rings
        Grid {
            visible: root.ringsEnabled && root.ringModel.length > 0
            columns: 2
            rowSpacing: 14
            columnSpacing: 20

            Repeater {
                model: root.ringModel
                delegate: RingGauge {
                    size: 66
                    value: modelData.value
                    label: modelData.label
                    icon: modelData.icon
                }
            }
        }

        // Weather (real)
        Column {
            visible: root.weatherEnabled && root.weatherVisible
            spacing: 2
            width: parent.width

            Text {
                text: root.weatherCity
                color: Qt.rgba(1, 1, 1, 0.85)
                font.family: root.fontFamily
                font.pixelSize: 12
                font.weight: Font.Medium
                font.capitalization: Font.AllUppercase
                font.letterSpacing: 0.6
            }
            Text {
                text: root.weatherTempText
                color: Qt.rgba(1, 1, 1, 0.92)
                font.family: root.fontFamily
                font.pixelSize: 42
                font.weight: Font.Light
            }
            Text {
                text: root.weatherConditionText
                color: Qt.rgba(1, 1, 1, 0.85)
                font.family: root.fontFamily
                font.pixelSize: 13
                font.weight: Font.Normal
            }
            Text {
                visible: root.weatherHLText !== ""
                text: root.weatherHLText
                color: Qt.rgba(1, 1, 1, 0.75)
                font.family: root.fontFamily
                font.pixelSize: 12
                font.weight: Font.Normal
            }
        }
    }
}
