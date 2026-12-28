pragma ComponentBehavior: Bound
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Icons.js" as Icons
import "Model.js" as Model
import "I18n.js" as I18n

// OmniPal 窗口贴靠反馈与 Snap Layouts 布局选择器 (omni.snap-feedback)
//
// 双模架构：
// 1. 被动 HUD 模式 (interactive: false)：无焦点、轻量显示目标几何轮廓与像素尺寸，自动淡出。
// 2. 交互布局选择器模式 (interactive: true)：两阶纯键盘/鼠标选择分屏模板与分区。
Item {
  id: root

  readonly property OmniTheme theme: OmniTheme {}

  property string omarchyPath: Quickshell.env("OMARCHY_PATH")
  property var shell: null
  property var manifest: null

  property bool opened: false
  property bool interactive: false
  property string zone: "left"
  property string hoveredZone: ""
  property real passiveOpacity: 1.0
  readonly property string cliPathEnv: (Quickshell.env("HOME") || "/root") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin")

  property string langPath: (Quickshell.env("XDG_CONFIG_HOME") || (Quickshell.env("HOME") + "/.config")) + "/omnipal/language"
  property string langOverride: ""
  readonly property string currentLang: (root.langOverride === "en" || root.langOverride === "zh")
    ? root.langOverride
    : (String(Commons.I18n.language || "").trim().toLowerCase().slice(0, 2) === "zh" ? "zh" : "en")
  function t(text) { return I18n.t(text, root.currentLang) }

  FileView {
    id: langFile
    path: root.langPath
    watchChanges: true
    atomicWrites: true
    printErrors: false
    onLoaded: {
      const txt = (text() || "").trim().toLowerCase()
      if (txt === "en" || txt === "zh") root.langOverride = txt
      else root.langOverride = ""
    }
    onLoadFailed: root.langOverride = ""
    onFileChanged: reload()
  }

  readonly property color snapColor: Commons.Color.accent
  readonly property int hudRadius: Style.cornerRadius
  readonly property int hudBorder: Math.max(1, Style.space(2))
  readonly property color hudBg: Commons.Color.popups.background
  readonly property color hudBorderColor: Commons.Color.popups.border
  readonly property var hudBorderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, root.hudBorder)
  readonly property var flyoutBorderSpec: Border.surfaceSpec("menu", "border", Commons.Color.menu.border, root.hudBorder)

  // 键盘与焦点导航状态
  property int focusedTemplateIndex: -1
  property int focusedSlotIndex: 0

  readonly property string pluginId: (root.manifest && root.manifest.id) || "omni.snap-feedback"

  property var templates: Model.TEMPLATES
  readonly property var effectiveTemplates: (root.templates && root.templates.length > 0) ? root.templates : Model.TEMPLATES

  readonly property var currentReserved: {
    const barRef = root.shell && root.shell.bar ? root.shell.bar : null
    const pos = barRef ? String(barRef.position || "top") : "top"
    const isVert = pos === "left" || pos === "right"
    const sz = isVert
      ? ((Style.bar && Style.bar.sizeVertical > 0) ? Style.bar.sizeVertical : 28)
      : ((Style.bar && Style.bar.sizeHorizontal > 0) ? Style.bar.sizeHorizontal : 34)
    return {
      top: pos === "top" ? sz : 0,
      bottom: pos === "bottom" ? sz : 0,
      left: pos === "left" ? sz : 0,
      right: pos === "right" ? sz : 0
    }
  }
  readonly property int reservedTop: root.currentReserved.top

  property string targetWindowAddress: ""
  property string targetWindowTitle: ""
  property string targetWindowClass: ""
  property int undoDepth: 0
  property var customBox: null

  function ensureTemplatesLoaded() {
    if (!root.templates || root.templates.length === 0) {
      layoutsFile.reload()
      if (!initSchemaProc.running) initSchemaProc.running = true
    }
  }

  function open(payloadJson) {
    let p = ({})
    try { p = JSON.parse(payloadJson || "{}") } catch (e) { p = ({}) }
    root.targetWindowAddress = (p.target_window ? String(p.target_window).trim() : "")
    root.targetWindowTitle = (p.target_title ? String(p.target_title).trim() : "")
    root.targetWindowClass = (p.target_class ? String(p.target_class).trim() : "")
    root.undoDepth = (typeof p.undo_depth === "number" && p.undo_depth > 0)
      ? Math.floor(p.undo_depth)
      : (p.can_undo === true ? 1 : 0)
    root.ensureTemplatesLoaded()

    if (p.interactive === true || p.zone === "layouts" || p.zone === "picker" || (!p.zone && p.interactive !== false)) {
      if (root.opened && root.interactive) {
        root.dismiss()
        return
      }
      fadeAnim.stop()
      dismissTimer.stop()
      root.passiveOpacity = 1.0
      root.interactive = true
      root.customBox = null
      root.hoveredZone = ""
      root.focusedTemplateIndex = -1
      root.focusedSlotIndex = 0
      root.opened = true
      Qt.callLater(function() { keyCatcher.forceActiveFocus() })
    } else {
      root.interactive = false
      root.customBox = (p.custom_box && typeof p.custom_box === "object") ? p.custom_box : null
      root.hoveredZone = ""
      root.focusedTemplateIndex = -1
      root.focusedSlotIndex = 0
      root.zone = (p.zone ? String(p.zone).toLowerCase() : "left")
      root.opened = true
      if (root.theme.reduceMotion) {
        fadeAnim.stop()
        root.passiveOpacity = 1.0
      } else {
        root.passiveOpacity = 0.0
        fadeAnim.restart()
      }
      dismissTimer.restart()
    }
  }

  function close() {
    fadeAnim.stop()
    dismissTimer.stop()
    root.passiveOpacity = 1.0
    root.opened = false
    root.interactive = false
    root.hoveredZone = ""
    root.focusedTemplateIndex = -1
    root.focusedSlotIndex = 0
    root.targetWindowAddress = ""
    root.targetWindowTitle = ""
    root.targetWindowClass = ""
    root.undoDepth = 0
    root.customBox = null
  }

  function dismiss() {
    root.close()
    if (root.shell && typeof root.shell.hide === "function") root.shell.hide(root.pluginId)
  }

  function executeUndo() {
    if (root.undoDepth <= 0) return
    root.executeSnap("undo")
  }

  function executeCascade() {
    const cmd = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "snap", "cascade", "--no-hud"]
    if (typeof Quickshell.execDetached === "function") {
      Quickshell.execDetached(cmd)
    } else {
      dispatchProc.command = cmd
      dispatchProc.running = true
    }
    root.dismiss()
  }

  function executeSnap(targetZone) {
    if (!targetZone) return
    const safePattern = /^[a-zA-Z0-9_.][a-zA-Z0-9_.-]*$/
    const cleanZone = String(targetZone).trim()
    if (!safePattern.test(cleanZone)) return

    const cmd = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "snap", cleanZone]
    if (root.targetWindowAddress) {
      let cleanAddr = String(root.targetWindowAddress).trim()
      if (cleanAddr.indexOf("address:") === 0) cleanAddr = cleanAddr.slice(8)
      if (/^0x[0-9a-fA-F]+$/.test(cleanAddr)) {
        cmd.push(cleanAddr)
      }
    }
    cmd.push("--no-hud")

    if (typeof Quickshell.execDetached === "function") {
      Quickshell.execDetached(cmd)
    } else {
      dispatchProc.command = cmd
      dispatchProc.running = true
    }
    root.dismiss()
  }

  IpcHandler {
    target: "omni.snap-feedback"
    function snap(z: string): void {
      root.open(JSON.stringify({ zone: z, interactive: false }))
    }
    function layouts(): void {
      root.open(JSON.stringify({ interactive: true }))
    }
    function open(payloadJson: string): void {
      root.open(payloadJson)
    }
    function close(): void {
      root.dismiss()
    }
  }

  property string snapLayoutsPath: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/omnipal/snap_layouts.json"
  FileView {
    id: layoutsFile
    path: root.snapLayoutsPath
    watchChanges: true
    atomicWrites: true
    printErrors: false
    onLoaded: {
      Model.loadSchemaJson(text())
      root.templates = Model.TEMPLATES
    }
    onFileChanged: reload()
  }

  Process {
    id: initSchemaProc
    command: ["env", "PATH=" + root.cliPathEnv, "omni-profile", "snap-layouts", "--json"]
    running: false
    stdout: StdioCollector {
      id: schemaCollector
      waitForEnd: true
      onStreamFinished: function() {
        const raw = text
        const str = (raw && raw.trim() !== "") ? raw : (schemaCollector.text ? schemaCollector.text : "")
        if (str && str.trim() !== "") {
          Model.loadSchemaJson(str)
          root.templates = Model.TEMPLATES
        }
      }
    }
  }

  Component.onCompleted: {
    root.ensureTemplatesLoaded()
  }

  Timer {
    id: dismissTimer
    interval: 420
    repeat: false
    onTriggered: {
      if (!root.interactive) root.dismiss()
    }
  }

  Process {
    id: dispatchProc
    command: ["true"]
    running: false
  }

  OverlayWindow {
    id: panel
    shown: root.opened
    shownKeyboardFocus: root.interactive ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None
    WlrLayershell.namespace: "omni-snap-feedback"

    Item {
      id: inputLayer
      anchors.fill: parent
    }
    mask: Region { item: root.interactive ? inputLayer : null }

    // 交互模式暗色全屏遮罩
    Rectangle {
      anchors.fill: parent
      visible: root.interactive
      color: Commons.Color.menu.scrim
      opacity: root.interactive ? 1.0 : 0.0
      Behavior on opacity { NumberAnimation { duration: root.theme.duration(90) } }

      MouseArea {
        anchors.fill: parent
        onClicked: root.dismiss()
      }
    }

    // 全局键盘捕获器（交互模式专用）
    Item {
      id: keyCatcher
      anchors.fill: parent
      focus: root.interactive

      Keys.priority: Keys.BeforeItem
      Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape) {
          if (root.focusedTemplateIndex >= 0) {
            root.focusedTemplateIndex = -1
            root.focusedSlotIndex = 0
            root.hoveredZone = ""
          } else {
            root.dismiss()
          }
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Backspace) {
          if (root.focusedTemplateIndex >= 0) {
            root.focusedTemplateIndex = -1
            root.focusedSlotIndex = 0
            root.hoveredZone = ""
            event.accepted = true
            return
          }
        }

        if (event.key === Qt.Key_U || event.key === Qt.Key_Z) {
          if (root.undoDepth > 0) {
            root.executeUndo()
            event.accepted = true
            return
          }
        }

        if (event.key === Qt.Key_C) {
          root.executeCascade()
          event.accepted = true
          return
        }

        const tplCount = root.effectiveTemplates.length
        if (tplCount === 0) return

        // 数字键 1-6 处理
        const isNumKey = (event.key >= Qt.Key_1 && event.key <= Qt.Key_6)
        if (isNumKey) {
          const num = event.key - Qt.Key_1 + 1

          if (root.focusedTemplateIndex === -1) {
            const tIndex = num - 1
            if (tIndex >= 0 && tIndex < tplCount) {
              root.focusedTemplateIndex = tIndex
              root.focusedSlotIndex = 0
              root.hoveredZone = ""
              event.accepted = true
              return
            }
          } else {
            const curTpl = root.effectiveTemplates[root.focusedTemplateIndex]
            if (curTpl && curTpl.slots) {
              const slotIdx = num - 1
              if (slotIdx >= 0 && slotIdx < curTpl.slots.length) {
                root.executeSnap(curTpl.slots[slotIdx].id)
                event.accepted = true
                return
              } else {
                const jumpIndex = num - 1
                if (jumpIndex >= 0 && jumpIndex < tplCount) {
                  root.focusedTemplateIndex = jumpIndex
                  root.focusedSlotIndex = 0
                  root.hoveredZone = ""
                  event.accepted = true
                  return
                }
              }
            }
          }
        }

        if (event.key === Qt.Key_Left) {
          if (root.focusedTemplateIndex === -1) {
            root.focusedTemplateIndex = 0
            root.focusedSlotIndex = 0
          } else {
            const tplLeft = root.effectiveTemplates[root.focusedTemplateIndex]
            if (tplLeft && tplLeft.slots && tplLeft.slots.length > 0) {
              root.focusedSlotIndex = (root.focusedSlotIndex - 1 + tplLeft.slots.length) % tplLeft.slots.length
            }
          }
          root.hoveredZone = ""
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Right) {
          if (root.focusedTemplateIndex === -1) {
            root.focusedTemplateIndex = 0
            root.focusedSlotIndex = 0
          } else {
            const tplRight = root.effectiveTemplates[root.focusedTemplateIndex]
            if (tplRight && tplRight.slots && tplRight.slots.length > 0) {
              root.focusedSlotIndex = (root.focusedSlotIndex + 1) % tplRight.slots.length
            }
          }
          root.hoveredZone = ""
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Up) {
          if (root.focusedTemplateIndex >= 3) {
            root.focusedTemplateIndex -= 3
            root.focusedSlotIndex = 0
          } else if (root.focusedTemplateIndex === -1) {
            root.focusedTemplateIndex = 0
            root.focusedSlotIndex = 0
          }
          root.hoveredZone = ""
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Down) {
          if (root.focusedTemplateIndex >= 0 && root.focusedTemplateIndex + 3 < tplCount) {
            root.focusedTemplateIndex += 3
            root.focusedSlotIndex = 0
          } else if (root.focusedTemplateIndex === -1) {
            root.focusedTemplateIndex = 0
            root.focusedSlotIndex = 0
          }
          root.hoveredZone = ""
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Backtab || (event.key === Qt.Key_Tab && (event.modifiers & Qt.ShiftModifier))) {
          if (root.focusedTemplateIndex === -1) {
            root.focusedTemplateIndex = tplCount - 1
            root.focusedSlotIndex = 0
          } else if (root.focusedSlotIndex > 0) {
            root.focusedSlotIndex -= 1
          } else {
            root.focusedTemplateIndex = (root.focusedTemplateIndex - 1 + tplCount) % tplCount
            const prevTpl = root.effectiveTemplates[root.focusedTemplateIndex]
            const prevSlots = (prevTpl && prevTpl.slots) ? prevTpl.slots.length : 0
            root.focusedSlotIndex = Math.max(0, prevSlots - 1)
          }
          root.hoveredZone = ""
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Tab) {
          if (root.focusedTemplateIndex === -1) {
            root.focusedTemplateIndex = 0
            root.focusedSlotIndex = 0
          } else {
            const tplTab = root.effectiveTemplates[root.focusedTemplateIndex]
            const slotCount = (tplTab && tplTab.slots) ? tplTab.slots.length : 0
            if (root.focusedSlotIndex + 1 < slotCount) {
              root.focusedSlotIndex += 1
            } else {
              root.focusedTemplateIndex = (root.focusedTemplateIndex + 1) % tplCount
              root.focusedSlotIndex = 0
            }
          }
          root.hoveredZone = ""
          event.accepted = true
          return
        }

        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
          if (root.focusedTemplateIndex >= 0 && root.focusedTemplateIndex < tplCount) {
            const tplEnter = root.effectiveTemplates[root.focusedTemplateIndex]
            if (tplEnter && tplEnter.slots && tplEnter.slots.length > 0) {
              const sIdx = Math.max(0, Math.min(tplEnter.slots.length - 1, root.focusedSlotIndex))
              root.executeSnap(tplEnter.slots[sIdx].id)
              event.accepted = true
              return
            }
          } else {
            root.focusedTemplateIndex = 0
            root.focusedSlotIndex = 0
            root.hoveredZone = ""
            event.accepted = true
            return
          }
        }
      }
    }

    // 屏幕几何落区投影
    Item {
      id: previewContainer
      anchors.fill: parent
      opacity: root.interactive ? 1.0 : root.passiveOpacity

      readonly property string activeTargetZone: {
        if (!root.interactive) return root.zone
        if (root.hoveredZone !== "") return root.hoveredZone
        if (root.focusedTemplateIndex >= 0 && root.focusedTemplateIndex < root.effectiveTemplates.length) {
          const t = root.effectiveTemplates[root.focusedTemplateIndex]
          if (t && t.slots && t.slots.length > 0) {
            const sIdx = Math.max(0, Math.min(t.slots.length - 1, root.focusedSlotIndex))
            return t.slots[sIdx].id
          }
        }
        return ""
      }

      readonly property var activeTemplateSlots: {
        if (!root.interactive || previewContainer.activeTargetZone === "") return []
        return Model.companionZones(root.effectiveTemplates, previewContainer.activeTargetZone, root.focusedTemplateIndex)
      }

      visible: !root.interactive || (root.interactive && previewContainer.activeTargetZone !== "")

      Repeater {
        model: previewContainer.activeTemplateSlots

        delegate: Rectangle {
          id: compBox
          required property var modelData
          readonly property var slotGeom: Model.calculateBox(modelData.id, panel.width, panel.height, 10, root.currentReserved, root.currentLang)
          readonly property bool isCurrentActive: modelData.id === previewContainer.activeTargetZone

          visible: !compBox.isCurrentActive && !slotGeom.unknown
          x: slotGeom.x
          y: slotGeom.y
          width: slotGeom.width
          height: slotGeom.height
          radius: root.hudRadius

          color: "transparent"
          border.width: Math.max(1, Style.normalBorderWidth)
          border.color: root.theme.line
        }
      }

      readonly property var boxGeom: {
        if (!root.interactive && root.customBox) {
          const cw = Math.max(40, Math.round(Number(root.customBox.width) || 200))
          const ch = Math.max(40, Math.round(Number(root.customBox.height) || 120))
          return {
            x: Math.round(Number(root.customBox.x) || 0),
            y: Math.round(Number(root.customBox.y) || 0),
            width: cw,
            height: ch,
            dim: cw + " × " + ch + " px",
            icon: Icons.glyph.restore,
            label: root.t(String(root.customBox.label || "已撤回上一窗口大小")),
            unknown: false
          }
        }
        return Model.calculateBox(activeTargetZone, panel.width, panel.height, 10, root.currentReserved, root.currentLang)
      }

      Rectangle {
        id: highlightBox
        x: previewContainer.boxGeom.x
        y: previewContainer.boxGeom.y
        width: previewContainer.boxGeom.width
        height: previewContainer.boxGeom.height
        radius: root.hudRadius

        color: previewContainer.boxGeom.unknown ? Util.alpha(root.theme.danger, 0.12) : Util.alpha(root.snapColor, 0.12)
        border.width: root.hudBorder
        border.color: previewContainer.boxGeom.unknown ? root.theme.danger : root.snapColor

        BorderSurface {
          id: infoPill
          anchors.centerIn: parent
          width: implicitWidth
          height: implicitHeight
          implicitWidth: pillRow.implicitWidth + Style.spacing.popupPadding * 2 + Border.left(root.hudBorderSpec) + Border.right(root.hudBorderSpec)
          implicitHeight: pillRow.implicitHeight + Style.spacing.popupPadding + Border.top(root.hudBorderSpec) + Border.bottom(root.hudBorderSpec)
          radius: root.hudRadius
          color: root.hudBg
          borderSpec: root.hudBorderSpec

          Row {
            id: pillRow
            anchors.centerIn: parent
            spacing: Style.space(10)

            Text {
              font.family: Style.font.family
              textFormat: Text.PlainText
              anchors.verticalCenter: parent.verticalCenter
              text: previewContainer.boxGeom.unknown ? Icons.glyph.warning : (previewContainer.boxGeom.icon || Icons.glyph.snap)
              font.pixelSize: Style.font.iconLarge || 18
              color: previewContainer.boxGeom.unknown ? root.theme.danger : root.snapColor
            }

            Column {
              anchors.verticalCenter: parent.verticalCenter
              spacing: 2

              Row {
                spacing: Style.space(6)

                Text {
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  text: previewContainer.boxGeom.label || ""
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: root.theme.textStrong
                }

                BorderSurface {
                  visible: !previewContainer.boxGeom.unknown && (previewContainer.boxGeom.dim || "") !== ""
                  anchors.verticalCenter: parent.verticalCenter
                  implicitWidth: dimLabel.implicitWidth + Style.space(10)
                  width: implicitWidth
                  height: dimLabel.implicitHeight + Style.space(4)
                  radius: Style.cornerRadius
                  color: "transparent"
                  borderSpec: Border.controlSpec("normal", root.theme.text, root.snapColor)

                  Text {
                    id: dimLabel
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: previewContainer.boxGeom.dim || ""
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body
                    color: Util.alpha(Color.foreground, 0.85)
                  }
                }
              }

              Text {
                visible: root.interactive && !previewContainer.boxGeom.unknown
                textFormat: Text.PlainText
                text: root.t("按回车、点击或按对应数字直接贴靠")
                font.family: Style.font.family
                font.pixelSize: Style.font.body
                color: Util.alpha(Color.foreground, 0.6)
              }
            }
          }
        }
      }
    }

    // 被动 HUD 淡入淡出动画
    SequentialAnimation {
      id: fadeAnim
      running: false
      NumberAnimation {
        target: root
        property: "passiveOpacity"
        from: 0.0
        to: 1.0
        duration: root.theme.duration(90)
        easing.type: Easing.OutCubic
      }
      PauseAnimation { duration: root.theme.duration(200) }
      NumberAnimation {
        target: root
        property: "passiveOpacity"
        from: 1.0
        to: 0.0
        duration: root.theme.duration(140)
        easing.type: Easing.InQuad
      }
    }

    // 交互模式：Snap Layouts 居中选择器卡片
    Item {
      id: flyoutWrapper
      visible: root.interactive
      anchors.centerIn: parent
      width: Math.min(Style.space(580), parent.width - Style.space(32))
      height: Math.min(Style.space(370), parent.height - Style.space(32))
      opacity: root.interactive ? 1.0 : 0.0
      Behavior on opacity { NumberAnimation { duration: root.theme.duration(140); easing.type: Easing.OutCubic } }

      readonly property real cardRadius: root.hudRadius

      BorderSurface {
        id: flyoutCard
        anchors.fill: parent
        radius: flyoutWrapper.cardRadius
        color: Commons.Color.menu.background
        borderSpec: root.flyoutBorderSpec
        clip: true

        MouseArea {
          anchors.fill: parent
        }

        // ============================================================
        // 头部极简上下文栏
        // ============================================================
        Item {
          id: flyoutHeader
          anchors.top: parent.top
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.margins: Style.space(14)
          anchors.bottomMargin: 0
          height: Style.space(32)

          Row {
            id: headerLeftRow
            anchors.left: parent.left
            anchors.right: stepBadgeOuter.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(8)
            clip: true

            Text {
              id: headerIcon
              anchors.verticalCenter: parent.verticalCenter
              font.family: Style.font.family
              textFormat: Text.PlainText
              text: Icons.glyph.snap
              font.pixelSize: Style.font.body
              color: root.theme.text
            }

            Text {
              id: headerTitle
              textFormat: Text.PlainText
              text: root.t("贴靠布局")
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              color: root.theme.textStrong
              anchors.verticalCenter: parent.verticalCenter
            }

            BorderSurface {
              readonly property real maxTitleWidth: Math.max(0, Math.min(Style.space(170), headerLeftRow.width - headerIcon.implicitWidth - headerTitle.implicitWidth - headerLeftRow.spacing * 2 - Style.space(14)))
              visible: (root.targetWindowTitle !== "" || root.targetWindowClass !== "" || root.targetWindowAddress !== "") && maxTitleWidth >= Style.space(24)
              height: Style.space(18)
              radius: Style.cornerRadius
              color: "transparent"
              borderSpec: Border.controlSpec("normal", root.theme.text, root.snapColor)
              anchors.verticalCenter: parent.verticalCenter
              implicitWidth: targetWinRow.implicitWidth + Style.space(10)

              Row {
                id: targetWinRow
                anchors.centerIn: parent
                spacing: 4

                Text {
                  textFormat: Text.PlainText
                  text: root.targetWindowTitle || root.targetWindowClass || root.targetWindowAddress
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: Util.alpha(Color.foreground, 0.85)
                  elide: Text.ElideRight
                  maximumLineCount: 1
                  width: Math.min(implicitWidth, Math.max(0, Math.min(Style.space(170), headerLeftRow.width - headerIcon.implicitWidth - headerTitle.implicitWidth - headerLeftRow.spacing * 2 - Style.space(14))))
                  anchors.verticalCenter: parent.verticalCenter
                }
              }
            }
          }

          Row {
            id: stepBadgeOuter
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(6)

            BorderSurface {
              id: cascadeBtn
              height: Style.space(20)
              radius: Style.cornerRadius
              color: cascadeMouse.containsMouse ? Style.hoverFillFor(root.theme.text, root.snapColor) : Style.normalFillFor(root.theme.text, root.snapColor)
              borderSpec: Border.controlSpec(cascadeMouse.containsMouse ? "focus" : "normal", root.theme.text, root.snapColor)
              anchors.verticalCenter: parent.verticalCenter
              implicitWidth: cascadeRow.implicitWidth + Style.space(10)

              Row {
                id: cascadeRow
                anchors.centerIn: parent
                spacing: 4

                Text {
                  textFormat: Text.PlainText
                  text: Icons.glyph.cascade
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: root.snapColor
                  anchors.verticalCenter: parent.verticalCenter
                }

                Text {
                  textFormat: Text.PlainText
                  text: root.t("梯田")
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: cascadeMouse.containsMouse ? root.snapColor : root.theme.textStrong
                  anchors.verticalCenter: parent.verticalCenter
                }
              }

              MouseArea {
                id: cascadeMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.executeCascade()
              }
            }

            BorderSurface {
              id: undoBtn
              visible: root.undoDepth > 0
              height: Style.space(20)
              radius: Style.cornerRadius
              color: undoMouse.containsMouse ? Style.hoverFillFor(root.theme.text, root.snapColor) : Style.normalFillFor(root.theme.text, root.snapColor)
              borderSpec: Border.controlSpec(undoMouse.containsMouse ? "focus" : "normal", root.theme.text, root.snapColor)
              anchors.verticalCenter: parent.verticalCenter
              implicitWidth: undoRow.implicitWidth + Style.space(10)

              Row {
                id: undoRow
                anchors.centerIn: parent
                spacing: 4

                Text {
                  textFormat: Text.PlainText
                  text: Icons.glyph.restore
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: root.snapColor
                  anchors.verticalCenter: parent.verticalCenter
                }

                Text {
                  textFormat: Text.PlainText
                  text: root.t("撤回") + (root.undoDepth > 1 ? " (" + root.undoDepth + ")" : "")
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: undoMouse.containsMouse ? root.snapColor : root.theme.textStrong
                  anchors.verticalCenter: parent.verticalCenter
                }
              }

              MouseArea {
                id: undoMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.executeUndo()
              }
            }

            BorderSurface {
              height: Style.space(20)
              radius: Style.cornerRadius
              color: root.focusedTemplateIndex !== -1 ? Style.selectedFillFor(root.theme.text, root.snapColor) : Style.normalFillFor(root.theme.text, root.snapColor)
              borderSpec: Border.controlSpec(root.focusedTemplateIndex !== -1 ? "focus" : "normal", root.theme.text, root.snapColor)
              anchors.verticalCenter: parent.verticalCenter
              implicitWidth: stepBadgeRow.implicitWidth + Style.space(8)

              Row {
                id: stepBadgeRow
                anchors.centerIn: parent
                spacing: 4

                Text {
                  textFormat: Text.PlainText
                  text: root.focusedTemplateIndex === -1 ? root.t("1~6 模板") : (root.currentLang === "en" ? ("Template [" + (root.focusedTemplateIndex + 1) + "] Ready") : ("模板 [" + (root.focusedTemplateIndex + 1) + "] 就绪"))
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: root.focusedTemplateIndex !== -1 ? root.snapColor : Util.alpha(Color.foreground, 0.70)
                  anchors.verticalCenter: parent.verticalCenter
                }
              }
            }
          }
        }

        // 无模板降级提示
        Text {
          visible: root.effectiveTemplates.length === 0
          anchors.centerIn: parent
          width: parent.width - Style.space(48)
          horizontalAlignment: Text.AlignHCenter
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.t("未加载到贴靠布局模板，请检查 omni-profile")
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          color: root.theme.textMuted
        }

        // ============================================================
        // 核心 2×3 微型高精显示器网格
        // ============================================================
        Grid {
          id: templatesGrid
          visible: root.effectiveTemplates.length > 0
          anchors.top: flyoutHeader.bottom
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.bottom: footerSep.top
          anchors.margins: Style.space(14)
          columns: 3
          spacing: Style.space(12)

          Repeater {
            model: root.effectiveTemplates

            delegate: BorderSurface {
              id: tplCard
              required property var modelData
              required property int index

              readonly property bool isSelectedTpl: root.focusedTemplateIndex === tplCard.index
              readonly property bool isDimmed: root.focusedTemplateIndex !== -1 && !isSelectedTpl
              readonly property bool isCardHovered: cardMouse.containsMouse
              readonly property var activeSlot: {
                const slots = (tplCard.modelData && tplCard.modelData.slots) ? tplCard.modelData.slots : []
                if (root.hoveredZone !== "") {
                  for (let i = 0; i < slots.length; i++) {
                    if (slots[i] && slots[i].id === root.hoveredZone) return slots[i]
                  }
                }
                if (tplCard.isSelectedTpl && slots.length > 0) {
                  const idx = Math.max(0, Math.min(slots.length - 1, root.focusedSlotIndex))
                  return slots[idx] || null
                }
                return null
              }

              width: (templatesGrid.width - templatesGrid.spacing * 2) / 3
              height: (templatesGrid.height - templatesGrid.spacing) / 2
              radius: Style.cornerRadius
              color: isSelectedTpl ? Style.selectedFillFor(root.theme.text, root.snapColor)
                : (isCardHovered ? Style.hoverFillFor(root.theme.text, root.snapColor) : "transparent")
              borderSpec: Border.controlSpec(isSelectedTpl ? "focus" : (isCardHovered ? "hover-cursor" : "normal"), root.theme.text, root.snapColor)
              opacity: isDimmed ? 0.45 : 1.0

              Behavior on color { ColorAnimation { duration: root.theme.duration(120) } }
              Behavior on opacity { NumberAnimation { duration: root.theme.duration(90) } }

              MouseArea {
                id: cardMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                  root.focusedTemplateIndex = tplCard.index
                  root.focusedSlotIndex = 0
                  root.hoveredZone = ""
                }
              }

              Column {
                anchors.fill: parent
                anchors.margins: 7
                spacing: 5

                Item {
                  id: tplHeaderItem
                  width: parent.width
                  height: Math.max(18, keyBadge.height)

                  Rectangle {
                    id: keyBadge
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(16, keyBadgeText.implicitWidth + 6)
                    height: Math.max(15, keyBadgeText.implicitHeight + 2)
                    radius: Style.cornerRadius
                    color: tplCard.isSelectedTpl ? root.snapColor : root.theme.chipFill
                    border.color: tplCard.isSelectedTpl ? root.snapColor : Util.alpha(root.theme.text, 0.15)
                    border.width: 1

                    Text {
                      id: keyBadgeText
                      font.family: Style.font.family
                      textFormat: Text.PlainText
                      anchors.centerIn: parent
                      text: tplCard.modelData.key || String(tplCard.index + 1)
                      font.pixelSize: Style.font.body
                      color: tplCard.isSelectedTpl ? root.theme.onAccent : Util.alpha(Color.foreground, 0.75)
                    }
                  }

                  Item {
                    id: tplHeaderLeft
                    anchors.left: parent.left
                    anchors.right: keyBadge.left
                    anchors.rightMargin: 6
                    anchors.verticalCenter: parent.verticalCenter
                    height: parent.height
                    clip: true

                    Text {
                      id: tplTitleText
                      anchors.left: parent.left
                      anchors.verticalCenter: parent.verticalCenter
                      textFormat: Text.PlainText
                      text: String(tplCard.modelData.title || "")
                      width: Math.min(implicitWidth, tplHeaderLeft.width)
                      elide: Text.ElideRight
                      maximumLineCount: 1
                      font.family: Style.font.family
                      font.pixelSize: Style.font.body
                      color: tplCard.isSelectedTpl ? root.snapColor : root.theme.text
                    }

                    Text {
                      id: tplHintText
                      anchors.left: tplTitleText.right
                      anchors.leftMargin: 4
                      anchors.right: parent.right
                      anchors.verticalCenter: parent.verticalCenter
                      visible: width > 14 && text !== ""
                      textFormat: Text.PlainText
                      text: tplCard.modelData.hint ? ("· " + tplCard.modelData.hint) : ""
                      font.family: Style.font.family
                      font.pixelSize: Style.font.body
                      color: Util.alpha(Color.foreground, 0.40)
                      elide: Text.ElideRight
                      maximumLineCount: 1
                    }
                  }
                }

                Rectangle {
                  id: miniCanvas
                  width: parent.width
                  height: parent.height - tplHeaderItem.height - 5
                  radius: Style.cornerRadius
                  color: root.theme.sunken
                  border.color: Util.alpha(root.theme.text, 0.06)
                  border.width: 1
                  clip: true

                  readonly property real usableW: miniCanvas.width - 4
                  readonly property real usableH: miniCanvas.height - 4

                  // Layer 1: Non-overlapping hit tiles
                  Repeater {
                    model: tplCard.modelData.slots

                    delegate: Rectangle {
                      id: slotRect
                      required property var modelData
                      required property int index

                      readonly property var hrRect: Model.hitRect(slotRect.modelData)

                      z: 1
                      x: 2 + hrRect.xr * miniCanvas.usableW + 1
                      y: 2 + hrRect.yr * miniCanvas.usableH + 1
                      width: Math.max(8, hrRect.wr * miniCanvas.usableW - 2)
                      height: Math.max(10, hrRect.hr * miniCanvas.usableH - 2)
                      radius: Style.cornerRadius

                      color: Util.alpha(root.theme.text, 0.08)
                      border.color: Util.alpha(root.theme.text, slotRect.modelData.hit ? 0.12 : 0.16)
                      border.width: Math.max(1, Style.normalBorderWidth)

                      MouseArea {
                        id: slotMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor

                        onEntered: {
                          root.hoveredZone = slotRect.modelData.id
                        }
                        onExited: {
                          if (root.hoveredZone === slotRect.modelData.id) {
                            root.hoveredZone = ""
                          }
                        }
                        onClicked: {
                          root.executeSnap(slotRect.modelData.id)
                        }
                      }
                    }
                  }

                  // Layer 2: Highlighted target span (supports spanning hit zones like 2.5/3)
                  Rectangle {
                    id: activeSpanOverlay
                    z: 4
                    visible: tplCard.activeSlot !== null
                    x: tplCard.activeSlot ? (2 + tplCard.activeSlot.xr * miniCanvas.usableW + 1) : 0
                    y: tplCard.activeSlot ? (2 + tplCard.activeSlot.yr * miniCanvas.usableH + 1) : 0
                    width: tplCard.activeSlot ? Math.max(10, tplCard.activeSlot.wr * miniCanvas.usableW - 2) : 0
                    height: tplCard.activeSlot ? Math.max(10, tplCard.activeSlot.hr * miniCanvas.usableH - 2) : 0
                    radius: Style.cornerRadius

                    color: Util.alpha(root.snapColor, 0.40)
                    border.color: root.snapColor
                    border.width: Math.max(1, Style.normalBorderWidth)

                    Behavior on x { NumberAnimation { duration: root.theme.duration(80); easing.type: Easing.OutCubic } }
                    Behavior on width { NumberAnimation { duration: root.theme.duration(80); easing.type: Easing.OutCubic } }

                    Text {
                      visible: !tplCard.isSelectedTpl
                      anchors.centerIn: parent
                      width: Math.max(0, parent.width - 4)
                      horizontalAlignment: Text.AlignHCenter
                      elide: Text.ElideRight
                      textFormat: Text.PlainText
                      text: tplCard.activeSlot ? String(tplCard.activeSlot.label || "") : ""
                      font.family: Style.font.family
                      font.pixelSize: Style.font.body
                      color: root.theme.textStrong
                    }
                  }

                  // Layer 3: Keyboard slot badges centered inside each slot's hit region
                  Item {
                    anchors.fill: parent
                    z: 6
                    visible: tplCard.isSelectedTpl

                    Repeater {
                      model: tplCard.modelData.slots

                      delegate: Item {
                        id: badgeSlot
                        required property var modelData
                        required property int index

                        readonly property var hrRect: Model.hitRect(badgeSlot.modelData)
                        readonly property bool isSlotFocused: tplCard.isSelectedTpl && root.focusedSlotIndex === badgeSlot.index

                        x: 2 + hrRect.xr * miniCanvas.usableW + 1
                        y: 2 + hrRect.yr * miniCanvas.usableH + 1
                        width: Math.max(8, hrRect.wr * miniCanvas.usableW - 2)
                        height: Math.max(10, hrRect.hr * miniCanvas.usableH - 2)

                        Rectangle {
                          anchors.centerIn: parent
                          width: 16
                          height: 16
                          radius: Style.cornerRadius
                          color: badgeSlot.isSlotFocused ? root.snapColor : root.theme.sunken
                          border.color: badgeSlot.isSlotFocused ? root.snapColor : Util.alpha(root.snapColor, 0.5)
                          border.width: 1

                          Text {
                            font.family: Style.font.family
                            textFormat: Text.PlainText
                            anchors.centerIn: parent
                            text: String(badgeSlot.index + 1)
                            font.pixelSize: Style.font.body
                            color: badgeSlot.isSlotFocused ? root.theme.onAccent : root.theme.textStrong
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
          }
        }

        PanelSeparator {
          id: footerSep
          anchors.bottom: flyoutFooter.top
          anchors.bottomMargin: Style.space(6)
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.leftMargin: Style.space(14)
          anchors.rightMargin: Style.space(14)
          foreground: Commons.Color.menu.text
        }

        Item {
          id: flyoutFooter
          anchors.bottom: parent.bottom
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.margins: Style.space(14)
          anchors.topMargin: 0
          height: Style.space(24)

          Row {
            anchors.left: parent.left
            anchors.right: kbdChipRow.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            spacing: 5

            Rectangle {
              id: footerDot
              width: 5
              height: 5
              radius: Style.cornerRadius
              color: root.hoveredZone !== "" ? root.snapColor : Util.alpha(Color.foreground, 0.4)
              anchors.verticalCenter: parent.verticalCenter
            }

            Text {
              textFormat: Text.PlainText
              elide: Text.ElideRight
              width: parent.width - footerDot.width - parent.spacing
              text: {
                if (cascadeMouse.containsMouse) {
                  return root.t("将当前工作区全部窗口改为梯田排布")
                }
                if (root.hoveredZone !== "") {
                  const zInfo = Model.ZONES[root.hoveredZone]
                  const lbl = zInfo ? zInfo.label : root.hoveredZone
                  return root.currentLang === "en" ? ("Target: " + lbl + " · Click or Enter to snap") : ("落点: " + lbl + " · 点击或回车贴靠")
                }
                if (root.focusedTemplateIndex !== -1) {
                  const curT = root.effectiveTemplates[root.focusedTemplateIndex]
                  const sc = (curT && curT.slots) ? curT.slots.length : 2
                  return root.currentLang === "en" ? ("Template [" + (root.focusedTemplateIndex + 1) + "]: Press 1–" + sc + " to snap · Arrow keys to navigate · Esc to back") : ("模板 [" + (root.focusedTemplateIndex + 1) + "]: 按 1–" + sc + " 贴靠 · 方向键导航 · Esc 返回")
                }
                return root.currentLang === "en" ? "Press 1–6 to select · Hover to highlight · Esc to exit" : "按 1–6 快捷跳选 · 悬停桌面高亮轮廓 · Esc 退出"
              }
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              color: root.hoveredZone !== "" ? root.snapColor : Util.alpha(Color.foreground, 0.60)
              anchors.verticalCenter: parent.verticalCenter
            }
          }

          Row {
            id: kbdChipRow
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(4)

            Repeater {
              model: root.undoDepth > 0
                ? [
                    { key: "1~6", desc: root.t("模板") },
                    { key: "1~4", desc: root.t("贴靠") },
                    { key: "C", desc: root.t("梯田") },
                    { key: "U", desc: root.t("撤回") },
                    { key: "Esc", desc: root.t("退出") }
                  ]
                : [
                    { key: "1~6", desc: root.t("模板") },
                    { key: "1~4", desc: root.t("贴靠") },
                    { key: "C", desc: root.t("梯田") },
                    { key: "Esc", desc: root.t("退出") }
                  ]

              delegate: BorderSurface {
                id: kbdChip
                required property var modelData
                height: kbdRow.implicitHeight + Style.space(4)
                radius: Style.cornerRadius
                color: Style.normalFillFor(root.theme.text, root.snapColor)
                borderSpec: Border.controlSpec("normal", root.theme.text, root.snapColor)
                implicitWidth: kbdRow.implicitWidth + Style.space(8)
                width: implicitWidth

                Row {
                  id: kbdRow
                  anchors.centerIn: parent
                  spacing: 3

                  Text {
                    textFormat: Text.PlainText
                    text: kbdChip.modelData.key
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body
                    color: root.theme.textStrong
                    anchors.verticalCenter: parent.verticalCenter
                  }

                  Text {
                    textFormat: Text.PlainText
                    text: kbdChip.modelData.desc
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body
                    color: Util.alpha(Color.foreground, 0.45)
                    anchors.verticalCenter: parent.verticalCenter
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
