pragma ComponentBehavior: Bound
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Icons.js" as Icons
import "Safety.js" as Safety
import "Takeovers.js" as Takeovers
import "I18n.js" as I18n

// OmniPal 设置与控制中心面板（omni.settings）
//
// 聚焦于状态栏右键快捷面板之外的持久化与自动化配置：
// 1. 配置持久化（关机/重启记忆）
// 2. 按应用自动切换规则（App Rules）
//
// 架构铁律：本插件只做展示与触发，全部绑定/持久化操作均通过 omni-profile CLI
// 交由 Engine 唯一执行，插件自身从不写任何 Hyprland 配置（AGENTS.md §2 / H-1）。
Item {
  id: root

  // ---- Theme ----------------------------------------------------------------
  readonly property OmniTheme theme: OmniTheme {}

  property string omarchyPath: Quickshell.env("OMARCHY_PATH")
  property var shell: null
  property var manifest: null

  property bool opened: false
  readonly property string pluginId: (root.manifest && root.manifest.id) || "omni.settings"
  readonly property string cliPathEnv: (Quickshell.env("HOME") || "/root") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin")

  // ---------- 应用规则（omni-profile rules ...，按应用自动切换模式） ----------
  property var appRules: []
  property bool appRulesEnabled: true
  property string appRulesDefault: "none"
  property var appRuleMatch: null
  property string newRuleClass: ""
  property string newRuleMode: ""
  property string newRuleMatch: "exact"
  property string rulesError: ""
  property var rulesQueue: []
  property string appRulePath: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/omnipal/app_rule.json"

  function loadRules(text) {
    try {
      const d = JSON.parse(text)
      root.appRules = d.rules || []
      root.appRulesEnabled = d.enabled !== false
      root.appRulesDefault = d.default_mode || "none"
    } catch (e) {}
  }

  function isValidRuleClass(cls, matchKind) {
    const c = String(cls || "").trim()
    if (!c || c.charAt(0) === "-" || /[\r\n\0]/.test(c)) return false
    if (matchKind === "regex") return !/\s/.test(c)
    return /^[a-zA-Z0-9_.][a-zA-Z0-9_.-]*$/.test(c)
  }

  function runRules(args) {
    root.rulesError = ""
    if (rulesCmdProc.running) {
      root.rulesQueue = root.rulesQueue.concat([args])
      return
    }
    rulesCmdProc.invoke(["rules"].concat(args))
  }

  function addRuleFromForm() {
    const cls = root.newRuleClass.trim()
    if (!cls || root.newRuleMode === "") return
    if (!root.isValidRuleClass(cls, root.newRuleMatch)) {
      root.rulesError = root.t("类名不合法：请勿以 - 开头或包含空白/控制字符")
      return
    }
    root.runRules(["add", "--match", root.newRuleMatch, "--", cls, root.newRuleMode])
    root.newRuleClass = ""
  }

  function toggleRuleClass(cls, matchKind) {
    const clean = String(cls || "").trim()
    if (!root.isValidRuleClass(clean, matchKind || "exact")) {
      root.rulesError = root.t("类名不合法：请勿以 - 开头或包含空白/控制字符")
      return
    }
    root.runRules(["toggle", "--", clean])
  }

  function removeRuleClass(cls, matchKind) {
    const clean = String(cls || "").trim()
    if (!root.isValidRuleClass(clean, matchKind || "exact")) {
      root.rulesError = root.t("类名不合法：请勿以 - 开头或包含空白/控制字符")
      return
    }
    root.runRules(["remove", "--", clean])
  }

  // ---------- Engine 状态（tmpfs 单一事实源广播） ----------
  property string statePath: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/omnipal/state.json"
  property string currentMode: "omarchy"
  property string currentName: "原生"
  property int activeBindingsCount: 0
  property int enginePid: 0
  property string engineUpdatedAt: ""
  property string engineStatus: "native"
  property bool engineRunning: false

  // ---------- 可选配置持久化状态（omni-profile persist status --json） ----------
  property bool persistEnabled: false
  property string persistProfile: ""
  property string persistPolicy: ""
  property string persistUpdatedAt: ""
  property string persistPath: ""
  property bool persistBusy: false

  // ---------- 国际化（文件缺失时默认跟随 Omarchy 系统语言） ----------
  readonly property string configDirPath: (Quickshell.env("XDG_CONFIG_HOME") || (Quickshell.env("HOME") + "/.config")) + "/omnipal"
  property string langPath: root.configDirPath + "/language"
  property string langOverride: ""
  property string pendingLangWrite: ""
  readonly property string currentLang: (root.langOverride === "en" || root.langOverride === "zh")
    ? root.langOverride
    : (String(Commons.I18n.language || "").trim().toLowerCase().slice(0, 2) === "zh" ? "zh" : "en")
  function t(text) { return I18n.t(text, root.currentLang) }
  function toggleLanguage() {
    const nextLang = root.currentLang === "en" ? "zh" : "en"
    root.langOverride = nextLang
    root.pendingLangWrite = nextLang + "\n"
    if (!langDirProc.running) {
      langDirProc.command = ["mkdir", "-p", root.configDirPath]
      langDirProc.running = true
    }
  }

  // 模式元数据：唯一来源为 profiles/*.json（开窗时经 omni-profile list --json 加载），此处不再硬编码。
  property var modeItems: []
  // 窗口策略：follow-profile（跟随模式）以外的取值即全局覆盖各模式自带的 window_mode
  property string windowPolicy: "follow-profile"
  readonly property bool policyOverridden: root.windowPolicy !== "follow-profile" && root.windowPolicy !== ""
  // 应用规则自动切换标记（state.json auto）
  property var autoInfo: null
  // 固定入口（schema/fixed_bindings.json），从 cheatsheet --json 动态提取
  property var fixedKeyItems: []
  readonly property string fixedKeysText: {
    if (root.fixedKeyItems.length === 0) return root.t("固定入口（所有模式通用）：") + root.t("可在速查表中查看固定入口")
    const parts = []
    for (let i = 0; i < root.fixedKeyItems.length; i++) {
      const it = root.fixedKeyItems[i]
      parts.push(it.combo + " " + it.label)
    }
    return root.t("固定入口（所有模式通用）：") + parts.join(" · ")
  }

  function windowModeLabel(m) {
    if (root.currentLang === "en") {
      if (m === "floating") return "Floating"
      if (m === "scrolling") return "Scrolling"
      return "Tiled"
    }
    if (m === "floating") return "浮动"
    if (m === "scrolling") return "滚动"
    return "平铺"
  }
  function policyLabel(p) { return p === "follow-profile" ? (root.currentLang === "en" ? "Follow" : "跟随模式") : root.windowModeLabel(p) }

  // 主题样式令牌：直接取 Omarchy Shell 的 qs.Commons（[menu] 表面，与 omarchy.menu / omarchy.emojis 一致）。
  property color background: Commons.Color.menu.background
  property color foreground: Commons.Color.menu.text
  property color border: Commons.Color.menu.border
  property var borderSpec: Border.surfaceSpec("menu", "border", border, Math.max(1, Style.space(2)))
  property color scrim: Commons.Color.menu.scrim
  property color selectedBackground: Commons.Color.menu.selectedBackground
  property color selectedText: Commons.Color.menu.selectedText
  readonly property color glassColor: root.background
  readonly property int cornerRadius: Style.cornerRadius

  readonly property color accent: Commons.Color.accent
  readonly property color okColor: root.accent
  readonly property color dangerColor: Commons.Color.urgent
  readonly property color chipColor: Style.normalFillFor(root.foreground, root.accent)

  readonly property int cardWidth: Math.min(Style.space(680), panel.width - Style.space(48))
  readonly property int cardHeight: Math.min(Style.space(640), panel.height - Style.space(48))

  // ---------- 行为函数 ----------
  function refreshAll() {
    stateFile.reload()
    langFile.reload()
    if (!listProc.running) listProc.running = true
    if (!persistProc.running) persistProc.running = true
    if (!fixedKeysProc.running) fixedKeysProc.running = true
    if (!rulesListProc.running) rulesListProc.running = true
  }

  function open(payloadJson) {
    root.opened = true
    Qt.callLater(function() { keyCatcher.forceActiveFocus() })
  }

  function close() {
    root.opened = false
    root.rulesError = ""
  }

  function dismiss() {
    root.opened = false
    root.rulesError = ""
    if (root.shell && typeof root.shell.hide === "function") root.shell.hide(root.pluginId)
  }

  function toggle() {
    if (root.opened) root.dismiss()
    else root.open("{}")
  }

  // 平滑滑动开关：显式触发持久化开/关，完成后刷新状态
  function togglePersist() {
    if (root.persistBusy) return
    root.persistBusy = true
    persistToggleProc.invoke(root.persistEnabled ? ["persist", "disable"] : ["persist", "enable"])
  }

  function modeNameOf(id) {
    for (let i = 0; i < root.modeItems.length; i++) {
      if (root.modeItems[i].id === id) {
        const name = root.modeItems[i].name
        if (root.currentLang === "en" && (name === "原生" || id === "omarchy")) return "Native"
        return name
      }
    }
    return (root.currentLang === "en" && id === "omarchy") ? "Native" : id
  }

  function modeWindowModeOf(id) {
    for (let i = 0; i < root.modeItems.length; i++)
      if (root.modeItems[i].id === id) return root.modeItems[i].windowMode
    return "tiled"
  }

  function parseModeList(rawText) {
    if (!rawText || rawText.trim() === "") return
    try {
      const parsed = JSON.parse(rawText)
      if (Array.isArray(parsed) && parsed.length > 0) {
        const items = []
        for (let i = 0; i < parsed.length; i++) {
          const p = parsed[i]
          const icon = Icons.mode(p.id)
          const desc = p.description || (p.source === "user" ? root.t("用户自定义配置模式") : "")
          items.push({
            id: p.id,
            icon: icon,
            name: p.name || p.id,
            desc: desc,
            count: p.bindings_count || 0,
            windowMode: p.window_mode || "tiled",
            source: p.source || "project",
            override: p.override || false
          })
        }
        root.modeItems = items
      }
    } catch (e) {}
  }

  function parseFixedKeys(rawText) {
    try {
      const rows = JSON.parse(rawText || "[]")
      if (!Array.isArray(rows)) return
      const out = []
      const seen = ({})
      for (let i = 0; i < rows.length; i++) {
        const r = rows[i]
        if (!r || r.fixed !== true || !r.fixed_key) continue
        const keyStr = String(r.fixed_key)
        if (seen[keyStr]) continue
        seen[keyStr] = true
        out.push({
          combo: Takeovers.prettyCombo(keyStr),
          label: String(r.name || r.action || "")
        })
      }
      if (out.length > 0) root.fixedKeyItems = out
    } catch (e) {}
  }

  function fmtTs(s) {
    if (!s) return ""
    const t = String(s)
    const i = t.indexOf("T")
    if (i < 0) return t
    let z = t.indexOf("+")
    if (z < 0) z = t.lastIndexOf("Z")
    if (z < 0) z = t.length
    return t.slice(0, i) + " " + t.slice(i + 1, Math.min(z, i + 9))
  }

  function loadState(rawText) {
    if (!rawText || rawText.trim() === "") {
      root.engineRunning = false
      return
    }
    try {
      const d = JSON.parse(rawText)
      root.currentMode = d.mode || "omarchy"
      root.currentName = d.name || "原生"
      root.activeBindingsCount = d.active_bindings_count || 0
      root.enginePid = d.pid || 0
      root.engineUpdatedAt = d.updated_at || ""
      root.engineStatus = d.status || "native"
      const wp = String(d.window_policy || "follow-profile").toLowerCase()
      root.windowPolicy = (wp === "follow" || wp === "follow_profile") ? "follow-profile" : (wp === "float" || wp === "floating") ? "floating" : (wp === "scroll" || wp === "scrolling") ? "scrolling" : (wp === "tile" || wp === "tiled") ? "tiled" : wp
      root.autoInfo = (d.auto && typeof d.auto === "object") ? d.auto : null
      root.engineRunning = true
    } catch (e) {
      root.engineRunning = false
    }
  }

  function loadPersist(rawText) {
    if (!rawText || rawText.trim() === "") return
    try {
      const d = JSON.parse(rawText)
      root.persistEnabled = d.enabled === true
      root.persistProfile = d.profile || ""
      root.persistPolicy = d.window_policy || ""
      root.persistUpdatedAt = d.updated_at || ""
      root.persistPath = d.path || ""
    } catch (e) {}
  }

  onOpenedChanged: {
    if (root.opened) root.refreshAll()
  }

  Timer {
    id: stateRetryTimer
    interval: 1000
    repeat: false
    onTriggered: stateFile.reload()
  }

  // ---------- 数据源进程 ----------
  FileView {
    id: appRuleFile
    path: root.appRulePath
    watchChanges: true
    printErrors: false
    onLoaded: { try { root.appRuleMatch = JSON.parse(text()) } catch (e) {} }
    onFileChanged: reload()
  }

  OmniCli {
    id: rulesListProc
    cliArgs: ["rules", "list", "--json"]
    onFinished: function(exitCode, stdoutText) {
      if (stdoutText && stdoutText.trim() !== "") root.loadRules(stdoutText)
    }
  }

  OmniCli {
    id: rulesCmdProc
    cliArgs: ["rules", "list"]
    onFinished: function(exitCode, stdoutText, stderrText) {
      const errMsg = String(stderrText || "").trim()
      const outMsg = String(stdoutText || "").trim()
      if (exitCode !== 0 && errMsg) {
        root.rulesError = errMsg.replace("\u274C", "").trim()
      } else if (outMsg.indexOf("\u274C") === 0) {
        root.rulesError = outMsg.replace("\u274C", "").trim()
      } else if (errMsg.indexOf("\u274C") === 0) {
        root.rulesError = errMsg.replace("\u274C", "").trim()
      } else if (exitCode !== 0) {
        root.rulesError = outMsg || (root.currentLang === "en" ? ("Rule command failed (exit " + exitCode + ")") : ("规则操作失败（退出码 " + exitCode + "）"))
      }
      if (root.rulesQueue.length > 0) {
        const nextArgs = root.rulesQueue[0]
        root.rulesQueue = root.rulesQueue.slice(1)
        rulesCmdProc.invoke(["rules"].concat(nextArgs))
      } else {
        rulesListProc.running = true
      }
    }
  }

  Process {
    id: activeWinProc
    command: ["hyprctl", "activewindow", "-j"]
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function() {
        try {
          const w = JSON.parse(text)
          if (w && w["class"]) {
            root.newRuleClass = w["class"]
            root.rulesError = ""
            return
          }
        } catch (e) {}
        root.rulesError = root.currentLang === "en"
          ? "No active window class detected. Focus the target app first or enter its class manually."
          : "未检测到活动窗口类名，请先切到目标应用再试，或手动输入类名。"
      }
    }
  }

  FileView {
    id: stateFile
    path: root.statePath
    watchChanges: true
    atomicWrites: true
    printErrors: false
    onLoaded: root.loadState(text())
    onLoadFailed: {
      root.engineRunning = false
      if (root.opened) stateRetryTimer.restart()
    }
    onFileChanged: reload()
  }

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

  Process {
    id: langDirProc
    command: ["mkdir", "-p", root.configDirPath]
    running: false
    onExited: function(exitCode) {
      if (root.pendingLangWrite !== "") {
        const content = root.pendingLangWrite
        root.pendingLangWrite = ""
        if (exitCode === 0) langFile.setText(content)
      }
    }
  }

  OmniCli {
    id: listProc
    cliArgs: ["list", "--json"]
    onFinished: function(exitCode, stdoutText) { root.parseModeList(stdoutText) }
  }

  OmniCli {
    id: fixedKeysProc
    cliArgs: ["cheatsheet", "--json"]
    onFinished: function(exitCode, stdoutText) { root.parseFixedKeys(stdoutText) }
  }

  OmniCli {
    id: persistProc
    cliArgs: ["persist", "status", "--json"]
    onFinished: function(exitCode, stdoutText) {
      if (stdoutText && stdoutText.trim() !== "") root.loadPersist(stdoutText)
    }
  }

  OmniCli {
    id: persistToggleProc
    cliArgs: ["persist", "enable"]
    onRunningChanged: {
      if (!running && root.persistBusy) root.persistBusy = false
    }
    onFinished: function(exitCode) {
      root.persistBusy = false
      if (!persistProc.running) persistProc.running = true
      if (exitCode === 0) stateFile.reload()
    }
  }

  // ---------- 内联组件：设置卡片 / 芯片 ----------
  component Card: BorderSurface {
    radius: Style.cornerRadius
    color: Style.normalFillFor(root.foreground, root.accent)
    borderSpec: Border.none()
  }

  component Chip: Button {
    bordered: true
    foreground: root.foreground
    accent: root.accent
    fontSize: Style.font.body
    verticalPadding: Style.spacing.xs
  }

  // Native qs.Ui OverlayWindow (focused monitor, Overlay layer, exclusive focus).
  OverlayWindow {
    id: panel
    shown: root.opened
    WlrLayershell.namespace: "omni-settings"

    Rectangle {
      anchors.fill: parent
      color: root.scrim

      MouseArea {
        anchors.fill: parent
        onClicked: root.dismiss()
      }
    }

    BorderSurface {
      id: card
      width: root.cardWidth
      height: root.cardHeight
      radius: root.cornerRadius
      anchors.centerIn: parent
      color: root.glassColor
      borderSpec: root.borderSpec
      padding: Style.space(20)
      opacity: root.opened ? 1.0 : 0.0
      Behavior on opacity { NumberAnimation { duration: root.theme.duration(140) } }

      MouseArea {
        anchors.fill: parent
        onClicked: {} // 拦截点击穿透
      }

      Item {
        id: keyCatcher
        anchors.fill: parent
        focus: true

        Keys.onPressed: function(event) {
          if (event.key === Qt.Key_Escape) {
            root.dismiss()
            event.accepted = true
          }
        }

        // ---------- 顶部固定区：标题 + 引擎状态 ----------
        Column {
          id: topZone
          anchors { top: parent.top; left: parent.left; right: parent.right }
          spacing: Style.space(10)

          Item {
            width: parent.width
            height: Style.space(32)

            Text {
              text: root.t("OmniPal 控制中心")
              textFormat: Text.PlainText
              font.family: Style.font.family
              font.pixelSize: Style.font.heading
              color: root.foreground
              anchors.left: parent.left
              anchors.right: topRightRow.left
              anchors.rightMargin: Style.space(12)
              anchors.verticalCenter: parent.verticalCenter
              elide: Text.ElideRight
            }

            Row {
              id: topRightRow
              spacing: Style.space(10)
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter

              // 语言切换标识 (en / zh)，单击切换语言
              BorderSurface {
                id: settingsLangPill
                implicitWidth: settingsLangText.implicitWidth + Style.space(12)
                implicitHeight: settingsLangText.implicitHeight + Style.space(4)
                anchors.verticalCenter: parent.verticalCenter
                color: settingsLangMouse.containsMouse ? Style.normalFillFor(root.foreground, root.accent) : "transparent"
                borderSpec: Border.controlSpec(settingsLangMouse.containsMouse ? "selected" : "normal", root.foreground, root.accent)
                radius: Style.cornerRadius

                Text {
                  id: settingsLangText
                  textFormat: Text.PlainText
                  anchors.centerIn: parent
                  text: root.currentLang
                  color: settingsLangMouse.containsMouse ? root.accent : root.foreground
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  font.weight: Font.Medium
                }

                MouseArea {
                  id: settingsLangMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.toggleLanguage()
                }
              }

              Text {
                text: root.engineRunning ? root.t("运行时内存热切换引擎在线") : root.t("引擎未运行")
                textFormat: Text.PlainText
                font.family: Style.font.family
                font.pixelSize: Style.font.body
                color: Util.alpha(root.foreground, 0.55)
                anchors.verticalCenter: parent.verticalCenter
              }
            }
          }

          // ---------- 引擎状态广播条 ----------
          Card {
            width: parent.width
            height: Style.space(40)

            Item {
              anchors.fill: parent
              anchors.margins: Style.space(12)

              Text {
                anchors {
                  left: parent.left
                  right: parent.right
                  verticalCenter: parent.verticalCenter
                }
                textFormat: Text.PlainText
                text: root.engineRunning
                  ? ("Engine PID " + root.enginePid + " · "
                      + (root.currentLang === "en" ? ("Active: " + root.activeBindingsCount + " bindings") : ("当前覆盖 " + root.activeBindingsCount + " 组快捷键"))
                      + " · " + (root.currentLang === "en" && root.currentName === "原生" ? "Native" : root.currentName)
                      + (root.policyOverridden ? (" · " + (root.currentLang === "en" ? "overridden · " : "已覆盖 · ") + root.windowModeLabel(root.windowPolicy)) : ""))
                  : (root.currentLang === "en" ? "Engine not detected · Run omni-profile daemon to start" : "Engine 未检测到运行 · 执行 omni-profile daemon 启动常驻")
                font.family: Style.font.family
                font.pixelSize: Style.font.body
                color: root.engineRunning ? Commons.Color.muted : root.dangerColor
                elide: Text.ElideRight
              }
            }
          }
        }

        // ---------- 单页主体内容区（配置持久化 + 按应用自动切换规则） ----------
        Item {
          id: contentZone
          anchors {
            top: topZone.bottom; topMargin: Style.space(12)
            left: parent.left; right: parent.right
            bottom: parent.bottom
          }

          Flickable {
            anchors.fill: parent
            contentWidth: width
            contentHeight: settingsCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            Column {
              id: settingsCol
              width: parent.width
              spacing: Style.space(10)

              // --- 可选配置持久化控制卡片 ---
                Card {
                  id: persistCard
                  width: parent.width
                  height: persistCardBody.implicitHeight + Style.space(28)
                  borderSpec: Border.controlSpec(root.persistEnabled ? "selected" : "normal", root.foreground, root.okColor)

                  Column {
                    id: persistCardBody
                    anchors {
                      top: parent.top; topMargin: Style.space(14)
                      left: parent.left; leftMargin: Style.space(14)
                      right: parent.right; rightMargin: Style.space(14)
                    }
                    spacing: Style.space(8)

                    Item {
                      width: parent.width
                      height: Style.space(34)

                      Row {
                        spacing: Style.space(8)
                        anchors.left: parent.left
                        anchors.right: persistSwitch.left
                        anchors.rightMargin: Style.space(12)
                        anchors.verticalCenter: parent.verticalCenter

                        Text {
                          font.family: Style.font.family
                          textFormat: Text.PlainText
                          anchors.verticalCenter: parent.verticalCenter
                          text: Icons.glyph.save
                          font.pixelSize: Style.font.body
                          color: root.foreground
                        }
                        Text {
                          anchors.verticalCenter: parent.verticalCenter
                          textFormat: Text.PlainText
                          text: root.t("重启后记住我的设置")
                          font.family: Style.font.family
                          font.pixelSize: Style.font.body
                          color: root.foreground
                        }
                      }

                      ToggleSwitch {
                        id: persistSwitch
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        checked: root.persistEnabled
                        busy: root.persistBusy
                        interactive: !root.persistBusy
                        foreground: root.foreground
                        accent: root.okColor
                        onToggled: root.togglePersist()
                      }
                    }

                    Text {
                      width: parent.width
                      textFormat: Text.PlainText
                      text: root.t("默认开启，关机或重启后自动恢复上次使用的模式与窗口策略；关闭时重启恢复默认。")
                      font.family: Style.font.family
                      font.pixelSize: Style.font.body
                      color: Util.alpha(root.foreground, 0.7)
                      wrapMode: Text.Wrap
                    }

                    Card {
                      width: parent.width
                      height: persistStatusText.implicitHeight + Style.space(12)
                      borderSpec: Border.none()

                      Text {
                        id: persistStatusText
                        anchors { fill: parent; leftMargin: Style.space(10); rightMargin: Style.space(10); topMargin: Style.space(6); bottomMargin: Style.space(6) }
                        textFormat: Text.PlainText
                        text: root.persistBusy
                          ? root.t("正在同步持久化状态…")
                          : (root.persistEnabled
                              ? (root.currentLang === "en"
                                  ? ("Enabled · Remembers config: " + (root.persistProfile === "omarchy" ? "Native" : root.modeNameOf(root.persistProfile)) + " (" + root.persistProfile + ")" + (root.persistPolicy ? " · " + root.policyLabel(root.persistPolicy) : "") + (root.persistUpdatedAt ? " · updated " + root.fmtTs(root.persistUpdatedAt) : ""))
                                  : ("已启用 · 自动记忆关机前配置：" + root.modeNameOf(root.persistProfile) + "（" + root.persistProfile + "）" + (root.persistPolicy ? " · " + root.policyLabel(root.persistPolicy) : "") + (root.persistUpdatedAt ? " · 更新于 " + root.fmtTs(root.persistUpdatedAt) : "")))
                              : root.t("已禁用 · 重启后恢复默认设置"))
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: root.persistEnabled ? root.okColor : Util.alpha(root.foreground, 0.65)
                        wrapMode: Text.Wrap
                        elide: Text.ElideRight
                        maximumLineCount: 2
                      }
                    }
                  }
                }

              // --- 按应用自动切换规则（总开关与默认模式） ---
              Card {
                  width: parent.width
                  implicitHeight: rulesMasterCol.implicitHeight + Style.space(24)
                  height: implicitHeight

                  Column {
                    id: rulesMasterCol
                    anchors {
                      top: parent.top; left: parent.left; right: parent.right
                      margins: Style.space(12)
                    }
                    spacing: Style.space(8)

                    Row {
                      spacing: Style.space(8)
                      Text {
                        anchors.verticalCenter: parent.verticalCenter
                        textFormat: Text.PlainText
                        text: root.t("按应用自动切换")
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: root.foreground
                      }
                      ToggleSwitch {
                        anchors.verticalCenter: parent.verticalCenter
                        checked: root.appRulesEnabled
                        foreground: root.foreground
                        accent: root.okColor
                        onToggled: root.runRules([root.appRulesEnabled ? "disable" : "enable"])
                      }
                      Text {
                        anchors.verticalCenter: parent.verticalCenter
                        textFormat: Text.PlainText
                        text: root.appRulesEnabled ? root.t("已启用") : root.t("已停用")
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: Commons.Color.muted
                      }
                    }

                    Flow {
                      width: parent.width
                      spacing: Style.space(6)
                      Text {
                        height: Style.space(26)
                        verticalAlignment: Text.AlignVCenter
                        textFormat: Text.PlainText
                        text: root.t("没有匹配时：")
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: Util.alpha(root.foreground, 0.7)
                      }
                      Repeater {
                        model: [{ id: "none", label: root.t("手动选择的模式") }].concat(root.modeItems.map(function(m) { return { id: m.id, icon: Icons.mode(m.id), label: (root.currentLang === "en" && m.name === "原生" ? "Native" : (m.name || m.id)) } }))
                        delegate: Chip {
                          id: defChip
                          required property var modelData
                          text: modelData.label
                          selected: (root.appRulesDefault || "none") === modelData.id
                          onClicked: root.runRules(["default", defChip.modelData.id])
                        }
                      }
                    }
                  }
                }

                // --- 规则列表 ---
                Repeater {
                  model: root.appRules
                  delegate: BorderSurface {
                    id: ruleRow
                    required property var modelData
                    required property int index
                    readonly property bool active: root.appRuleMatch && root.appRuleMatch.rule
                      && root.appRuleMatch.rule["class"] === modelData["class"]
                    width: settingsCol.width
                    implicitHeight: Math.max(Style.space(40), Math.max(ruleLeftRow.implicitHeight, ruleRightRow.implicitHeight) + Style.space(12))
                    height: implicitHeight
                    radius: Style.cornerRadius
                    color: active ? Style.selectedFillFor(root.foreground, root.accent) : Style.normalFillFor(root.foreground, root.accent)
                    borderSpec: Border.controlSpec(active ? "focus" : "normal", root.foreground, root.accent)
                    opacity: modelData.enabled === false ? 0.5 : 1.0

                    Row {
                      id: ruleLeftRow
                      anchors {
                        left: parent.left; leftMargin: Style.space(12)
                        right: ruleRightRow.left; rightMargin: Style.space(10)
                        verticalCenter: parent.verticalCenter
                      }
                      spacing: Style.space(8)
                      Text {
                        id: ruleIdxTxt
                        textFormat: Text.PlainText
                        text: (ruleRow.index + 1) + "."
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: Util.alpha(root.foreground, 0.5)
                        anchors.verticalCenter: parent.verticalCenter
                      }
                      Text {
                        textFormat: Text.PlainText
                        text: String(ruleRow.modelData["class"] || "")
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: root.foreground
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, Math.max(Style.space(60), ruleLeftRow.width - ruleIdxTxt.implicitWidth - ruleMatchTxt.implicitWidth - ruleModeTxt.implicitWidth - Style.space(28)))
                        anchors.verticalCenter: parent.verticalCenter
                      }
                      Text {
                        id: ruleMatchTxt
                        textFormat: Text.PlainText
                        text: root.t(({ exact: "精确", prefix: "前缀", regex: "正则" })[ruleRow.modelData.match || "exact"] || "精确")
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: Util.alpha(root.foreground, 0.55)
                        anchors.verticalCenter: parent.verticalCenter
                      }
                      Text {
                        id: ruleModeTxt
                        textFormat: Text.PlainText
                        text: "→ " + String(ruleRow.modelData.mode || "")
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body
                        color: root.accent
                        anchors.verticalCenter: parent.verticalCenter
                      }
                    }

                    Row {
                      id: ruleRightRow
                      anchors { right: parent.right; rightMargin: Style.space(10); verticalCenter: parent.verticalCenter }
                      spacing: Style.space(6)
                      Chip {
                        text: ruleRow.modelData.enabled === false ? root.t("启用") : root.t("停用")
                        foreground: root.foreground
                        accent: root.accent
                        onClicked: root.toggleRuleClass(ruleRow.modelData["class"], ruleRow.modelData.match)
                      }
                      Chip {
                        text: root.t("删除")
                        foreground: root.dangerColor
                        accent: root.dangerColor
                        onClicked: root.removeRuleClass(ruleRow.modelData["class"], ruleRow.modelData.match)
                      }
                    }
                  }
                }

                Text {
                  visible: root.appRules.length === 0
                  width: parent.width
                  horizontalAlignment: Text.AlignHCenter
                  textFormat: Text.PlainText
                  text: root.t("还没有规则。下面填好窗口类名和模式就能添加，比如 code 对应 mac。")
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: Util.alpha(root.foreground, 0.55)
                  wrapMode: Text.Wrap
                }

                // --- 添加规则 ---
                Card {
                  width: parent.width
                  implicitHeight: addRuleCol.implicitHeight + Style.space(24)
                  height: implicitHeight

                  Column {
                    id: addRuleCol
                    anchors {
                      top: parent.top; left: parent.left; right: parent.right
                      margins: Style.space(12)
                    }
                    spacing: Style.space(8)

                    Flow {
                      width: parent.width
                      spacing: Style.space(8)
                      TextField {
                        id: classInput
                        width: Style.space(180)
                        text: root.newRuleClass
                        onTextEdited: root.newRuleClass = text
                        placeholderText: root.t("窗口类名")
                        foreground: root.foreground
                        accent: root.accent
                        Keys.onTabPressed: function(event) { event.accepted = true }
                        Keys.onBacktabPressed: function(event) { event.accepted = true }
                        Keys.onEscapePressed: function(event) {
                          keyCatcher.forceActiveFocus()
                          event.accepted = true
                        }
                        Keys.onReturnPressed: function(event) {
                          root.addRuleFromForm()
                          event.accepted = true
                        }
                      }
                      Chip {
                        text: root.t("填入当前应用")
                        onClicked: activeWinProc.running = true
                      }
                      ButtonGroup {
                        options: [{ value: "exact", label: root.t("精确") }, { value: "prefix", label: root.t("前缀") }, { value: "regex", label: root.t("正则") }]
                        value: root.newRuleMatch
                        foreground: root.foreground
                        background: "transparent"
                        accent: root.accent
                        fontSize: Style.font.body
                        onChanged: function(v) { root.newRuleMatch = v }
                      }
                    }

                    Flow {
                      width: parent.width
                      spacing: Style.space(6)
                      Repeater {
                        model: root.modeItems
                        delegate: Chip {
                          id: modeChip
                          required property var modelData
                          required property int index
                          iconText: Icons.mode(modelData.id)
                          text: modelData.id
                          selected: root.newRuleMode === modelData.id
                          onClicked: root.newRuleMode = modeChip.modelData.id
                        }
                      }
                      Chip {
                        readonly property bool ready: root.newRuleClass.trim() !== "" && root.newRuleMode !== ""
                        text: root.t("添加")
                        iconText: Icons.glyph.plus
                        active: ready
                        enabled: ready
                        opacity: ready ? 1.0 : 0.5
                        onClicked: root.addRuleFromForm()
                      }
                    }
                  }
                }

                // --- 当前匹配 ---
                Text {
                  width: parent.width
                  textFormat: Text.PlainText
                  text: root.rulesError !== "" ? root.rulesError
                    : (root.appRuleMatch && root.appRuleMatch.window_class
                      ? (root.currentLang === "en"
                          ? ("Active app " + root.appRuleMatch.window_class + ": " + (root.appRuleMatch.rule ? ("matched rule, switched to " + root.appRuleMatch.rule.mode) : "no rule matched"))
                          : ("当前应用 " + root.appRuleMatch.window_class + "：" + (root.appRuleMatch.rule ? ("命中规则，切到 " + root.appRuleMatch.rule.mode) : "没有命中规则")))
                      : (root.currentLang === "en" ? "Once daemon runs, active app matched rules will show here" : "守护进程运行后，这里会显示当前应用匹配到的规则"))
                  wrapMode: Text.WordWrap
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: root.rulesError !== "" ? root.dangerColor : Util.alpha(root.foreground, 0.65)
                }

                Text {
                  width: parent.width
                  textFormat: Text.PlainText
                  text: root.fixedKeysText
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  color: Commons.Color.muted
                  wrapMode: Text.Wrap
                }
              }
            }
          }
        }
      }
    }
  }
