pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons

// 浮动梯田窗口右上角外侧的程序图标胶囊 (WlrLayer.Bottom)
// 仅在窗口与桌面的交界外侧显示，不遮挡任何上层窗口内容；点击聚焦切窗。
PanelWindow {
  id: panel

  property var service: null
  property var badge: null

  readonly property int badgeSize: 42
  readonly property bool focused: Boolean(badge && badge.focused)
  readonly property bool hovered: badgeMouse.containsMouse
  readonly property string labelText: badge ? String(badge.shortTitle || "") : ""

  visible: !!badge
  color: "transparent"
  surfaceFormat.opaque: false
  exclusionMode: ExclusionMode.Ignore
  WlrLayershell.namespace: "omnipal-cascade-badge"
  WlrLayershell.layer: WlrLayer.Bottom
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

  anchors {
    top: true
    left: true
  }

  // qmllint disable unresolved-type unqualified
  margins {
    left: panel.badge ? panel.badge.x : 0
    top: panel.badge ? panel.badge.y : 0
  }
  // qmllint enable unresolved-type unqualified

  implicitWidth: panel.badge ? Math.max(panel.badgeSize, Number(panel.badge.maxExpandWidth || panel.badgeSize)) : panel.badgeSize
  implicitHeight: panel.badgeSize

  mask: Region {
    item: pill
  }

  Rectangle {
    id: pill

    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    height: panel.badgeSize
    width: (panel.hovered && panel.labelText.length > 0 && panel.implicitWidth > panel.badgeSize + 28)
      ? Math.min(panel.implicitWidth, panel.badgeSize + titleText.implicitWidth + 18)
      : panel.badgeSize

    Behavior on width {
      enabled: !Style.reduceMotion
      NumberAnimation {
        duration: 130
        easing.type: Easing.OutCubic
      }
    }

    radius: Style.cornerRadius > 0 ? Math.min(Style.cornerRadius, 12) : 10
    color: Util.alpha(Commons.Color.popups.background, (panel.hovered || panel.focused) ? 0.94 : 0.84)
    border.width: 1
    border.color: (panel.focused || panel.hovered) ? Commons.Color.accent : Commons.Color.popups.border
    clip: true

    Item {
      id: iconBox
      anchors.left: parent.left
      anchors.top: parent.top
      width: panel.badgeSize
      height: panel.badgeSize

      Image {
        anchors.centerIn: parent
        width: 28
        height: 28
        sourceSize: Qt.size(56, 56)
        smooth: true
        mipmap: true
        asynchronous: true
        source: panel.badge ? String(panel.badge.iconSource || "") : ""
      }
    }

    Text {
      id: titleText
      anchors.left: parent.left
      anchors.leftMargin: panel.badgeSize + 2
      anchors.right: parent.right
      anchors.rightMargin: 12
      anchors.verticalCenter: parent.verticalCenter
      visible: panel.hovered && panel.labelText.length > 0 && pill.width > panel.badgeSize + 16
      text: panel.labelText
      textFormat: Text.PlainText
      elide: Text.ElideRight
      font.pixelSize: Style.font.bodySmall
      color: Commons.Color.popups.text
    }

    MouseArea {
      id: badgeMouse
      anchors.fill: parent
      acceptedButtons: Qt.LeftButton
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: {
        if (panel.service && panel.badge && panel.badge.address) {
          panel.service.focusWindow(panel.badge.address)
        }
      }
    }
  }
}
