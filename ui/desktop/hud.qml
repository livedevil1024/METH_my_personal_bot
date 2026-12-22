import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root
    width: 400
    height: 290

    readonly property color accentColor: {
        if (hudState.state === "listening") return "#38bdf8"
        if (hudState.state === "thinking") return "#f59e0b"
        if (hudState.state === "speaking") return "#22c55e"
        if (hudState.state === "wake_listening") return "#a855f7"
        return "#06b6d4"
    }

    Rectangle {
        id: card
        anchors.fill: parent
        anchors.margins: 8
        radius: 16
        color: "#e60b1220"
        border.color: root.accentColor
        border.width: 1.5

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 10

            // Top row: Arc-reactor orb + status + hide button
            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                // Placeholder Jarvis Arc-Reactor Orb wired to engine state
                Item {
                    width: 46
                    height: 46

                    Rectangle {
                        id: outerRing
                        anchors.centerIn: parent
                        width: 44
                        height: 44
                        radius: 22
                        color: "transparent"
                        border.color: root.accentColor
                        border.width: 2.5

                        SequentialAnimation on scale {
                            running: hudState.state !== "idle"
                            loops: Animation.Infinite
                            NumberAnimation { from: 0.92; to: 1.08; duration: 650; easing.type: Easing.InOutSine }
                            NumberAnimation { from: 1.08; to: 0.92; duration: 650; easing.type: Easing.InOutSine }
                        }
                    }

                    Rectangle {
                        anchors.centerIn: parent
                        width: 24
                        height: 24
                        radius: 12
                        color: root.accentColor
                        opacity: hudState.state === "idle" ? 0.65 : 0.95
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2

                    Text {
                        text: "METH • " + hudState.state.toUpperCase()
                        color: root.accentColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    Text {
                        text: hudState.modelName !== "" ? ("Model: " + hudState.modelName) : hudState.statusText
                        color: "#94a3b8"
                        font.pixelSize: 11
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                }

                Button {
                    text: "Hide"
                    flat: true
                    onClicked: hudActions.hideHud()
                    contentItem: Text {
                        text: "Hide"
                        color: "#94a3b8"
                        font.pixelSize: 11
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }

            // Transcript box
            Rectangle {
                Layout.fillWidth: true
                visible: hudState.transcript !== ""
                color: "#221e293b"
                radius: 8
                implicitHeight: transcriptText.implicitHeight + 12

                Text {
                    id: transcriptText
                    anchors.fill: parent
                    anchors.margins: 6
                    text: "You: " + hudState.transcript
                    color: "#e2e8f0"
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
            }

            // Reply / Action output area
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                Text {
                    width: card.width - 36
                    text: hudState.reply !== "" ? hudState.reply : "Press " + hudState.hotkeyLabel + " or click Mic to speak."
                    color: "#f1f5f9"
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
            }

            // Bottom quick controls
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Button {
                    text: "Mic (" + hudState.hotkeyLabel + ")"
                    onClicked: hudActions.triggerListen()
                }

                Button {
                    text: hudState.voiceEnabled ? "Voice: ON" : "Voice: OFF"
                    onClicked: hudActions.toggleVoice()
                }

                Button {
                    text: "Window"
                    onClicked: hudActions.openMainWindow()
                }

                Item { Layout.fillWidth: true }
            }
        }
    }
}
