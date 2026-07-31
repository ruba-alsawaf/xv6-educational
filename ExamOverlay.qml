import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Qt5Compat.GraphicalEffects

// ─────────────────────────────────────────────────────────────────────────
// ExamOverlay
// ─────────────────────────────────────────────────────────────────────────
// Full-screen lockdown view driven entirely by `examController`
// (see ExamController.h/.cpp). Mounted at the top of the z-order in
// Main.qml and made visible whenever examController.examActive or
// examController.examFinished is true, so lesson materials, the sidebar,
// and the chatbot are completely hidden the instant a quiz opens.
//
// Visual language matches the rest of the app (LoginPage.qml / Main.qml /
// KernelGuardPage.qml): dark glass cards, Segoe UI, Glow-bordered headers,
// and the cyan / purple / rose / amber accent palette.
// ─────────────────────────────────────────────────────────────────────────
Item {
    id: root

    // ── Opaque dark backdrop (matches the app's base tone) ─────────────────
    // Also doubles as a full-surface click blocker so nothing underneath
    // (sidebar, lesson pages) can receive input while the exam is locked down.
    Rectangle { anchors.fill: parent; color: "#0a0a0f" }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Vertical
            GradientStop { position: 0.0; color: Qt.rgba(0,0,0,0.25) }
            GradientStop { position: 0.5; color: Qt.rgba(0,0,0,0) }
            GradientStop { position: 1.0; color: Qt.rgba(0,0,0,0.25) }
        }
    }
    // Ambient glow blobs — same treatment as LoginPage's brand side.
    Rectangle {
        width: 620; height: 620; radius: 310
        x: -160; y: -160
        color: Qt.rgba(6/255,182/255,212/255,0.035)
        layer.enabled: true
        layer.effect: Glow { radius: 180; samples: 33; color: Qt.rgba(6/255,182/255,212/255,0.08) }
    }
    Rectangle {
        width: 520; height: 520; radius: 260
        x: root.width - 360; y: root.height - 420
        color: Qt.rgba(139/255,92/255,246/255,0.035)
        layer.enabled: true
        layer.effect: Glow { radius: 160; samples: 33; color: Qt.rgba(139/255,92/255,246/255,0.08) }
    }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; hoverEnabled: true }

    // ═════════════════════════════════════════════════════════════════
    // ACTIVE EXAM STATE
    // ═════════════════════════════════════════════════════════════════
    Item {
        anchors.fill: parent
        visible: examController.examActive

        Column {
            anchors.fill: parent
            anchors.margins: 40
            spacing: 20

            // ── Header: lesson name + strict countdown ─────────────────
            Rectangle {
                width: parent.width; height: 84; radius: 16
                color: Qt.rgba(255,255,255,0.045)
                border.color: Qt.rgba(244/255,63/255,94/255,0.3); border.width: 1
                layer.enabled: true
                layer.effect: Glow { radius: 10; samples: 17; color: Qt.rgba(244/255,63/255,94/255,0.12); spread: 0.1 }

                RowLayout {
                    anchors.fill: parent; anchors.margins: 16; spacing: 16

                    // Lock badge
                    Rectangle {
                        width: 52; height: 52; radius: 12
                        Layout.alignment: Qt.AlignVCenter
                        color: Qt.rgba(244/255,63/255,94/255,0.15)
                        border.color: Qt.rgba(244/255,63/255,94/255,0.4); border.width: 1
                        Text { anchors.centerIn: parent; text: "🔒"; font.pixelSize: 22 }
                    }

                    Column {
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 4
                        Text {
                            text: "EXAM IN PROGRESS — " + examController.activeLessonName.replace("_", " ")
                            color: "#ffffff"; font.family: "Segoe UI"; font.pixelSize: 18; font.bold: true; font.letterSpacing: 0.4
                        }
                        Text {
                            text: "The dashboard is locked until you submit or time runs out."
                            color: Qt.rgba(255,255,255,0.4); font.family: "Segoe UI"; font.pixelSize: 11
                        }
                    }

                    Item { Layout.fillWidth: true }

                    // Countdown badge - turns red under 5 minutes remaining.
                    Rectangle {
                        width: 138; height: 54; radius: 12
                        Layout.alignment: Qt.AlignVCenter
                        color: examController.remainingSeconds <= 300 ? Qt.rgba(244/255,63/255,94/255,0.16) : Qt.rgba(6/255,182/255,212/255,0.12)
                        border.color: examController.remainingSeconds <= 300 ? "#f43f5e" : "#06b6d4"
                        border.width: 1
                        Behavior on color { ColorAnimation { duration: 250 } }

                        SequentialAnimation on opacity {
                            running: examController.remainingSeconds <= 300
                            loops: Animation.Infinite
                            NumberAnimation { from: 1; to: 0.55; duration: 650 }
                            NumberAnimation { from: 0.55; to: 1; duration: 650 }
                        }

                        Column {
                            anchors.centerIn: parent; spacing: 2
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: examController.formattedRemaining
                                color: examController.remainingSeconds <= 300 ? "#f43f5e" : "#06b6d4"
                                font.family: "Consolas"; font.pixelSize: 24; font.bold: true
                            }
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: "TIME REMAINING"
                                color: Qt.rgba(255,255,255,0.35); font.pixelSize: 8; font.letterSpacing: 1
                            }
                        }
                    }
                }
            }

            // ── Load error banner ───────────────────────────────────────
            Rectangle {
                width: parent.width; height: 44; radius: 10
                visible: examController.loadError.length > 0
                color: Qt.rgba(244/255,63/255,94/255,0.12); border.color: "#f43f5e"; border.width: 1
                Text {
                    anchors.centerIn: parent
                    text: "⚠  Could not load questions: " + examController.loadError
                    color: "#f43f5e"; font.family: "Segoe UI"; font.pixelSize: 12
                }
            }

            // ── Loading spinner ──────────────────────────────────────────
            Row {
                visible: examController.loadingQuestions
                spacing: 10
                anchors.horizontalCenter: parent.horizontalCenter
                BusyIndicator { running: examController.loadingQuestions; width: 22; height: 22 }
                Text {
                    text: "Loading questions…"; color: Qt.rgba(255,255,255,0.55)
                    font.family: "Segoe UI"; anchors.verticalCenter: parent.verticalCenter
                }
            }

            // ── Questions ────────────────────────────────────────────────
            ScrollView {
                width: parent.width
                height: parent.height - 84 - 20 - 66 - 20
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                visible: !examController.loadingQuestions && examController.questions.length > 0

                Column {
                    width: root.width - 80
                    spacing: 16

                    Repeater {
                        model: examController.questions

                        delegate: Rectangle {
                            id: qCard
                            width: parent.width
                            height: qColumn.implicitHeight + 32
                            radius: 14
                            color: Qt.rgba(255,255,255,0.035)
                            border.color: Qt.rgba(255,255,255,0.1); border.width: 1

                            // Locally-scoped selection state for this single
                            // question. Re-created fresh whenever the
                            // Repeater's model changes (new quiz), so it
                            // never leaks state between exams.
                            property string selectedAnswer: ""
                            // Captured once from the outer (question-level) modelData,
                            // before any nested Repeater below shadows that name with
                            // its own (option-level) modelData.
                            property string questionId: modelData.id

                            Column {
                                id: qColumn
                                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                anchors.margins: 16
                                spacing: 12

                                Row {
                                    width: parent.width; spacing: 10
                                    Rectangle {
                                        width: 24; height: 24; radius: 6
                                        anchors.verticalCenter: parent.verticalCenter
                                        color: Qt.rgba(139/255,92/255,246/255,0.18)
                                        border.color: Qt.rgba(139/255,92/255,246/255,0.4); border.width: 1
                                        Text {
                                            anchors.centerIn: parent; text: index + 1
                                            color: "#a78bfa"; font.pixelSize: 10; font.bold: true; font.family: "Consolas"
                                        }
                                    }
                                    Text {
                                        width: parent.width - 34
                                        text: modelData.questionText
                                        color: "#ffffff"; font.family: "Segoe UI"; font.pixelSize: 14; font.bold: true
                                        wrapMode: Text.WordWrap
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                }

                                // MCQ — options is a JSON string array from the backend.
                                Flow {
                                    width: parent.width
                                    spacing: 10
                                    visible: modelData.questionType === "MCQ"

                                    Repeater {
                                        model: modelData.options
                                        delegate: Rectangle {
                                            id: mcqOpt
                                            width: Math.max(130, optText.implicitWidth + 32); height: 40; radius: 10
                                            property bool isSelected: qCard.selectedAnswer === modelData
                                            color: isSelected ? Qt.rgba(139/255,92/255,246/255,0.28) : (mcqMouse.containsMouse ? Qt.rgba(255,255,255,0.09) : Qt.rgba(255,255,255,0.05))
                                            border.color: isSelected ? "#a78bfa" : Qt.rgba(255,255,255,0.15)
                                            border.width: isSelected ? 1.5 : 1
                                            Behavior on color { ColorAnimation { duration: 130 } }
                                            Behavior on border.color { ColorAnimation { duration: 130 } }
                                            Text {
                                                id: optText
                                                anchors.centerIn: parent
                                                text: modelData
                                                color: mcqOpt.isSelected ? "#ffffff" : Qt.rgba(255,255,255,0.75)
                                                font.family: "Segoe UI"; font.pixelSize: 12; font.bold: mcqOpt.isSelected
                                            }
                                            MouseArea {
                                                id: mcqMouse
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                enabled: !examController.submitting
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: {
                                                    qCard.selectedAnswer = modelData
                                                    examController.setAnswer(qCard.questionId, modelData)
                                                }
                                            }
                                        }
                                    }
                                }

                                // TRUE / FALSE
                                Row {
                                    spacing: 10
                                    visible: modelData.questionType === "TRUE_FALSE"

                                    Repeater {
                                        model: ["True", "False"]
                                        delegate: Rectangle {
                                            id: tfOpt
                                            width: 110; height: 40; radius: 10
                                            property bool isSelected: qCard.selectedAnswer === modelData
                                            color: isSelected ? Qt.rgba(139/255,92/255,246/255,0.28) : (tfMouse.containsMouse ? Qt.rgba(255,255,255,0.09) : Qt.rgba(255,255,255,0.05))
                                            border.color: isSelected ? "#a78bfa" : Qt.rgba(255,255,255,0.15)
                                            border.width: isSelected ? 1.5 : 1
                                            Behavior on color { ColorAnimation { duration: 130 } }
                                            Behavior on border.color { ColorAnimation { duration: 130 } }
                                            Text {
                                                anchors.centerIn: parent
                                                text: modelData
                                                color: tfOpt.isSelected ? "#ffffff" : Qt.rgba(255,255,255,0.75)
                                                font.family: "Segoe UI"; font.pixelSize: 12; font.bold: tfOpt.isSelected
                                            }
                                            MouseArea {
                                                id: tfMouse
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                enabled: !examController.submitting
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: {
                                                    qCard.selectedAnswer = modelData
                                                    examController.setAnswer(qCard.questionId, modelData)
                                                }
                                            }
                                        }
                                    }
                                }

                                // SHORT ANSWER
                                Rectangle {
                                    width: parent.width; height: 40; radius: 10
                                    visible: modelData.questionType === "SHORT_ANSWER"
                                    color: Qt.rgba(255,255,255,0.05)
                                    border.color: shortInput.activeFocus ? "#a78bfa" : Qt.rgba(255,255,255,0.15)
                                    border.width: 1
                                    Behavior on border.color { ColorAnimation { duration: 150 } }

                                    TextInput {
                                        id: shortInput
                                        anchors.fill: parent; anchors.margins: 12
                                        color: "#ffffff"; font.family: "Segoe UI"; font.pixelSize: 13
                                        enabled: !examController.submitting
                                        Text {
                                            text: "Type your answer…"
                                            color: Qt.rgba(255,255,255,0.25); font.pixelSize: 13; font.family: "Segoe UI"
                                            visible: !shortInput.text; anchors.verticalCenter: parent.verticalCenter
                                        }
                                        onTextChanged: {
                                            qCard.selectedAnswer = text
                                            examController.setAnswer(qCard.questionId, text)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // ── Submit bar ───────────────────────────────────────────────
            Item {
                width: parent.width; height: 66

                Rectangle {
                    id: submitBtn
                    width: 260; height: 56; radius: 12
                    anchors.horizontalCenter: parent.horizontalCenter
                    property bool hov: false
                    property bool isEnabled: !examController.submitting && !examController.loadingQuestions
                    color: !isEnabled ? Qt.rgba(255,255,255,0.04)
                        : (hov ? Qt.rgba(244/255,63/255,94/255,0.22) : Qt.rgba(244/255,63/255,94/255,0.12))
                    border.color: !isEnabled ? Qt.rgba(255,255,255,0.12)
                        : (hov ? "#f43f5e" : Qt.rgba(244/255,63/255,94/255,0.45))
                    border.width: 1
                    Behavior on color { ColorAnimation { duration: 150 } }
                    Behavior on border.color { ColorAnimation { duration: 150 } }

                    Rectangle {
                        width: parent.width - 2; height: 1; radius: 1
                        anchors.top: parent.top; anchors.topMargin: 1
                        anchors.horizontalCenter: parent.horizontalCenter
                        visible: submitBtn.isEnabled
                        color: Qt.rgba(244/255,63/255,94/255, submitBtn.hov ? 0.6 : 0.3)
                    }

                    Row {
                        anchors.centerIn: parent; spacing: 10
                        Text {
                            text: examController.submitting ? "SUBMITTING…" : "SUBMIT EXAM"
                            color: submitBtn.isEnabled ? "#ffffff" : Qt.rgba(255,255,255,0.3)
                            font.family: "Segoe UI"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2
                        }
                        Text {
                            text: "→"; visible: !examController.submitting
                            color: submitBtn.isEnabled ? "#f43f5e" : Qt.rgba(255,255,255,0.2)
                            font.pixelSize: 16; font.bold: true
                        }
                    }

                    MouseArea {
                        anchors.fill: parent; hoverEnabled: true
                        enabled: submitBtn.isEnabled
                        cursorShape: Qt.PointingHandCursor
                        onEntered: submitBtn.hov = true
                        onExited: submitBtn.hov = false
                        onClicked: examController.submitNow()
                    }
                }

                Text {
                    anchors.top: submitBtn.bottom; anchors.topMargin: 8
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: examController.submitting
                    text: "Please wait — do not close the app."
                    color: Qt.rgba(255,255,255,0.45); font.family: "Segoe UI"; font.pixelSize: 11
                }
            }
        }
    }

    // ═════════════════════════════════════════════════════════════════
    // FINISHED / LOCKED STATE (shown after auto- or manual submission,
    // or immediately if the student already had a graded submission)
    // ═════════════════════════════════════════════════════════════════
    Item {
        anchors.fill: parent
        visible: examController.examFinished

        Rectangle {
            anchors.centerIn: parent
            width: 480; height: resultCol.implicitHeight + 56; radius: 20
            color: Qt.rgba(255,255,255,0.045)
            border.color: Qt.rgba(16/255,185/255,129/255,0.35); border.width: 1
            layer.enabled: true
            layer.effect: Glow { radius: 22; samples: 25; color: Qt.rgba(16/255,185/255,129/255,0.15); spread: 0.12 }

            Column {
                id: resultCol
                anchors.centerIn: parent
                spacing: 20
                width: parent.width - 64

                Rectangle {
                    width: 64; height: 64; radius: 32
                    anchors.horizontalCenter: parent.horizontalCenter
                    color: Qt.rgba(16/255,185/255,129/255,0.15)
                    border.color: "#10b981"; border.width: 1
                    Text { anchors.centerIn: parent; text: "✓"; color: "#10b981"; font.pixelSize: 28; font.bold: true }
                }

                Text {
                    text: "Exam Submitted"
                    color: "#ffffff"; font.family: "Segoe UI"; font.pixelSize: 22; font.bold: true
                    anchors.horizontalCenter: parent.horizontalCenter
                }
                Text {
                    text: examController.lastResultSummary
                    color: Qt.rgba(255,255,255,0.65); font.family: "Segoe UI"; font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    lineHeight: 1.4
                }

                Item {
                    width: parent.width; height: 48
                    Rectangle {
                        id: dismissBtn
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: 220; height: 46; radius: 12
                        property bool hov: false
                        color: hov ? Qt.rgba(16/255,185/255,129/255,0.22) : Qt.rgba(16/255,185/255,129/255,0.12)
                        border.color: hov ? "#10b981" : Qt.rgba(16/255,185/255,129/255,0.4)
                        border.width: 1
                        Behavior on color { ColorAnimation { duration: 150 } }
                        Behavior on border.color { ColorAnimation { duration: 150 } }
                        Text {
                            anchors.centerIn: parent; text: "RETURN TO DASHBOARD"
                            color: "#10b981"; font.family: "Segoe UI"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1
                        }
                        MouseArea {
                            anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onEntered: dismissBtn.hov = true
                            onExited: dismissBtn.hov = false
                            onClicked: examController.dismissFinishedScreen()
                        }
                    }
                }
            }
        }
    }
}
