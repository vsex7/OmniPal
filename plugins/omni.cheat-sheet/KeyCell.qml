pragma ComponentBehavior: Bound
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "CheatSheetData.js" as SheetData

// Reusable cell renderer for tactile keycaps inside a matrix cell.
Item {
  id: cellRoot
  property string comboText: ""
  property string cellMode: "windows"
  property bool isActiveCol: false
  property bool rowHighlighted: false
  property bool modsActive: false
  property var liveMods: ({})
  property color accent: Commons.Color.menu.selectedText
  property color foreground: Commons.Color.menu.text
  property color activeColTint: "transparent"
  property string fontFamily: Style.font.menuFamily

  readonly property bool cellLive: cellRoot.modsActive && cellRoot.isActiveCol
    && SheetData.matchesComboModifiers(cellRoot.comboText, cellRoot.liveMods)

  implicitHeight: comboFlow.visible ? comboFlow.implicitHeight : dashLabel.implicitHeight

  Rectangle {
    anchors.fill: parent
    color: cellRoot.cellLive
      ? Util.alpha(cellRoot.accent, 0.11)
      : (cellRoot.isActiveCol ? cellRoot.activeColTint : "transparent")
  }

  Text {
    id: dashLabel
    visible: cellRoot.comboText === ""
    anchors.left: parent.left
    anchors.leftMargin: Style.space(10)
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    text: "—"
    color: cellRoot.foreground
    opacity: 0.35
    font.family: cellRoot.fontFamily
    font.pixelSize: Style.font.body
  }

  Flow {
    id: comboFlow
    visible: cellRoot.comboText !== ""
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.leftMargin: Style.space(10)
    anchors.rightMargin: Style.space(10)
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.space(4)

    Repeater {
      model: SheetData.splitCombo(cellRoot.comboText)

      delegate: Item {
        id: tokenItem
        required property var modelData
        readonly property string tokenText: String(tokenItem.modelData)
        readonly property bool isSlash: tokenText === "/"
        readonly property bool capLive: !isSlash && cellRoot.cellLive
          && SheetData.isModifierActive(tokenText, cellRoot.liveMods)

        width: isSlash ? slashText.implicitWidth + Style.space(2) : keyCap.width
        height: keyCap.height

        Text {
          id: slashText
          visible: tokenItem.isSlash
          anchors.centerIn: parent
          textFormat: Text.PlainText
          text: "/"
          color: cellRoot.foreground
          opacity: 0.45
          font.family: cellRoot.fontFamily
          font.pixelSize: Style.font.body
        }

        BorderSurface {
          id: keyCap
          visible: !tokenItem.isSlash
          width: keyLabel.implicitWidth + Style.spacing.controlPaddingX * 2
          height: Math.max(Style.space(21), Style.font.body + Style.spacing.controlPaddingY)
          radius: Style.cornerRadius
          color: tokenItem.capLive
            ? Util.alpha(cellRoot.accent, 0.26)
            : (cellRoot.cellLive
                ? Util.alpha(cellRoot.accent, 0.14)
                : (cellRoot.isActiveCol ? Util.alpha(cellRoot.accent, 0.09) : Style.normalFillFor(cellRoot.foreground, cellRoot.accent)))
          borderSpec: (tokenItem.capLive || cellRoot.cellLive || cellRoot.isActiveCol)
            ? Border.controlSpec("selected", cellRoot.foreground, cellRoot.accent)
            : Border.controlSpec("normal", cellRoot.foreground, cellRoot.accent)

          Text {
            id: keyLabel
            textFormat: Text.PlainText
            anchors.centerIn: parent
            text: SheetData.formatKeyCap(tokenItem.tokenText, cellRoot.cellMode)
            color: (tokenItem.capLive || cellRoot.cellLive || (cellRoot.rowHighlighted && cellRoot.isActiveCol) || cellRoot.isActiveCol)
              ? cellRoot.accent : cellRoot.foreground
            font.family: cellRoot.fontFamily
            font.pixelSize: Style.font.body
          }
        }
      }
    }
  }
}
