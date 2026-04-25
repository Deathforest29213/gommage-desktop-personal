import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Controls.Basic 2.15 as Basic
import QtQuick.Layouts 1.15

Item {
    id: root
    width: parent ? parent.width : drawerBridge.panelWidth
    height: parent ? parent.height : 800
    property real slideDistance: Math.max(0, width - drawerBridge.panelWidth)
    property real slideOffset: drawerBridge.open ? 0 : slideDistance
    property int fieldHeight: 56
    property int fieldRadius: 6
    property int panelRadius: 14
    property int floatedLabelY: 6
    property int restingLabelY: 17
    property int floatedTopMargin: 16
    property int fieldTextSize: 14
    property int labelTextSize: 14
    property int floatedLabelTextSize: 12
    property int fieldTextLeftInset: 8
    property color familyHoverColor: "#140EA5E9"
    property color familySelectedColor: "#26198ECD"

    function familyDescriptionAt(index) {
        if (index < 0 || index >= drawerBridge.families.length) {
            return ""
        }
        const option = drawerBridge.families[index]
        return option && option.description ? String(option.description) : ""
    }

    function showHelpTooltip(text, item, offsetX, offsetY) {
        if (!text || !item) {
            hideHelpTooltip()
            return
        }
        helpTooltipText.text = text
        const mapped = item.mapToItem(root, offsetX, offsetY)
        helpTooltip.x = Math.max(12, Math.min(root.width - helpTooltip.width - 12, mapped.x))
        helpTooltip.y = Math.max(12, Math.min(root.height - helpTooltip.height - 12, mapped.y))
        helpTooltip.open()
    }

    function hideHelpTooltip() {
        helpTooltip.close()
        helpTooltipText.text = ""
    }

    function prepareForClose() {
        focusSink.forceActiveFocus()
        familyPopup.close()
        hideHelpTooltip()
    }

    onSlideOffsetChanged: {
        if (slideOffset > 0 && familyPopup.visible) {
            familyPopup.close()
        }
    }

    function positionFamilyPopup() {
        const mapped = familyFieldShell.mapToItem(root, 0, familyFieldShell.height + 6)
        familyPopup.x = Math.max(12, Math.min(root.width - familyPopup.width - 12, mapped.x))
        familyPopup.y = Math.max(12, Math.min(root.height - familyPopup.height - 12, mapped.y))
    }

    Item {
        id: focusSink
        width: 0
        height: 0
        visible: false
        focus: false
    }

    component DrawerField: Rectangle {
        id: fieldRoot
        property string labelText: ""
        property string fieldValue: ""
        property string placeholderText: ""
        property bool fieldEnabled: true
        signal textEdited(string value)
        property bool hasStoredValue: fieldRoot.fieldValue.length > 0
        property bool floated: textInput.activeFocus || textInput.text.length > 0 || (drawerBridge.maskFieldValues && hasStoredValue)

        Layout.fillWidth: true
        radius: root.fieldRadius
        color: drawerBridge.inputBg
        border.width: 1
        border.color: drawerBridge.inputBorder
        implicitHeight: root.fieldHeight

        Label {
            id: floatingLabel
            x: 16
            y: fieldRoot.floated ? root.floatedLabelY : root.restingLabelY
            text: fieldRoot.labelText
            color: fieldRoot.floated ? drawerBridge.textPrimary : drawerBridge.textSecondary
            font.pixelSize: fieldRoot.floated ? root.floatedLabelTextSize : root.labelTextSize
            font.bold: false
            opacity: fieldRoot.floated ? 1.0 : 0.7

            Behavior on y {
                NumberAnimation {
                    duration: 160
                    easing.type: Easing.OutCubic
                }
            }

            Behavior on opacity {
                NumberAnimation {
                    duration: 160
                    easing.type: Easing.OutCubic
                }
            }

            Behavior on font.pixelSize {
                NumberAnimation {
                    duration: 160
                    easing.type: Easing.OutCubic
                }
            }
        }

        Basic.TextField {
            id: textInput
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            anchors.topMargin: fieldRoot.floated ? root.floatedTopMargin : 0
            anchors.bottomMargin: 6
            text: drawerBridge.maskFieldValues ? "" : fieldRoot.fieldValue
            enabled: fieldRoot.fieldEnabled
            placeholderText: fieldRoot.floated ? fieldRoot.placeholderText : ""
            color: drawerBridge.textPrimary
            selectedTextColor: drawerBridge.textOnAccent
            selectionColor: drawerBridge.accent
            placeholderTextColor: drawerBridge.textSecondary
            font.pixelSize: root.fieldTextSize
            leftPadding: root.fieldTextLeftInset
            rightPadding: 0
            topPadding: 0
            bottomPadding: 0
            background: Item { }

            Behavior on anchors.topMargin {
                NumberAnimation {
                    duration: 160
                    easing.type: Easing.OutCubic
                }
            }

            onTextEdited: fieldRoot.textEdited(text)
        }
    }

    Rectangle {
        id: panel
        x: root.slideOffset
        y: 0
        width: drawerBridge.panelWidth
        height: parent.height
        radius: root.panelRadius
        color: drawerBridge.panel
        border.width: 1
        border.color: drawerBridge.panelBorder
        clip: true

        Behavior on x {
            NumberAnimation {
                duration: 320
                easing.type: Easing.OutCubic
            }
        }

        MouseArea {
            anchors.fill: parent
            z: 100
            acceptedButtons: Qt.LeftButton
            propagateComposedEvents: true

            onPressed: function(mouse) {
                focusSink.forceActiveFocus()
                root.hideHelpTooltip()
                mouse.accepted = false
            }
        }

        ScrollView {
            anchors.fill: parent
            anchors.margins: 26
            clip: true

            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            contentWidth: availableWidth

            ColumnLayout {
                width: parent.width
                spacing: 18

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4

                    Label {
                        text: drawerBridge.title
                        color: drawerBridge.textPrimary
                        font.pixelSize: 16
                        font.bold: true
                    }

                    Label {
                        text: drawerBridge.subtitle
                        color: drawerBridge.textSecondary
                        font.pixelSize: 12
                        font.bold: false
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: drawerBridge.showBarcode
                    spacing: 10

                DrawerField {
                    Layout.fillWidth: true
                    labelText: "Codigo de barras"
                    placeholderText: "Opcional"
                        fieldValue: drawerBridge.barcode
                        fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                        onTextEdited: drawerBridge.updateField("barcode", value)
                    }

                    Basic.Button {
                        text: "Escanear"
                        visible: drawerBridge.showBarcode
                        enabled: drawerBridge.formEnabled && !drawerBridge.busy
                        leftPadding: 18
                        rightPadding: 18
                        topPadding: 13
                        bottomPadding: 13
                        onClicked: drawerBridge.requestScan()

                        contentItem: Text {
                            text: parent.text
                            color: drawerBridge.textOnAccent
                            font.pixelSize: 14
                            font.bold: true
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }

                        background: Rectangle {
                            radius: 16
                            color: drawerBridge.accent
                        }
                    }
                }

                DrawerField {
                    labelText: "Nombre del producto"
                    fieldValue: drawerBridge.name
                    fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                    onTextEdited: drawerBridge.updateField("name", value)
                }

                DrawerField {
                    labelText: "Fabricante"
                    fieldValue: drawerBridge.manufacturer
                    fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                    onTextEdited: drawerBridge.updateField("manufacturer", value)
                }

                Rectangle {
                    id: familyFieldShell
                    Layout.fillWidth: true
                    radius: root.fieldRadius
                    color: drawerBridge.inputBg
                    border.width: 1
                    border.color: drawerBridge.inputBorder
                    implicitHeight: root.fieldHeight
                    property bool floated: familyPopup.visible || drawerBridge.selectedFamilyIndex >= 0

                    Label {
                        id: familyLabel
                        x: 16
                        y: parent.floated ? root.floatedLabelY : root.restingLabelY
                        text: "Familia"
                        color: parent.floated ? drawerBridge.textPrimary : drawerBridge.textSecondary
                        font.pixelSize: parent.floated ? root.floatedLabelTextSize : root.labelTextSize
                        font.bold: false
                        opacity: parent.floated ? 1.0 : 0.7

                        Behavior on y {
                            NumberAnimation {
                                duration: 160
                                easing.type: Easing.OutCubic
                            }
                        }

                        Behavior on opacity {
                            NumberAnimation {
                                duration: 160
                                easing.type: Easing.OutCubic
                            }
                        }

                        Behavior on font.pixelSize {
                            NumberAnimation {
                                duration: 160
                                easing.type: Easing.OutCubic
                            }
                        }
                    }

                    Item {
                        id: familyCombo
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        anchors.topMargin: parent.floated ? root.floatedTopMargin : 0
                        anchors.bottomMargin: 6
                        enabled: drawerBridge.formEnabled && !drawerBridge.busy
                        property bool hovered: familyComboArea.containsMouse
                        property string currentDescription: root.familyDescriptionAt(drawerBridge.selectedFamilyIndex)
                        onHoveredChanged: {
                            if (hovered && !familyPopup.visible && currentDescription.length > 0) {
                                root.showHelpTooltip(currentDescription, familyCombo, Math.max(16, familyCombo.width - 220), familyCombo.height + 8)
                            } else if (!familyPopup.visible) {
                                root.hideHelpTooltip()
                            }
                        }

                        Behavior on anchors.topMargin {
                            NumberAnimation {
                                duration: 160
                                easing.type: Easing.OutCubic
                            }
                        }

                        Text {
                            anchors.left: parent.left
                            anchors.right: familyIndicator.left
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: root.fieldTextLeftInset
                            text: drawerBridge.selectedFamilyIndex >= 0
                                ? drawerBridge.families[drawerBridge.selectedFamilyIndex].name
                                : ""
                            color: drawerBridge.selectedFamilyIndex >= 0
                                ? (drawerBridge.maskFieldValues ? "transparent" : drawerBridge.textPrimary)
                                : "transparent"
                            font.pixelSize: root.fieldTextSize
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }

                        Canvas {
                            id: familyIndicator
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            width: 18
                            height: 12

                            onPaint: {
                                const ctx = getContext("2d")
                                ctx.reset()
                                ctx.strokeStyle = drawerBridge.textPrimary
                                ctx.lineWidth = 2
                                ctx.lineCap = "round"
                                ctx.beginPath()
                                ctx.moveTo(2, 3)
                                ctx.lineTo(9, familyPopup.visible ? 4 : 10)
                                ctx.lineTo(16, 3)
                                ctx.stroke()
                            }
                        }

                        MouseArea {
                            id: familyComboArea
                            anchors.fill: parent
                            enabled: familyCombo.enabled
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (familyPopup.visible) {
                                    familyPopup.close()
                                } else {
                                    root.positionFamilyPopup()
                                    familyPopup.open()
                                }
                            }
                        }
                    }
                }

                Repeater {
                    model: drawerBridge.attributes

                    delegate: DrawerField {
                        required property var modelData
                        labelText: modelData.label + (modelData.required ? " *" : "")
                        fieldValue: modelData.value
                        fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                        onTextEdited: drawerBridge.updateAttributeValue(modelData.key, value)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    DrawerField {
                        Layout.fillWidth: true
                        labelText: "Cantidad base"
                        fieldValue: drawerBridge.quantity
                        fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                        onTextEdited: drawerBridge.updateField("quantity", value)
                    }

                    DrawerField {
                        Layout.fillWidth: true
                        labelText: "Unidad (caja, frasco, etc.)"
                        fieldValue: drawerBridge.unit
                        fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                        onTextEdited: drawerBridge.updateField("unit", value)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    DrawerField {
                        Layout.preferredWidth: parent.width * 0.46
                        labelText: "Stock minimo"
                        placeholderText: "Opcional"
                        fieldValue: drawerBridge.critical
                        fieldEnabled: drawerBridge.formEnabled && !drawerBridge.busy
                        onTextEdited: drawerBridge.updateField("critical", value)
                    }

                    Item {
                        Layout.fillWidth: true
                    }
                }

                Label {
                    visible: !drawerBridge.formEnabled && drawerBridge.kind === "edit"
                    text: "Cargando datos del insumo..."
                    color: drawerBridge.textSecondary
                    font.pixelSize: 12
                }

                Basic.Button {
                    Layout.fillWidth: true
                    text: drawerBridge.busy ? "Guardando..." : drawerBridge.submitText
                    enabled: drawerBridge.submitEnabled && !drawerBridge.busy
                    leftPadding: 18
                    rightPadding: 18
                    topPadding: 13
                    bottomPadding: 13
                    onClicked: drawerBridge.requestSubmit()

                    contentItem: Text {
                        text: parent.text
                        color: drawerBridge.textOnAccent
                        font.pixelSize: 14
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }

                    background: Rectangle {
                        radius: 18
                        color: parent.enabled ? drawerBridge.accent : drawerBridge.accentSoft
                        opacity: parent.enabled ? 1.0 : 0.6
                    }
                }

                Item {
                    Layout.fillHeight: true
                }
            }
        }
    }

    MouseArea {
        anchors.fill: parent
        z: -1
        onClicked: {
            focusSink.forceActiveFocus()
            familyPopup.close()
            root.hideHelpTooltip()
        }
    }

    Popup {
        id: familyPopup
        parent: root
        width: familyFieldShell.width
        padding: 6
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: root.positionFamilyPopup()
        onClosed: root.hideHelpTooltip()

        background: Rectangle {
            radius: 6
            color: drawerBridge.inputBg
            border.width: 1
            border.color: drawerBridge.inputBorder
        }

        contentItem: ListView {
            id: familyListView
            clip: true
            implicitHeight: Math.min(contentHeight, 320)
            model: drawerBridge.families
            boundsBehavior: Flickable.StopAtBounds

            delegate: Rectangle {
                id: familyDelegate
                width: ListView.view.width
                height: 40
                property string optionDescription: modelData.description || ""
                property bool hovered: hoverArea.containsMouse
                property bool selected: drawerBridge.selectedFamilyIndex === index
                radius: 6
                color: selected
                    ? root.familySelectedColor
                    : (hovered ? root.familyHoverColor : "transparent")

                Text {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    color: drawerBridge.textPrimary
                    font.pixelSize: root.fieldTextSize
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    text: modelData.name
                }

                MouseArea {
                    id: hoverArea
                    anchors.fill: parent
                    hoverEnabled: true

                    onEntered: {
                        if (familyDelegate.optionDescription.length > 0) {
                            root.showHelpTooltip(
                                familyDelegate.optionDescription,
                                familyDelegate,
                                Math.max(16, familyDelegate.width - 220),
                                6
                            )
                        }
                    }

                    onExited: root.hideHelpTooltip()

                    onClicked: {
                        drawerBridge.selectFamilyIndex(index)
                        familyPopup.close()
                    }
                }
            }
        }
    }

    Popup {
        id: helpTooltip
        parent: root
        modal: false
        focus: false
        padding: 0
        closePolicy: Popup.NoAutoClose
        z: 2000
        width: Math.min(240, helpTooltipText.implicitWidth + 20)
        height: helpTooltipText.implicitHeight + 14

        background: Rectangle {
            radius: 6
            color: drawerBridge.surfaceAlt
            border.width: 1
            border.color: drawerBridge.inputBorder
        }

        contentItem: Text {
            id: helpTooltipText
            leftPadding: 7
            rightPadding: 7
            topPadding: 7
            bottomPadding: 7
            color: drawerBridge.textPrimary
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
    }
}
