import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: root
    anchors.fill: parent
    visible: notificationBridge.open || panel.opacity > 0.001
    property bool scrollTracking: false
    property real scrollStartedAt: 0
    property int scrollFrameCount: 0
    property int scrollEventCount: 0
    property real scrollMin: 0
    property real scrollMax: 0
    property bool wasOpen: false
    property bool animationTracking: false
    property string animationPhase: ""
    property real animationStartedAt: 0
    property int animationFrameCount: 0
    property real animationStartOpacity: 0
    property bool ignoreAnimationStop: false

    function severityColor(severity) {
        if (severity === "high")
            return notificationBridge.danger
        if (severity === "medium")
            return notificationBridge.warning
        if (severity === "low")
            return notificationBridge.success
        return notificationBridge.textMuted
    }

    function beginScroll(y) {
        if (scrollTracking)
            return
        scrollTracking = true
        scrollStartedAt = Date.now()
        scrollFrameCount = 0
        scrollEventCount = 0
        scrollMin = y
        scrollMax = y
    }

    function noteScroll(y) {
        if (!scrollTracking)
            beginScroll(y)
        scrollEventCount += 1
        scrollMin = Math.min(scrollMin, y)
        scrollMax = Math.max(scrollMax, y)
        scrollIdleTimer.restart()
    }

    function finishScroll(scrollRange) {
        if (!scrollTracking)
            return
        scrollIdleTimer.stop()
        const duration = Math.max(1, Date.now() - scrollStartedAt)
        notificationBridge.reportScroll(
            duration,
            scrollFrameCount,
            scrollEventCount,
            scrollMin,
            scrollMax,
            scrollRange
        )
        scrollTracking = false
    }

    function beginAnimation(phase) {
        if (panelAnimation.running) {
            ignoreAnimationStop = true
            panelAnimation.stop()
        }
        animationTracking = true
        animationPhase = phase
        animationStartedAt = Date.now()
        animationFrameCount = 0
        animationStartOpacity = panel.opacity
        panelFadeAnimation.from = panel.opacity
        panelFadeAnimation.to = phase === "open" ? 1 : 0
        panelScaleAnimation.from = panel.scale
        panelScaleAnimation.to = phase === "open" ? 1 : 0.985
        panelAnimation.start()
    }

    function finishAnimation() {
        if (!animationTracking)
            return
        const duration = Math.max(1, Date.now() - animationStartedAt)
        notificationBridge.reportAnimation(
            animationPhase,
            duration,
            animationFrameCount,
            animationStartOpacity,
            panel.opacity
        )
        animationTracking = false
    }

    FrameAnimation {
        running: root.scrollTracking || root.animationTracking
        onTriggered: {
            if (root.scrollTracking)
                root.scrollFrameCount += 1
            if (root.animationTracking)
                root.animationFrameCount += 1
        }
    }

    Timer {
        id: scrollIdleTimer
        interval: 180
        repeat: false
        onTriggered: root.finishScroll(listView.contentHeight - listView.height)
    }

    Connections {
        target: notificationBridge
        function onChanged() {
            if (notificationBridge.open) {
                root.beginAnimation("open")
                root.wasOpen = true
            } else {
                if (root.wasOpen) {
                    root.beginAnimation("close")
                }
                root.wasOpen = false
            }
        }
    }

    Rectangle {
        id: panel
        anchors.fill: parent
        radius: notificationBridge.radiusLg
        color: notificationBridge.surface
        border.color: Qt.rgba(0, 0, 0, 0)
        opacity: 0
        scale: 0.985
        transformOrigin: Item.TopRight
        clip: true

        ParallelAnimation {
            id: panelAnimation
            onStopped: {
                if (root.ignoreAnimationStop) {
                    root.ignoreAnimationStop = false
                    return
                }
                root.finishAnimation()
                if (root.animationPhase === "close")
                    notificationBridge.notifyCloseAnimationFinished()
            }
            OpacityAnimator {
                id: panelFadeAnimation
                target: panel
                duration: 100
                easing.type: Easing.OutCubic
            }
            ScaleAnimator {
                id: panelScaleAnimation
                target: panel
                duration: 100
                easing.type: Easing.OutCubic
            }
        }

        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton
            onClicked: function(mouse) {
                mouse.accepted = true
            }
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                Text {
                    text: "Notificaciones"
                    color: notificationBridge.textPrimary
                    font.family: notificationBridge.fontFamily
                    font.pixelSize: 24
                    font.weight: Font.Bold
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }

                Button {
                    id: markAllButton
                    text: "Marcar todo leído"
                    enabled: !notificationBridge.loading && notificationBridge.unread > 0
                    implicitHeight: 42
                    implicitWidth: 156
                    background: Rectangle {
                        radius: notificationBridge.radiusMd
                        color: markAllButton.hovered ? notificationBridge.surfaceHover : notificationBridge.surface
                        border.color: notificationBridge.borderSubtle
                        border.width: 1
                    }
                    contentItem: Text {
                        text: markAllButton.text
                        color: markAllButton.enabled ? notificationBridge.textPrimary : notificationBridge.textMuted
                        font.family: notificationBridge.fontFamily
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    onClicked: notificationBridge.requestMarkAll()
                }

                Button {
                    id: closeButton
                    text: "Cerrar"
                    implicitHeight: 42
                    implicitWidth: 88
                    background: Rectangle {
                        radius: notificationBridge.radiusMd
                        color: closeButton.hovered ? notificationBridge.surfaceHover : "transparent"
                    }
                    contentItem: Text {
                        text: closeButton.text
                        color: notificationBridge.textSecondary
                        font.family: notificationBridge.fontFamily
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    onClicked: notificationBridge.requestClose()
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 64
                radius: notificationBridge.radiusMd
                color: notificationBridge.surface
                border.color: notificationBridge.borderSubtle
                border.width: 1

                Text {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.leftMargin: 16
                    text: notificationBridge.loading && notificationBridge.itemCount === 0
                          ? "Cargando..."
                          : (notificationBridge.total > 0
                             ? "Total: " + notificationBridge.total + "  |  No leídas: " + notificationBridge.unread
                             : "Sin actividad reciente")
                    color: notificationBridge.textMuted
                    font.family: notificationBridge.fontFamily
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                Text {
                    anchors.centerIn: parent
                    visible: notificationBridge.itemCount === 0
                    text: notificationBridge.loading ? "Cargando notificaciones..." : "No hay notificaciones disponibles."
                    color: notificationBridge.textMuted
                    font.family: notificationBridge.fontFamily
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }

                ListView {
                    id: listView
                    anchors.fill: parent
                    visible: notificationBridge.itemCount > 0
                    model: notificationModel
                    clip: true
                    spacing: 10
                    reuseItems: true
                    boundsBehavior: Flickable.DragAndOvershootBounds
                    flickDeceleration: 2600
                    maximumFlickVelocity: 6500
                    cacheBuffer: 480
                    onMovementStarted: root.beginScroll(contentY)
                    onMovementEnded: root.finishScroll(contentHeight - height)

                    onContentYChanged: {
                        if (notificationBridge.open)
                            root.noteScroll(contentY)
                        if (notificationBridge.loadingMore)
                            return
                        if (contentHeight > height && contentY + height >= contentHeight - 120)
                            notificationBridge.requestLoadMore()
                    }

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                        width: 10
                        contentItem: Rectangle {
                            implicitWidth: 8
                            radius: 5
                            color: notificationBridge.textMuted
                            opacity: 0.35
                        }
                        background: Rectangle {
                            color: "transparent"
                        }
                    }

                    delegate: Rectangle {
                        id: card
                        width: ListView.view.width - 20
                        x: 4
                        implicitHeight: contentColumn.implicitHeight + 24
                        radius: notificationBridge.radiusMd
                        color: unread || cardHover.containsMouse ? notificationBridge.surfaceHover : notificationBridge.surface
                        border.color: unread ? notificationBridge.accent : notificationBridge.borderSubtle
                        border.width: 1

                        MouseArea {
                            id: cardHover
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.NoButton
                        }

                        ColumnLayout {
                            id: contentColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 14
                            spacing: 10

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Rectangle {
                                    visible: unread
                                    Layout.preferredWidth: 8
                                    Layout.preferredHeight: 8
                                    Layout.alignment: Qt.AlignTop
                                    Layout.topMargin: 7
                                    radius: 4
                                    color: notificationBridge.accent
                                }

                                Text {
                                    text: title
                                    color: notificationBridge.textPrimary
                                    font.family: notificationBridge.fontFamily
                                    font.pixelSize: 16
                                    font.weight: Font.Bold
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 2
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Text {
                                    text: timestamp
                                    color: notificationBridge.textMuted
                                    font.family: notificationBridge.fontFamily
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    horizontalAlignment: Text.AlignRight
                                    Layout.minimumWidth: 92
                                }
                            }

                            Text {
                                text: body
                                color: notificationBridge.textSecondary
                                font.family: notificationBridge.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Rectangle {
                                    Layout.preferredWidth: 7
                                    Layout.preferredHeight: 7
                                    radius: 4
                                    color: root.severityColor(severity)
                                }

                                Text {
                                    text: severityLabel
                                    color: notificationBridge.textMuted
                                    font.family: notificationBridge.fontFamily
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    Layout.fillWidth: true
                                }

                                Flow {
                                    Layout.alignment: Qt.AlignRight
                                    spacing: 8

                                    Button {
                                        id: primaryActionButton
                                        visible: primaryActionLabel.length > 0
                                        text: primaryActionLabel
                                        implicitHeight: 32
                                        implicitWidth: Math.max(96, primaryActionText.implicitWidth + 28)
                                        background: Rectangle {
                                            radius: notificationBridge.radiusMd
                                            color: primaryActionButton.hovered ? notificationBridge.surfaceHover : notificationBridge.surface
                                            border.color: notificationBridge.borderSubtle
                                            border.width: 1
                                        }
                                        contentItem: Text {
                                            id: primaryActionText
                                            text: primaryActionButton.text
                                            color: notificationBridge.textPrimary
                                            font.family: notificationBridge.fontFamily
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                        onClicked: notificationBridge.requestItemAction("open", notificationId)
                                    }

                                    Button {
                                        id: auditActionButton
                                        visible: auditActionLabel.length > 0
                                        text: auditActionLabel
                                        implicitHeight: 32
                                        implicitWidth: Math.max(96, auditActionText.implicitWidth + 28)
                                        background: Rectangle {
                                            radius: notificationBridge.radiusMd
                                            color: auditActionButton.hovered ? notificationBridge.surfaceHover : notificationBridge.surface
                                            border.color: notificationBridge.borderSubtle
                                            border.width: 1
                                        }
                                        contentItem: Text {
                                            id: auditActionText
                                            text: auditActionButton.text
                                            color: notificationBridge.textPrimary
                                            font.family: notificationBridge.fontFamily
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                        onClicked: notificationBridge.requestItemAction("audit", notificationId)
                                    }

                                    Button {
                                        id: markReadButton
                                        visible: unread
                                        text: "Marcar leída"
                                        implicitHeight: 32
                                        implicitWidth: Math.max(96, markReadText.implicitWidth + 28)
                                        background: Rectangle {
                                            radius: notificationBridge.radiusMd
                                            color: markReadButton.hovered ? notificationBridge.surfaceHover : notificationBridge.surface
                                            border.color: notificationBridge.borderSubtle
                                            border.width: 1
                                        }
                                        contentItem: Text {
                                            id: markReadText
                                            text: markReadButton.text
                                            color: notificationBridge.textPrimary
                                            font.family: notificationBridge.fontFamily
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                        onClicked: notificationBridge.requestItemAction("mark_read", notificationId)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                visible: notificationBridge.loadingMore
                text: "Cargando más notificaciones..."
                color: notificationBridge.textMuted
                font.family: notificationBridge.fontFamily
                font.pixelSize: 12
                font.weight: Font.DemiBold
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }
}
