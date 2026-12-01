pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model
import "Safety.js" as Safety

// OmniPal Overview - GTA V 战术武器轮盘多任务视界
// 架构铁律：窗口聚焦、关闭与移屏均经 omni-profile window CLI 交由 Engine 执行，插件自身不拼装 hyprctl dispatch/eval。
Item {
  id: root

  readonly property OmniTheme theme: OmniTheme {}

  property string omarchyPath: Quickshell.env("OMARCHY_PATH")
  property var shell: null
  property var manifest: null

  property bool opened: false
  property var allClients: []
  property var workspaces: []
  property int activeWorkspaceId: 1
  property int selectedIndex: 0
  property string activeAddress: ""
  property int monitorWidth: 2560
  property int monitorHeight: 1440
  property string searchQuery: ""

  readonly property string cliPathEnv: (Quickshell.env("HOME") || "/root") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin")

  // 拖拽至黑洞状态追踪
  property bool isDraggingCard: false
  property string draggedAddress: ""
  property var draggedSlotData: null
  property real dragGlobalX: 0
  property real dragGlobalY: 0

  readonly property string pluginId: (root.manifest && root.manifest.id) || "omni.overview"

  readonly property var fetchCommand: [
    "bash", "-c",
    "echo '<<<ACTIVE>>>'; hyprctl -j activewindow 2>/dev/null || echo '{}'; echo '<<<CLIENTS>>>'; hyprctl -j clients 2>/dev/null || echo '[]'; echo '<<<WORKSPACES>>>'; hyprctl -j workspaces 2>/dev/null || echo '[]'; echo '<<<MONITORS>>>'; hyprctl -j monitors 2>/dev/null || echo '[]'"
  ]

  // 目标转移工作区
  readonly property int targetTransferWorkspaceId: {
    if (root.activeWorkspaceId === 1) return 2
    return (root.activeWorkspaceId === 2) ? 1 : (root.activeWorkspaceId + 1)
  }

  // 当前画布上可见的窗口列表：仅限当前活动工作区真实窗口
  readonly property var visibleWindows: {
    if (!root.allClients || root.allClients.length === 0) return []
    const curWsList = []
    for (let i = 0; i < root.allClients.length; i++) {
      if (root.allClients[i].workspaceId === root.activeWorkspaceId) {
        curWsList.push(root.allClients[i])
      }
    }
    return curWsList
  }

  // 模糊搜索过滤
  readonly property var filteredWindows: Model.filterWindows(root.visibleWindows, root.searchQuery)

  readonly property real surfaceWidth: panel && panel.width > 0 ? panel.width : root.monitorWidth
  readonly property real surfaceHeight: panel && panel.height > 0 ? panel.height : root.monitorHeight

  // GTA V 经典武器轮盘极坐标几何排布
  readonly property var layoutWindows: Model.calculateGtaWheelLayout(
    root.filteredWindows,
    root.surfaceWidth,
    root.surfaceHeight
  )

  readonly property var wheelRadii: Model.computeWheelRadii(root.surfaceWidth, root.surfaceHeight)
  readonly property real wheelInnerR: (root.layoutWindows && root.layoutWindows.length > 0 && root.layoutWindows[0].rInner) ? root.layoutWindows[0].rInner : root.wheelRadii.rInner
  readonly property real wheelOuterR: (root.layoutWindows && root.layoutWindows.length > 0 && root.layoutWindows[0].rOuter) ? root.layoutWindows[0].rOuter : root.wheelRadii.rOuter

  readonly property var currentSelectedWin: (root.layoutWindows && root.selectedIndex >= 0 && root.selectedIndex < root.layoutWindows.length) ? root.layoutWindows[root.selectedIndex] : null

  onSelectedIndexChanged: {
    if (gtaCanvas) gtaCanvas.requestPaint()
  }

  onLayoutWindowsChanged: {
    if (root.selectedIndex >= root.layoutWindows.length || root.selectedIndex < 0) {
      root.selectedIndex = 0
    }
    if (gtaCanvas) gtaCanvas.requestPaint()
  }

  Process {
    id: dataProc
    command: root.fetchCommand
    stdout: StdioCollector {
      id: outCollector
      waitForEnd: true
      onStreamFinished: function() {
        const str = outCollector.text ? outCollector.text : ""
        const parsed = Model.parseFetchOutput(str)
        root.allClients = parsed.clients || []
        root.activeAddress = parsed.activeAddress || ""
        root.activeWorkspaceId = parsed.activeWorkspaceId || 1
        root.workspaces = parsed.workspaces || []
        if (parsed.monitorWidth > 0 && parsed.monitorHeight > 0) {
          root.monitorWidth = parsed.monitorWidth
          root.monitorHeight = parsed.monitorHeight
        }

        if (root.selectedIndex >= root.layoutWindows.length || root.selectedIndex < 0) {
          root.selectedIndex = 0
        }
        if (gtaCanvas) gtaCanvas.requestPaint()
      }
    }
  }

  function refresh() {
    dataProc.running = false
    dataProc.command = root.fetchCommand
    dataProc.running = true
  }

  function open(payloadJson) {
    root.opened = true
    root.searchQuery = ""
    root.isDraggingCard = false
    root.draggedAddress = ""
    root.draggedSlotData = null
    root.refresh()
    Qt.callLater(function() {
      if (keyCatcher) keyCatcher.forceActiveFocus()
      if (gtaCanvas) gtaCanvas.requestPaint()
    })
  }

  function dismiss() {
    root.opened = false
    root.searchQuery = ""
    root.disarmClose()
    root.isDraggingCard = false
    if (root.shell && typeof root.shell.hide === "function") {
      root.shell.hide(root.pluginId)
    }
  }

  function close() {
    root.opened = false
    root.searchQuery = ""
    root.isDraggingCard = false
  }

  function toggle() {
    if (root.opened) {
      root.dismiss()
    } else {
      root.open("{}")
    }
  }

  function cleanHexAddress(address) {
    let s = String(address || "").trim()
    if (s.indexOf("address:") === 0) s = s.slice(8)
    return /^0x[0-9a-fA-F]+$/.test(s) ? s : ""
  }

  function focusWindow(address) {
    const addr = root.cleanHexAddress(address)
    root.dismiss()
    if (!addr) return
    Quickshell.execDetached(["env", "PATH=" + root.cliPathEnv, "omni-profile", "window", "focus", "--", addr])
  }

  // ---- close confirmation: no undo, so arm first, close on second press within Safety.CONFIRM_MS
  property string closeArmedAddress: ""

  function requestClose(address) {
    if (!address) return
    if (Safety.isArmed(root.closeArmedAddress, address)) {
      root.disarmClose()
      root.closeWindow(address)
    } else {
      root.closeArmedAddress = address
      closeArmTimer.restart()
    }
  }

  function disarmClose() {
    root.closeArmedAddress = ""
    closeArmTimer.stop()
  }

  Timer {
    id: closeArmTimer
    interval: Safety.CONFIRM_MS
    onTriggered: root.closeArmedAddress = ""
  }

  function closeWindow(address) {
    const addr = root.cleanHexAddress(address)
    if (!addr) return
    Quickshell.execDetached(["env", "PATH=" + root.cliPathEnv, "omni-profile", "window", "close", "--", addr])
    refreshTimer.restart()
  }

  function moveWindowToWorkspace(address, targetWs) {
    const addr = root.cleanHexAddress(address)
    const wsId = parseInt(targetWs, 10)
    if (!addr || isNaN(wsId) || wsId <= 0) return
    Quickshell.execDetached(["env", "PATH=" + root.cliPathEnv, "omni-profile", "window", "move", "--", addr, String(wsId)])

    if (portalHole) {
      portalHole.triggerAbsorption()
    }
    refreshTimer.restart()
  }

  Timer {
    id: refreshTimer
    interval: 120
    repeat: false
    onTriggered: {
      if (root.opened) {
        root.refresh()
      }
    }
  }

  IpcHandler {
    target: "omni.overview"
    function toggle(): void { root.toggle() }
    function open(): void { root.open("{}") }
    function close(): void { root.dismiss() }
    function refresh(): void { root.refresh() }
  }

  // Native qs.Ui OverlayWindow: focused-monitor fullscreen layer, Overlay layer, exclusive focus
  OverlayWindow {
    id: panel
    shown: root.opened
    WlrLayershell.namespace: "omni-overview"

    // 背景
    Rectangle {
      id: backdrop
      anchors.fill: parent
      color: root.theme.scrim
      opacity: root.opened ? 1.0 : 0.0

      Behavior on opacity {
        NumberAnimation { duration: root.theme.duration(140); easing.type: Easing.OutCubic }
      }

      // ----------------------------------------------------
      // 全局统一鼠标手势控制器 (兼顾极速推选、点击聚焦、按住拖拽入黑洞)
      // ----------------------------------------------------
      MouseArea {
        id: flickArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.isDraggingCard ? Qt.ClosedHandCursor : (pressed ? Qt.ClosedHandCursor : Qt.PointingHandCursor)

        property real pressX: 0
        property real pressY: 0
        property bool isPressedDown: false
        property int pressSlotIdx: -1

        onPressed: function(mouse) {
          pressX = mouse.x
          pressY = mouse.y
          isPressedDown = true
          root.isDraggingCard = false

          const cx = width / 2
          const cy = height / 2
          const dx = mouse.x - cx
          const dy = mouse.y - cy
          const dist = Math.sqrt(dx * dx + dy * dy)
          const outerHit = root.wheelOuterR + 60
          const innerDead = Math.min(75, root.wheelInnerR * 0.45)

          if (dist <= outerHit && root.layoutWindows.length > 0) {
            const angle = Math.atan2(dy, dx)
            const clickedIdx = (dist > innerDead) ? Model.getWedgeIndexFromAngle(angle, root.layoutWindows.length) : root.selectedIndex
            if (clickedIdx >= 0 && clickedIdx < root.layoutWindows.length) {
              pressSlotIdx = clickedIdx
              root.selectedIndex = clickedIdx
            } else {
              pressSlotIdx = -1
            }
          } else {
            pressSlotIdx = -1
          }
        }

        onPositionChanged: function(mouse) {
          const cx = width / 2
          const cy = height / 2

          // 1. 如果按下并发生位移（> 6px），并且按在有效窗口上，触发向黑洞拖拽
          if (isPressedDown && pressSlotIdx >= 0 && pressSlotIdx < root.layoutWindows.length) {
            const dxP = mouse.x - pressX
            const dyP = mouse.y - pressY
            if (!root.isDraggingCard && (Math.abs(dxP) > 6 || Math.abs(dyP) > 6)) {
              root.isDraggingCard = true
              const targetWin = root.layoutWindows[pressSlotIdx]
              root.draggedAddress = targetWin.address
              root.draggedSlotData = targetWin
              if (portalHole) portalHole.isDraggingAny = true
            }
          }

          // 2. 如果正在拖拽中，更新跟随坐标并检测黑洞引力场
          if (root.isDraggingCard) {
            root.dragGlobalX = mouse.x
            root.dragGlobalY = mouse.y
            if (portalHole) {
              const holePt = portalHole.mapFromItem(backdrop, mouse.x, mouse.y)
              portalHole.isDragOver = portalHole.checkContains(holePt)
            }
            return
          }

          // 3. 悬浮未按下时的推选手势
          const dx = mouse.x - cx
          const dy = mouse.y - cy
          const dist = Math.sqrt(dx * dx + dy * dy)
          const outerHit = root.wheelOuterR + 60
          const innerDead = Math.min(75, root.wheelInnerR * 0.45)

          if (dist >= innerDead && dist <= outerHit && root.layoutWindows.length > 0) {
            const angle = Math.atan2(dy, dx)
            const targetIdx = Model.getWedgeIndexFromAngle(angle, root.layoutWindows.length)
            if (targetIdx >= 0 && targetIdx < root.layoutWindows.length) {
              if (targetIdx !== root.selectedIndex) {
                root.selectedIndex = targetIdx
              }
            }
          }
        }

        onReleased: function(mouse) {
          const wasDragging = root.isDraggingCard
          const hadPressSlot = (pressSlotIdx >= 0 && pressSlotIdx < root.layoutWindows.length)
          const slotWin = hadPressSlot ? root.layoutWindows[pressSlotIdx] : null

          isPressedDown = false
          pressSlotIdx = -1

          // 如果是在拖拽状态下松手
          if (wasDragging) {
            const holePt = portalHole ? portalHole.mapFromItem(backdrop, mouse.x, mouse.y) : null
            if (portalHole && holePt && portalHole.checkContains(holePt)) {
              root.moveWindowToWorkspace(root.draggedAddress, root.targetTransferWorkspaceId)
            }
            root.isDraggingCard = false
            root.draggedAddress = ""
            root.draggedSlotData = null
            if (portalHole) {
              portalHole.isDraggingAny = false
              portalHole.isDragOver = false
            }
            return
          }

          // 如果未拖拽（轻点/单击），执行聚焦
          const cx = width / 2
          const cy = height / 2
          const dx = mouse.x - cx
          const dy = mouse.y - cy
          const dist = Math.sqrt(dx * dx + dy * dy)

          if (dist <= root.wheelOuterR + 60 && root.layoutWindows.length > 0) {
            const chosenWin = slotWin ? slotWin : root.layoutWindows[root.selectedIndex]
            if (chosenWin && chosenWin.address) {
              root.focusWindow(chosenWin.address)
              return
            }
          }

          // 点击在最外侧空白处退出
          root.dismiss()
        }
      }

      // 键盘事件捕获器
      Item {
        id: keyCatcher
        anchors.fill: parent
        focus: true

        Keys.priority: Keys.BeforeItem
        Keys.onPressed: function(event) {
          if (event.key === Qt.Key_Escape) {
            event.accepted = true
            if (root.closeArmedAddress !== "") {
              root.disarmClose()
            } else if (root.searchQuery.length > 0) {
              root.searchQuery = ""
              root.selectedIndex = 0
            } else {
              root.dismiss()
            }
            return
          }

          const total = root.layoutWindows.length

          const alt = (event.modifiers & Qt.AltModifier) && !(event.modifiers & Qt.ControlModifier)

          // 槽位直达 Alt+1-9（与控制中心 1-9 统一；纯数字键进入搜索）
          if (alt && event.key >= Qt.Key_1 && event.key <= Qt.Key_9) {
            const targetIdx = event.key - Qt.Key_1
            event.accepted = true
            if (targetIdx < total && root.layoutWindows[targetIdx]) {
              root.focusWindow(root.layoutWindows[targetIdx].address)
            }
            return
          }

          // 轮盘步进：方向键 / Tab，或 Alt+h/j/k/l（纯字母永远进入搜索）
          if (event.key === Qt.Key_Tab || event.key === Qt.Key_Right || event.key === Qt.Key_Down || (alt && (event.key === Qt.Key_L || event.key === Qt.Key_J))) {
            event.accepted = true
            root.disarmClose()
            if (total > 0) {
              root.selectedIndex = (root.selectedIndex + 1) % total
            }
            return
          }

          if (event.key === Qt.Key_Backtab || event.key === Qt.Key_Left || event.key === Qt.Key_Up || (alt && (event.key === Qt.Key_H || event.key === Qt.Key_K))) {
            event.accepted = true
            root.disarmClose()
            if (total > 0) {
              root.selectedIndex = (root.selectedIndex - 1 + total) % total
            }
            return
          }

          // 回车：确认聚焦窗口
          if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            event.accepted = true
            if (root.currentSelectedWin && root.currentSelectedWin.address) {
              root.focusWindow(root.currentSelectedWin.address)
            }
            return
          }

          // 关闭当前窗口 (Delete / Alt+x)：首次按下提示“再按一次关闭”，~2s 内再按才关闭（无撤销）
          if (event.key === Qt.Key_Delete || (alt && event.key === Qt.Key_X)) {
            event.accepted = true
            if (root.currentSelectedWin && root.currentSelectedWin.address) {
              root.requestClose(root.currentSelectedWin.address)
            }
            return
          }

          // 发送到另一个工作区 (Alt+m 触发黑洞传送)
          if (alt && event.key === Qt.Key_M) {
            event.accepted = true
            if (root.currentSelectedWin && root.currentSelectedWin.address) {
              root.moveWindowToWorkspace(root.currentSelectedWin.address, root.targetTransferWorkspaceId)
            }
            return
          }

          // 退格：仅删除搜索字符
          if (event.key === Qt.Key_Backspace) {
            event.accepted = true
            if (root.searchQuery.length > 0) {
              root.searchQuery = root.searchQuery.substring(0, root.searchQuery.length - 1)
              root.selectedIndex = 0
            }
            return
          }

          // 排除 Ctrl / Meta / Alt 修饰组合键
          if (event.modifiers & (Qt.ControlModifier | Qt.MetaModifier | Qt.AltModifier)) return

          // 实时打字搜索（支持 ASCII 与中文等 Unicode 字符，过滤控制字符）
          if (event.text && event.text.length > 0 && !event.isAutoRepeat) {
            const ch = event.text
            const code = ch.charCodeAt(0)
            if (code >= 32 && code !== 127 && !(code >= 0x80 && code <= 0x9F)) {
              event.accepted = true
              root.searchQuery += ch
              root.selectedIndex = 0
              return
            }
          }
        }
      }

      // ==========================================
      // 1. GTA 5 武器圆环轮盘本体 (Canvas)
      // ==========================================
      Canvas {
        id: gtaCanvas
        anchors.fill: parent

        onPaint: {
          const ctx = getContext("2d")
          const w = width
          const h = height
          const cx = w / 2
          const cy = h / 2

          ctx.clearRect(0, 0, w, h)

          const wins = root.layoutWindows || []
          const total = wins.length
          const trackOuter = root.wheelOuterR + 35
          const trackInner = Math.max(110, root.wheelInnerR - 25)

          // 1.1 绘制全底盘暗色战术深轨环
          ctx.beginPath()
          ctx.arc(cx, cy, trackOuter, 0, 2 * Math.PI)
          ctx.arc(cx, cy, trackInner, 0, 2 * Math.PI, true)
          ctx.fillStyle = root.theme.scrim
          ctx.fill()

          // 1.2 绘制每个真实活动窗口扇区
          for (let i = 0; i < total; i++) {
            const item = wins[i]
            const isSel = (i === root.selectedIndex)
            const rIn = item.rInner || root.wheelInnerR
            const rOut = isSel ? (item.rOuterHover || (root.wheelOuterR + 30)) : (item.rOuter || root.wheelOuterR)

            ctx.beginPath()
            ctx.arc(cx, cy, rOut, item.startAngle, item.endAngle, false)
            ctx.arc(cx, cy, rIn, item.endAngle, item.startAngle, true)
            ctx.closePath()

            if (isSel) {
              ctx.fillStyle = root.theme.selectedFill
              ctx.fill()

              ctx.lineWidth = Math.max(1, Style.space(2))
              ctx.strokeStyle = root.theme.accent
              ctx.stroke()

              const midA = item.midAngle
              ctx.lineWidth = 3
              ctx.strokeStyle = root.theme.accent
              const notchR1 = rIn + 10
              const notchR2 = rIn + 26
              ctx.beginPath()
              ctx.moveTo(cx + notchR1 * Math.cos(midA), cy + notchR1 * Math.sin(midA))
              ctx.lineTo(cx + notchR2 * Math.cos(midA), cy + notchR2 * Math.sin(midA))
              ctx.stroke()
            } else {
              ctx.fillStyle = root.theme.popupBg
              ctx.fill()

              ctx.lineWidth = Math.max(1, Style.normalBorderWidth)
              ctx.strokeStyle = root.theme.line
              ctx.stroke()
            }
          }

          // 1.3 绘制外圈刻度准星
          if (total > 0) {
            ctx.strokeStyle = root.theme.lineStrong
            ctx.lineWidth = 1.2
            const reticleR = root.wheelOuterR + 45
            const angles = [0, Math.PI / 2, Math.PI, 3 * Math.PI / 2]
            for (let k = 0; k < angles.length; k++) {
              const a = angles[k]
              const rx = cx + reticleR * Math.cos(a)
              const ry = cy + reticleR * Math.sin(a)
              ctx.beginPath()
              ctx.arc(rx, ry, 4, 0, 2 * Math.PI)
              ctx.stroke()
              ctx.beginPath()
              ctx.moveTo(rx - 9, ry); ctx.lineTo(rx + 9, ry)
              ctx.moveTo(rx, ry - 9); ctx.lineTo(rx, ry + 9)
              ctx.stroke()
            }
          }
        }
      }

      // ==========================================
      // 2. 中心英雄核心与状态属性面板 (Center Hero HUD)
      // ==========================================
      Item {
        id: centerHeroHub
        anchors.centerIn: parent
        readonly property int hubSize: Math.min(370, Math.max(220, Math.round(root.wheelInnerR * 1.72)))
        width: hubSize
        height: hubSize

        BorderSurface {
          anchors.fill: parent
          radius: Style.cornerRadius
          color: root.theme.bg
          borderSpec: root.currentSelectedWin
            ? Border.surfaceSpec("menu", "border", Commons.Color.menu.border, Math.max(1, Style.space(2)))
            : Border.controlSpec("normal", root.theme.text, root.theme.accent)

          Column {
            anchors.centerIn: parent
            width: parent.width - Style.space(48)
            spacing: 8

            // 顶部横条
            BorderSurface {
              height: Math.max(Style.space(24), Style.font.body + Style.spacing.controlPaddingY * 2)
              width: parent.width
              radius: Style.cornerRadius
              color: Util.alpha(root.theme.text, root.currentSelectedWin ? 0.08 : 0.04)
              borderSpec: Border.none()

              Text {
                anchors.centerIn: parent
                textFormat: Text.PlainText
                text: root.searchQuery !== ""
                  ? ("/ " + root.searchQuery)
                  : (root.currentSelectedWin ? String(root.currentSelectedWin.activeName) : "no window")
                color: root.currentSelectedWin ? root.theme.accent : root.theme.textMuted
                font.pixelSize: Style.font.body
                font.family: Style.font.family
                elide: Text.ElideRight
                width: parent.width - 16
                horizontalAlignment: Text.AlignHCenter
              }
            }

            // 当前窗口大图标
            Item {
              width: 56
              height: 56
              anchors.horizontalCenter: parent.horizontalCenter

              Rectangle {
                anchors.centerIn: parent
                width: 48
                height: 48
                radius: Style.cornerRadius
                color: root.currentSelectedWin ? Util.alpha(root.theme.accent, 0.12) : "transparent"
              }

              Image {
                anchors.centerIn: parent
                width: 44
                height: 44
                source: Quickshell.iconPath(root.currentSelectedWin ? (root.currentSelectedWin.iconName || "application-x-executable") : "omarchy", true)
                fillMode: Image.PreserveAspectFit
              }
            }

            // 真实窗口标题
            Text {
              textFormat: Text.PlainText
              text: (root.currentSelectedWin && (root.currentSelectedWin.title || root.currentSelectedWin.appName)) ? String(root.currentSelectedWin.title || root.currentSelectedWin.appName) : "no window selected"
              color: root.theme.textStrong
              font.pixelSize: Style.font.body
              font.family: Style.font.family
              horizontalAlignment: Text.AlignHCenter
              maximumLineCount: 2
              wrapMode: Text.Wrap
              elide: Text.ElideRight
              width: parent.width
              lineHeight: 1.15
            }

            // 关键字段
            Column {
              width: parent.width
              spacing: Style.spacing.xs

              Repeater {
                model: [
                  { k: "workspace", v: root.currentSelectedWin ? String(root.currentSelectedWin.workspaceId) : "-" },
                  { k: "layout", v: root.currentSelectedWin ? String(root.currentSelectedWin.layoutMode || "").toLowerCase() : "-" },
                  { k: "pid", v: root.currentSelectedWin ? (String(root.currentSelectedWin.pid) + " · " + (root.currentSelectedWin.resolutionStr || "")) : "-" }
                ]
                delegate: Row {
                  id: statLine
                  required property var modelData
                  spacing: Style.spacing.lg
                  Text { textFormat: Text.PlainText; text: statLine.modelData.k; width: Style.space(64); color: root.theme.textMuted; font.pixelSize: Style.font.body; font.family: Style.font.family }
                  Text { textFormat: Text.PlainText; text: statLine.modelData.v; color: root.theme.text; font.pixelSize: Style.font.body; font.family: Style.font.family }
                }
              }
            }
          }
        }
      }

      // ==========================================
      // 3. 轮盘扇区内容覆盖层 (Wedge Slot Repeater)
      // ==========================================
      Repeater {
        model: root.layoutWindows

        delegate: OverviewCard {
          theme: root.theme
          required property var modelData
          required property int index

          windowData: modelData
          cardIndex: index
          isSelected: (root.selectedIndex === index)

          x: Math.round(modelData.anchorX - width / 2)
          y: Math.round(modelData.anchorY - height / 2)

          z: isSelected ? 100 : (10 + index)
        }
      }

      // ==========================================
      // 4. 轮盘右侧黑洞传送门 (Black Hole Event Horizon Portal)
      // ==========================================
      BlackHole {
        id: portalHole
        theme: root.theme
        visible: root.opened && backdrop.opacity > 0.05
        anchors.right: parent.right
        anchors.rightMargin: Math.max(Style.space(24), (parent.width - (root.wheelOuterR * 2 + portalHole.width + Style.space(60))) / 2)
        anchors.verticalCenter: parent.verticalCenter
        targetWorkspaceId: root.targetTransferWorkspaceId
        isDraggingAny: root.isDraggingCard
        z: 150
      }

      // ==========================================
      // 5. 拖拽跟随幻影 (Drag Ghost Proxy)
      // ==========================================
      BorderSurface {
        id: dragGhost
        visible: root.isDraggingCard && root.draggedSlotData !== null
        width: 155
        height: 82
        radius: Style.cornerRadius
        color: root.theme.popupBg
        borderSpec: portalHole.isDragOver
          ? Border.flat(root.theme.accent, Math.max(1, Style.space(2)))
          : Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, Style.space(2)))
        z: 999

        x: root.dragGlobalX - width / 2
        y: root.dragGlobalY - height / 2

        Row {
          anchors.centerIn: parent
          spacing: 10

          Image {
            width: 34
            height: 34
            source: Quickshell.iconPath(root.draggedSlotData ? (root.draggedSlotData.iconName || "application-x-executable") : "", true)
            fillMode: Image.PreserveAspectFit
            anchors.verticalCenter: parent.verticalCenter
          }

          Column {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Text {
              textFormat: Text.PlainText
              text: root.draggedSlotData ? String(root.draggedSlotData.appName || "") : ""
              color: root.theme.textStrong
              font.pixelSize: Style.font.body
              font.family: Style.font.family
              elide: Text.ElideRight
              width: 85
            }
            Text {
              textFormat: Text.PlainText
              text: portalHole.isDragOver ? "release to move" : "dragging"
              color: portalHole.isDragOver ? root.theme.accent : root.theme.textMuted
              font.pixelSize: Style.font.body
              font.family: Style.font.family
            }
          }
        }
      }

      // ==========================================
      // 6. 底部操作提示
      // ==========================================
      BorderSurface {
        id: gtaFooter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Style.spacing.panelPadding + Style.gapsOut
        anchors.horizontalCenter: parent.horizontalCenter
        padding: Style.spacing.controlPaddingY
        leftPadding: Style.spacing.popupPadding
        rightPadding: Style.spacing.popupPadding
        width: Math.min(parent.width - Style.space(32), footerRow.implicitWidth + contentLeftInset + contentRightInset)
        height: footerRow.implicitHeight + contentTopInset + contentBottomInset
        radius: Style.cornerRadius
        color: root.theme.bg
        borderSpec: Border.surfaceSpec("menu", "border", Commons.Color.menu.border, Math.max(1, Style.space(2)))

        Text {
          id: footerRow
          anchors.centerIn: parent
          width: Math.min(implicitWidth, parent.width - gtaFooter.contentLeftInset - gtaFooter.contentRightInset)
          textFormat: Text.PlainText
          elide: Text.ElideRight
          text: root.closeArmedAddress !== ""
            ? (Safety.CLOSE_AGAIN_TEXT + " · esc 取消")
            : ("type to search · arrows select · enter focus · alt+1-9 jump · alt+m move to workspace " + root.targetTransferWorkspaceId + " · del close · esc exit")
          color: root.closeArmedAddress !== "" ? root.theme.danger : root.theme.textMuted
          font.pixelSize: Style.font.body
          font.family: Style.font.family
        }
      }
    }
  }
}
