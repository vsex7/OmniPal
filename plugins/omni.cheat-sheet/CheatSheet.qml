pragma ComponentBehavior: Bound
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Icons.js" as Icons
import "CheatSheetData.js" as SheetData
import "Takeovers.js" as Takeovers
import "I18n.js" as I18n

// OmniPal 快捷键对照表 HUD（omni.cheat-sheet）
//
// 职责边界（AGENTS.md 铁律 1/2/3/5）：
//   • 只读展示：不注入绑定、不解绑、不写任何配置文件。
//   • 键位数据只来自 Engine：`omni-profile cheatsheet --bundle --json`（单次调用
//     返回状态、各模式键位与接管差异；旧版 CLI 自动降级为分步读取）。本文件不存在任何键位副本。
//   • 拿不到数据时展示可操作的提示文本，不抛异常（优雅降级）。
Item {
  id: root

  // ------------------------------------------------------- host contract
  property string omarchyPath: Quickshell.env("OMARCHY_PATH")
  property var shell: null
  property var manifest: null

  // ---------------------------------------------------------- view state
  property bool opened: false
  readonly property string cliPathEnv: (Quickshell.env("HOME") || "/root") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin")
  property string langPath: (Quickshell.env("XDG_CONFIG_HOME") || (Quickshell.env("HOME") + "/.config")) + "/omnipal/language"
  property string langOverride: ""
  readonly property string currentLang: (root.langOverride === "en" || root.langOverride === "zh")
    ? root.langOverride
    : (String(Commons.I18n.language || "").trim().toLowerCase().slice(0, 2) === "zh" ? "zh" : "en")
  function t(text) { return I18n.t(text, root.currentLang) }

  onCurrentLangChanged: {
    if (root.opened || root.hasAnyRows) root.applyFilter()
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

  property var engineState: ({})
  property bool stateKnown: false
  property var winRows: []
  property var macRows: []
  property var omaRows: []
  readonly property bool hasAnyRows: root.winRows.length > 0 || root.macRows.length > 0 || root.omaRows.length > 0

  property var groups: []
  property var categories: []
  property string selectedCategory: "all"
  property string viewMode: "all" // "all" (4-col matrix) | "current" (focused active mode)
  property int bindingCount: 0
  property bool loading: false
  property string errorKind: ""
  property string errorMessage: ""
  property string errorCommand: ""
  property string filterText: ""
  property var doctorData: null
  property var takeover: ({ status: "unknown", items: [], hint: "" })
  property var takeoverRows: []
  property bool takeoverExpanded: false
  property bool guideShown: false
  property var platformPref: ({})
  readonly property string recommendedMode: String((root.platformPref && root.platformPref.recommended_profile) || "")
  property string switchingMode: ""
  property string guideError: ""
  property var hoveredItem: null
  property int fetchSeq: 0

  // Live Modifier Highlight 状态：按住 Super/Alt/Ctrl/Shift 时高亮当前模式匹配项
  property var liveMods: ({})
  property bool modsActive: false

  readonly property string activeMode: root.stateKnown ? String(root.engineState.mode || "omarchy").toLowerCase() : "omarchy"
  readonly property bool canFocusCurrentMode: root.activeMode === "windows" || root.activeMode === "mac" || root.activeMode === "omarchy"
  readonly property bool isSingleModeView: root.viewMode === "current" && root.canFocusCurrentMode
  readonly property string activeModeDisplayName: {
    const known = SheetData.modeDisplayName(root.activeMode, root.currentLang)
    if (root.activeMode === "windows" || root.activeMode === "mac" || root.activeMode === "omarchy") return known
    return String((root.engineState && root.engineState.name) || known || root.activeMode)
  }
  readonly property string effectiveWindowModeLabel: {
    const wm = String((root.engineState && root.engineState.effective_window_mode) || "").toLowerCase()
    if (wm === "floating") return root.t("浮动")
    if (wm === "scrolling") return root.t("滚动")
    if (wm === "tiled") return root.t("平铺")
    return ""
  }
  readonly property int activeBindingsCount: {
    const n = Number(root.engineState && root.engineState.active_bindings_count)
    return isNaN(n) || n < 0 ? 0 : n
  }
  property var appRule: null
  readonly property string appRuleLabel: {
    if (!root.appRule || !root.appRule.rule) return ""
    const targetMode = SheetData.modeDisplayName(String(root.appRule.rule.mode || ""), root.currentLang)
    return root.t("应用规则") + " · " + String(root.appRule.window_class || "") + " → " + targetMode
  }
  readonly property string engineStatusText: {
    if (!root.stateKnown) return root.t("Engine 状态未知")
    const st = String(root.engineState.status || "")
    if (st === "stopped") return root.t("Engine 未运行")
    const parts = [root.activeModeDisplayName]
    if (root.effectiveWindowModeLabel !== "") parts.push(root.effectiveWindowModeLabel)
    if (st === "active" && root.activeBindingsCount > 0) {
      parts.push(root.currentLang === "en"
        ? (root.activeBindingsCount + " " + root.t("项快捷键"))
        : (root.activeBindingsCount + " 项"))
    } else if (st === "native") {
      parts.push(root.t("原生"))
    }
    if (root.appRuleLabel !== "") parts.push(root.appRuleLabel)
    return parts.join(" · ")
  }

  function applyFilter() {
    const query = root.filterText.trim()
    const onlyMode = root.isSingleModeView ? root.activeMode : ""
    let res = SheetData.buildMatrixGroups(
      root.winRows, root.macRows, root.omaRows,
      query, root.currentLang, root.selectedCategory, onlyMode
    )
    // If selectedCategory no longer exists after switching viewMode, fall back to "all".
    let catValid = root.selectedCategory === "all"
    if (!catValid && res.categories) {
      for (let ci = 0; ci < res.categories.length; ci++) {
        if (res.categories[ci].id === root.selectedCategory) { catValid = true; break }
      }
    }
    if (!catValid) {
      root.selectedCategory = "all"
      res = SheetData.buildMatrixGroups(
        root.winRows, root.macRows, root.omaRows,
        query, root.currentLang, "all", onlyMode
      )
    }
    root.categories = res.categories || []
    root.groups = res.groups
    root.bindingCount = res.count
    root.hoveredItem = null

    root.takeover = Takeovers.forMode(root.doctorData, root.activeMode, root.currentLang)
    const tRows = []
    if (root.takeover.items && root.takeover.items.length > 0) {
      const q = query.toLowerCase()
      for (let i = 0; i < root.takeover.items.length; i++) {
        const e = root.takeover.items[i]
        const row = {
          key: e.key,
          name: e.name + (e.fixed ? root.t("（固定入口）") : ""),
          was: root.t("原来的功能：") + e.was
        }
        const hay = (SheetData.searchableKeyText(e.key, root.activeMode) + " " + e.combo + " " + row.name + " " + row.was).toLowerCase()
        if (!q || hay.indexOf(q) >= 0) {
          tRows.push(row)
        }
      }
    }
    root.takeoverRows = tRows
  }

  function selectCategory(catId) {
    const next = String(catId || "all")
    if (root.selectedCategory === next) return
    root.selectedCategory = next
    root.applyFilter()
    body.contentY = 0
    root.ensureCategoryPillVisible(next)
  }

  function cycleCategory(delta) {
    if (!root.categories || root.categories.length <= 1) return
    let idx = 0
    for (let i = 0; i < root.categories.length; i++) {
      if (root.categories[i].id === root.selectedCategory) { idx = i; break }
    }
    const n = root.categories.length
    const nextIdx = (idx + delta + n) % n
    root.selectCategory(root.categories[nextIdx].id)
  }

  function ensureCategoryPillVisible(catId) {
    for (let i = 0; i < catRepeater.count; i++) {
      const entry = root.categories[i]
      const entryId = String((entry && entry.id) || "all")
      const item = catRepeater.itemAt(i)
      if (!item || entryId !== catId) continue
      const left = item.x
      const right = item.x + item.width
      if (left < catFlick.contentX) {
        catFlick.contentX = left
      } else if (right > catFlick.contentX + catFlick.width) {
        catFlick.contentX = Math.max(0, right - catFlick.width)
      }
      break
    }
  }

  function setViewMode(mode) {
    const next = mode === "current" ? "current" : "all"
    if (root.viewMode === next) return
    root.viewMode = next
    root.applyFilter()
    body.contentY = 0
  }

  function toggleViewMode() {
    if (!root.canFocusCurrentMode) return
    root.setViewMode(root.viewMode === "all" ? "current" : "all")
  }

  function focusSearch() {
    searchInput.forceActiveFocus()
  }

  function syncMods(mask) {
    const mods = {
      super: (mask & Qt.MetaModifier) !== 0,
      alt: (mask & Qt.AltModifier) !== 0,
      ctrl: (mask & Qt.ControlModifier) !== 0,
      shift: (mask & Qt.ShiftModifier) !== 0
    }
    root.modsActive = mods.super || mods.alt || mods.ctrl || mods.shift
    root.liveMods = mods
  }

  function clearMods() {
    root.liveMods = ({})
    root.modsActive = false
  }

  readonly property string pluginId: (root.manifest && root.manifest.id) || "omni.cheat-sheet"
  readonly property string reqMark: "<<<OMNI_REQ>>>"
  readonly property string bundleMark: "<<<OMNI_BUNDLE>>>"
  readonly property string rcMark: "<<<OMNI_RC>>>"

  // ------------------------------------------------------------ theming
  property color background: Commons.Color.menu.background
  property color foreground: Commons.Color.menu.text
  property color border: Commons.Color.menu.border
  property var borderSpec: Border.surfaceSpec("menu", "border", border, Math.max(1, Style.space(2)))
  property color scrim: Commons.Color.menu.scrim
  property color accent: Commons.Color.menu.selectedText
  readonly property string fontFamily: Style.font.menuFamily

  readonly property color gridLine: Util.alpha(root.foreground, 0.14)
  readonly property color gridLineSoft: Util.alpha(root.foreground, 0.08)
  readonly property color tableHeaderBg: Util.alpha(root.foreground, 0.05)
  readonly property color groupRowBg: Util.alpha(root.foreground, 0.035)
  readonly property color activeColTint: Util.alpha(root.accent, 0.045)
  readonly property color zebraRowBg: Util.alpha(root.foreground, 0.018)

  readonly property int cornerRadius: Style.cornerRadius
  readonly property int titleHeight: Math.max(Style.space(36), Style.font.heading + Style.space(14))
  readonly property int filterBarHeight: Math.max(Style.space(26), Style.font.body + Style.space(10))
  readonly property int tableHeaderHeight: Math.max(Style.space(32), Style.font.body + Style.space(14))
  readonly property int blockGap: Style.space(10)
  readonly property int footerHeight: Style.space(20)
  readonly property int minRowHeight: Math.max(Style.space(32), Style.font.body + Style.space(16))
  readonly property int groupHeaderHeight: Math.max(Style.space(26), Style.font.body + Style.space(10))
  readonly property int placeholderHeight: Style.space(112)
  readonly property int contentMargin: Style.spacing.panelPadding
  readonly property bool showFilterBar: root.hasAnyRows

  readonly property int maxCardHeight: panel.height - Style.space(56)
  readonly property int cardWidth: Math.min(panel.width - Style.space(48),
    Math.max(Style.space(720), Math.min(Style.space(1060), Math.round(panel.width * 0.72))))
  readonly property int innerWidth: root.cardWidth - card.contentLeftInset - card.contentRightInset
  // Exact inner content width inside tableHeader & tableFrame (excluding 1px left + 1px right border)
  readonly property int tableInnerWidth: Math.max(Style.space(400), root.innerWidth - 2)

  // 4-column widths (Shortcut | Windows 11 | macOS | Omarchy) summing to tableInnerWidth
  readonly property int colActionWidth: Math.round(root.tableInnerWidth * 0.25)
  readonly property int colWinWidth: Math.round(root.tableInnerWidth * 0.25)
  readonly property int colMacWidth: Math.round(root.tableInnerWidth * 0.25)
  readonly property int colOmaWidth: root.tableInnerWidth - root.colActionWidth - root.colWinWidth - root.colMacWidth

  // 2-column focused widths (Shortcut | Active Mode) summing to tableInnerWidth
  readonly property int colFocusActionWidth: Math.round(root.tableInnerWidth * 0.56)
  readonly property int colFocusKeyWidth: root.tableInnerWidth - root.colFocusActionWidth

  readonly property int chromeHeight: card.contentTopInset + card.contentBottomInset
    + root.titleHeight
    + (root.showFilterBar ? root.blockGap + root.filterBarHeight : 0)
    + root.blockGap
    + (root.groups.length > 0 ? root.tableHeaderHeight - 1 : 0)
    + root.blockGap
    + root.footerHeight
  readonly property int bodyViewportHeight: root.groups.length > 0
    ? Math.min(Math.max(Style.space(120), tableColumn.implicitHeight + 2),
        Math.max(Style.space(120), root.maxCardHeight - root.chromeHeight))
    : root.placeholderHeight
  readonly property int cardHeight: root.chromeHeight + root.bodyViewportHeight

  // 首次登录引导检测
  Timer {
    id: onboardingTimer
    interval: 4000
    running: true
    repeat: false
    onTriggered: onboardingProc.running = true
  }

  Process {
    id: onboardingProc
    command: ["env", "PATH=" + root.cliPathEnv, "omni-profile", "onboarding", "claim", "--json"]
    stdout: StdioCollector {
      id: onboardingOut
      waitForEnd: true
    }
    onExited: function(exitCode) {
      if (exitCode !== 0) return
      let r = ({})
      try { r = JSON.parse(onboardingOut.text || "{}") } catch (e) { r = ({}) }
      if (r.show !== true) return
      if (root.shell && typeof root.shell.summon === "function") root.shell.summon(root.pluginId, '{"guide":true}')
      else root.open('{"guide":true}')
    }
  }

  FileView {
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/omnipal/app_rule.json"
    watchChanges: true
    printErrors: false
    onLoaded: { try { root.appRule = JSON.parse(text()) } catch (e) { root.appRule = null } }
    onLoadFailed: root.appRule = null
    onFileChanged: reload()
  }

  readonly property var fixedRows: {
    const src = root.omaRows.length > 0 ? root.omaRows : root.winRows
    const out = []
    for (let i = 0; i < src.length; i++) {
      const r = src[i]
      if (r && r.fixed === true) out.push({ combo: Takeovers.prettyCombo(r.fixed_key), name: String(r.name || "") })
    }
    return out
  }

  function fixedCombo(action) {
    const src = root.omaRows.length > 0 ? root.omaRows : root.winRows
    for (let i = 0; i < src.length; i++) {
      const r = src[i]
      if (r && r.fixed === true && r.action === action) return Takeovers.prettyCombo(r.fixed_key)
    }
    return ""
  }

  Process {
    id: guideSwitchProc
    onExited: function(exitCode) {
      root.switchingMode = ""
      if (exitCode === 0) {
        root.guideError = ""
        root.refresh()
      } else {
        root.guideError = root.currentLang === "en"
          ? ("Switch failed (exit " + exitCode + "), please retry or run omni-profile doctor.")
          : ("切换失败（退出码 " + exitCode + "），请重试或运行 omni-profile doctor 诊断。")
      }
    }
  }

  function selectGuideMode(modeId) {
    const id = String(modeId || "").toLowerCase().trim()
    if (id !== "windows" && id !== "mac" && id !== "omarchy") return
    if (guideSwitchProc.running) return
    root.guideError = ""
    root.switchingMode = id
    guideSwitchProc.command = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "switch", id]
    guideSwitchProc.running = true
  }

  function openSettings() {
    root.guideShown = false
    root.dismiss()
    Quickshell.execDetached(["omarchy-shell", "shell", "summon", "omni.settings", "{}"])
  }

  readonly property var guideSteps: [
    {
      title: root.currentLang === "en" ? "Which shortcuts feel natural?" : "你更习惯哪套快捷键？",
      body: root.currentLang === "en"
        ? "Pick a profile below to apply immediately. You can switch or restore Native anytime from the top-bar right-click menu:"
        : "直接在下面选一套模式立即生效，之后随时可在顶栏右键菜单里切换或还原原生："
    },
    { title: root.t("记住三个固定快捷键"), body: root.t("下面三个键在所有模式里都一样：") },
    {
      title: root.t("与 Omarchy 原生协同"),
      body: root.currentLang === "en"
        ? "Super+Space opens Omarchy Menu; Super+L cycles workspace layout (in macOS mode, focuses browser address bar and cycles layout in other apps); Super+M minimizes to Dock. Add app rules in Settings to auto-switch by active window."
        : "Super+Space 打开 Omarchy 菜单，Super+L 切换工作区布局（macOS 模式下在浏览器聚焦地址栏、其他应用切布局），Super+M 最小化到 Dock；在设置里添加应用规则可按当前窗口自动换模式。"
    }
  ]

  // -------------------------------------------------------- data plumbing

  function open(payloadJson) {
    let payload = ({})
    try { payload = JSON.parse(payloadJson || "{}") } catch (e) { payload = ({}) }

    root.guideShown = payload.guide === true
    root.guideError = ""
    root.viewMode = payload.view === "all" ? "all" : "current"
    root.selectedCategory = "all"
    root.filterText = ""
    root.takeoverExpanded = false
    root.hoveredItem = null
    root.clearMods()
    if (searchInput) searchInput.text = ""
    root.opened = true
    langFile.reload()
    root.refresh()
    root.focusContent()
  }

  function close() {
    root.opened = false
    root.hoveredItem = null
    root.clearMods()
  }

  function dismiss() {
    root.opened = false
    root.hoveredItem = null
    root.clearMods()
    if (root.shell && typeof root.shell.hide === "function") root.shell.hide(root.pluginId)
  }

  function toggle() {
    if (root.opened) root.dismiss()
    else root.open("{}")
  }

  function focusContent() {
    keyCatcher.forceActiveFocus()
    if (!keyCatcher.activeFocus) {
      focusRetry.retryCount = 0
      focusRetry.restart()
    }
  }

  function refresh() {
    root.fetchSeq += 1
    const seqStr = String(root.fetchSeq)
    root.errorKind = ""
    root.errorMessage = ""
    root.errorCommand = ""
    root.loading = true
    dataProc.running = false
    dataProc.command = [
      "env", "PATH=" + root.cliPathEnv,
      "bash", "-c",
      "echo \"<<<OMNI_REQ>>>$0\"; " +
      "if ! command -v omni-profile >/dev/null 2>&1; then echo NO_CLI; exit 0; fi; " +
      "bundle=$(omni-profile cheatsheet --bundle --json 2>/dev/null); brc=$?; " +
      "echo '<<<OMNI_BUNDLE>>>'; printf '%s\\n' \"$bundle\"; " +
      "echo \"<<<OMNI_RC>>>$brc\"; exit 0",
      seqStr
    ]
    dataProc.running = true
  }

  function failWith(kind, command, message) {
    root.errorKind = kind
    root.errorCommand = command
    root.errorMessage = message
    root.winRows = []
    root.macRows = []
    root.omaRows = []
    root.categories = []
    root.groups = []
    root.bindingCount = 0
    root.hoveredItem = null
  }

  function applyFetch(exitCode, raw) {
    const text = String(raw || "")
    let reqSeq = -1
    let hasBundle = false
    let bundleJson = ""
    let sheetRc = -1
    let inBundle = false
    const lines = text.split("\n")
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i]
      if (line.indexOf(root.reqMark) === 0) {
        reqSeq = parseInt(line.slice(root.reqMark.length), 10)
        continue
      }
      if (line === root.bundleMark) { hasBundle = true; inBundle = true; continue }
      if (line.indexOf(root.rcMark) === 0) {
        inBundle = false
        sheetRc = parseInt(line.slice(root.rcMark.length), 10)
        continue
      }
      if (inBundle) bundleJson += line + "\n"
    }

    if (reqSeq !== root.fetchSeq) return
    root.loading = false

    if (/^NO_CLI$/m.test(text.trim())) {
      root.stateKnown = false
      root.failWith("no-cli", "omni-profile status",
        root.t("请先安装 OmniPal（项目内执行 ./scripts/install.sh），再启用本插件。"))
      return
    }

    if (exitCode !== 0 || sheetRc !== 0 || !hasBundle) {
      root.failWith("cli-failed", "omni-profile cheatsheet --bundle --json",
        root.currentLang === "en"
          ? ("Failed to read shortcuts (exit code " + (exitCode || sheetRc) + "). Verify Engine and profiles/*.json.")
          : ("读取快捷键失败（退出码 " + (exitCode || sheetRc) + "）。请确认 Engine 与模式文件（profiles/*.json）完好。"))
      return
    }

    let bundle = null
    try { bundle = JSON.parse(bundleJson) } catch (e) { bundle = null }
    if (!bundle || typeof bundle !== "object" || Array.isArray(bundle)
        || !bundle.modes || typeof bundle.modes !== "object") {
      root.failWith("bad-json", "omni-profile cheatsheet --bundle --json",
        root.currentLang === "en"
          ? "cheatsheet bundle output is invalid JSON; ensure omni-profile and plugins match versions."
          : "cheatsheet 聚合输出格式无效。omni-profile 与插件需要同版本。")
      return
    }
    if (bundle.status && typeof bundle.status === "object" && !Array.isArray(bundle.status)) {
      root.engineState = bundle.status
      root.stateKnown = true
    } else {
      root.engineState = ({})
      root.stateKnown = false
    }
    const w = Array.isArray(bundle.modes.windows) ? bundle.modes.windows : null
    const m = Array.isArray(bundle.modes.mac) ? bundle.modes.mac : null
    const o = Array.isArray(bundle.modes.omarchy) ? bundle.modes.omarchy : null
    if (!w && !m && !o) {
      root.failWith("bad-json", "omni-profile cheatsheet --bundle --json",
        root.currentLang === "en"
          ? "cheatsheet bundle contains no mode arrays; ensure omni-profile and plugins match versions."
          : "cheatsheet 聚合输出缺少模式键位数组。omni-profile 与插件需要同版本。")
      return
    }
    root.winRows = w || []
    root.macRows = m || []
    root.omaRows = o || []
    root.platformPref = (bundle.platform && typeof bundle.platform === "object" && !Array.isArray(bundle.platform)) ? bundle.platform : ({})
    root.doctorData = Takeovers.parseDoctor(bundle.doctor || null)
    root.applyFilter()
    root.errorKind = ""
    root.errorCommand = ""
    root.errorMessage = ""
  }

  Process {
    id: dataProc
    stdout: StdioCollector {
      id: dataOut
      waitForEnd: true
    }
    onExited: function(exitCode) {
      root.applyFetch(exitCode, dataOut.text)
    }
  }

  Timer {
    id: focusRetry
    interval: 40
    repeat: true
    property int retryCount: 0
    onTriggered: {
      retryCount++
      keyCatcher.forceActiveFocus()
      if (keyCatcher.activeFocus || !root.opened || retryCount >= 25) {
        retryCount = 0
        stop()
      }
    }
  }

  OverlayWindow {
    id: panel
    shown: root.opened
    WlrLayershell.namespace: "omni-cheat-sheet"

    Rectangle {
      anchors.fill: parent
      color: root.scrim
    }

    MouseArea {
      anchors.fill: parent
      onClicked: root.dismiss()
    }

    BorderSurface {
      id: card
      width: root.cardWidth
      height: root.cardHeight
      radius: root.cornerRadius
      anchors.centerIn: parent
      color: root.background
      borderSpec: root.borderSpec
      padding: root.contentMargin

      MouseArea { anchors.fill: parent; onClicked: {} }

      Item {
        id: keyCatcher
        anchors.fill: parent
        focus: true

        Keys.priority: Keys.BeforeItem
        Keys.onPressed: function(event) {
          root.syncMods(event.modifiers)
          const scrollFloor = 0
          const scrollCeil = Math.max(0, body.contentHeight - body.height)
          if (event.key === Qt.Key_Escape) {
            if (root.guideShown) root.guideShown = false
            else root.dismiss()
            event.accepted = true
          } else if (event.key === Qt.Key_G) {
            root.guideShown = !root.guideShown
            event.accepted = true
          } else if (root.guideShown && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
            root.guideShown = false
            event.accepted = true
          } else if (!root.guideShown && event.key === Qt.Key_T) {
            if (root.takeoverRows.length > 0) root.takeoverExpanded = !root.takeoverExpanded
            event.accepted = true
          } else if (!root.guideShown && event.key === Qt.Key_V) {
            if (root.hasAnyRows) root.toggleViewMode()
            event.accepted = true
          } else if (!root.guideShown && (event.key === Qt.Key_Tab || event.key === Qt.Key_Backtab)) {
            const backward = event.key === Qt.Key_Backtab || (event.modifiers & Qt.ShiftModifier) !== 0
            root.cycleCategory(backward ? -1 : 1)
            event.accepted = true
          } else if (event.key === Qt.Key_Slash) {
            root.focusSearch()
            event.accepted = true
          } else if (event.key === Qt.Key_R) {
            root.refresh()
            event.accepted = true
          } else if (event.key === Qt.Key_Up) {
            body.contentY = Math.max(scrollFloor, body.contentY - root.minRowHeight)
            event.accepted = true
          } else if (event.key === Qt.Key_Down) {
            body.contentY = Math.min(scrollCeil, body.contentY + root.minRowHeight)
            event.accepted = true
          } else if (event.key === Qt.Key_PageUp) {
            body.contentY = Math.max(scrollFloor, body.contentY - body.height)
            event.accepted = true
          } else if (event.key === Qt.Key_PageDown) {
            body.contentY = Math.min(scrollCeil, body.contentY + body.height)
            event.accepted = true
          } else if (event.key === Qt.Key_Home) {
            body.contentY = scrollFloor
            event.accepted = true
          } else if (event.key === Qt.Key_End) {
            body.contentY = scrollCeil
            event.accepted = true
          }
        }
        Keys.onReleased: function(event) {
          root.syncMods(event.modifiers)
        }
      }

      // ----------------------------------------------------------- header
      Item {
        id: header
        anchors.top: parent.top
        anchors.topMargin: card.contentTopInset
        anchors.left: parent.left
        anchors.leftMargin: card.contentLeftInset
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        height: root.titleHeight

        Item {
          id: headerLeft
          anchors.left: parent.left
          anchors.right: searchInput.left
          anchors.rightMargin: Style.space(12)
          anchors.top: parent.top
          anchors.bottom: parent.bottom

          Text {
            id: titleText
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: root.t("快捷键对照表")
            color: root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.heading
            font.weight: Font.Medium
          }

          BorderSurface {
            id: statusPill
            readonly property int availWidth: Math.max(0, headerLeft.width - titleText.implicitWidth - Style.space(12))
            readonly property int desiredWidth: statusDot.width + Style.space(6) + statusLabel.implicitWidth + Style.space(16)
            visible: availWidth >= Style.space(64)
            anchors.left: titleText.right
            anchors.leftMargin: Style.space(12)
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(desiredWidth, availWidth)
            height: Math.max(Style.space(22), Style.font.body + Style.space(8))
            radius: Style.cornerRadius
            color: root.stateKnown && String(root.engineState.status || "") === "active"
              ? Util.alpha(root.accent, 0.12)
              : Style.normalFillFor(root.foreground, root.accent)
            borderSpec: Border.controlSpec("normal", root.foreground, root.accent)

            Rectangle {
              id: statusDot
              anchors.left: parent.left
              anchors.leftMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              width: Style.space(6)
              height: Style.space(6)
              radius: width / 2
              color: root.stateKnown && String(root.engineState.status || "") !== "stopped"
                ? root.accent : Commons.Color.muted
            }

            Text {
              id: statusLabel
              anchors.left: statusDot.right
              anchors.leftMargin: Style.space(6)
              anchors.right: parent.right
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              textFormat: Text.PlainText
              text: root.engineStatusText
              color: root.foreground
              opacity: 0.85
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              elide: Text.ElideRight
            }
          }
        }

        TextField {
          id: searchInput
          anchors.right: guideBtn.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(220)
          foreground: root.foreground
          accent: root.accent
          font.family: root.fontFamily
          placeholderText: root.t("搜索功能或按键 · /")
          selectByMouse: true
          Keys.onEscapePressed: function(event) {
            if (searchInput.text !== "") searchInput.text = ""
            else root.focusContent()
            event.accepted = true
          }
          onTextChanged: {
            root.filterText = text
            root.applyFilter()
            body.contentY = 0
          }
        }

        Button {
          id: guideBtn
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          iconText: Icons.glyph.guide
          text: "G"
          bordered: true
          selected: root.guideShown
          foreground: root.foreground
          accent: root.accent
          fontFamily: root.fontFamily
          fontSize: Style.font.body
          tooltipText: root.t("上手指南")
          onClicked: root.guideShown = !root.guideShown
        }
      }

      // ----------------------------- category quick-filter & view toggle
      Item {
        id: filterBar
        visible: root.showFilterBar
        anchors.top: header.bottom
        anchors.topMargin: root.blockGap
        anchors.left: parent.left
        anchors.leftMargin: card.contentLeftInset
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        height: root.filterBarHeight

        Flickable {
          id: catFlick
          anchors.left: parent.left
          anchors.right: root.canFocusCurrentMode ? viewToggleRow.left : parent.right
          anchors.rightMargin: root.canFocusCurrentMode ? Style.space(10) : 0
          anchors.top: parent.top
          anchors.bottom: parent.bottom
          contentWidth: catRow.implicitWidth
          contentHeight: height
          flickableDirection: Flickable.HorizontalFlick
          boundsBehavior: Flickable.StopAtBounds
          clip: true
          interactive: contentWidth > width

          Row {
            id: catRow
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(6)

            Repeater {
              id: catRepeater
              model: root.categories

              delegate: BorderSurface {
                id: catPill
                required property var modelData
                readonly property string catId: String(catPill.modelData.id || "all")
                readonly property bool active: root.selectedCategory === catId

                width: catPillText.implicitWidth + Style.space(16)
                height: root.filterBarHeight
                radius: Style.cornerRadius
                color: catPill.active
                  ? Util.alpha(root.accent, 0.16)
                  : (catMouse.containsMouse ? Util.alpha(root.foreground, 0.06) : Style.normalFillFor(root.foreground, root.accent))
                borderSpec: catPill.active
                  ? Border.controlSpec("selected", root.foreground, root.accent)
                  : Border.controlSpec("normal", root.foreground, root.accent)

                Text {
                  id: catPillText
                  anchors.centerIn: parent
                  textFormat: Text.PlainText
                  text: String(catPill.modelData.label || "") + " " + String(catPill.modelData.count || 0)
                  color: catPill.active ? root.accent : root.foreground
                  opacity: catPill.active ? 1.0 : 0.78
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                  font.weight: catPill.active ? Font.Medium : Font.Normal
                }

                MouseArea {
                  id: catMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.selectCategory(catPill.catId)
                }
              }
            }
          }
        }

        Row {
          id: viewToggleRow
          visible: root.canFocusCurrentMode
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(4)

          BorderSurface {
            id: allModesPill
            readonly property bool active: !root.isSingleModeView
            width: allModesText.implicitWidth + Style.space(14)
            height: root.filterBarHeight
            radius: Style.cornerRadius
            color: allModesPill.active
              ? Util.alpha(root.accent, 0.16)
              : (allModesMouse.containsMouse ? Util.alpha(root.foreground, 0.06) : Style.normalFillFor(root.foreground, root.accent))
            borderSpec: allModesPill.active
              ? Border.controlSpec("selected", root.foreground, root.accent)
              : Border.controlSpec("normal", root.foreground, root.accent)

            Text {
              id: allModesText
              anchors.centerIn: parent
              textFormat: Text.PlainText
              text: root.t("全部模式")
              color: allModesPill.active ? root.accent : root.foreground
              opacity: allModesPill.active ? 1.0 : 0.72
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              font.weight: allModesPill.active ? Font.Medium : Font.Normal
            }

            MouseArea {
              id: allModesMouse
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: root.setViewMode("all")
            }
          }

          BorderSurface {
            id: curModePill
            readonly property bool active: root.isSingleModeView
            width: curModeText.implicitWidth + Style.space(14)
            height: root.filterBarHeight
            radius: Style.cornerRadius
            color: curModePill.active
              ? Util.alpha(root.accent, 0.16)
              : (curModeMouse.containsMouse ? Util.alpha(root.foreground, 0.06) : Style.normalFillFor(root.foreground, root.accent))
            borderSpec: curModePill.active
              ? Border.controlSpec("selected", root.foreground, root.accent)
              : Border.controlSpec("normal", root.foreground, root.accent)

            Text {
              id: curModeText
              anchors.centerIn: parent
              textFormat: Text.PlainText
              text: Icons.mode(root.activeMode) + " " + root.t("仅当前模式")
              color: curModePill.active ? root.accent : root.foreground
              opacity: curModePill.active ? 1.0 : 0.72
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              font.weight: curModePill.active ? Font.Medium : Font.Normal
            }

            MouseArea {
              id: curModeMouse
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: root.setViewMode("current")
            }
          }
        }
      }

      // -------------------------------------------- sticky column header
      Rectangle {
        id: tableHeader
        anchors.top: root.showFilterBar ? filterBar.bottom : header.bottom
        anchors.topMargin: root.blockGap
        anchors.left: parent.left
        anchors.leftMargin: card.contentLeftInset
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        height: root.tableHeaderHeight
        color: root.tableHeaderBg
        border.color: root.gridLine
        border.width: 1
        visible: root.groups.length > 0

        // 4-column header (All Modes) — inset by 1px horizontally to align pixel-for-pixel with body
        Row {
          visible: !root.isSingleModeView
          anchors.fill: parent
          anchors.leftMargin: 1
          anchors.rightMargin: 1

          // Col 1: 快捷键 / Shortcut
          Item {
            width: root.colActionWidth
            height: parent.height
            Text {
              anchors.left: parent.left
              anchors.leftMargin: Style.space(10)
              anchors.verticalCenter: parent.verticalCenter
              textFormat: Text.PlainText
              text: root.t("快捷键")
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              font.weight: Font.Medium
            }
            Rectangle {
              anchors.right: parent.right
              anchors.top: parent.top
              anchors.bottom: parent.bottom
              width: 1
              color: root.gridLine
            }
          }

          // Col 2: Windows 11
          Item {
            id: winHeaderCol
            width: root.colWinWidth
            height: parent.height
            readonly property bool isCur: root.activeMode === "windows"

            Rectangle {
              anchors.fill: parent
              color: winHeaderCol.isCur ? root.activeColTint : "transparent"
            }
            Row {
              anchors.left: parent.left
              anchors.leftMargin: Style.space(10)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(6)
              Text {
                textFormat: Text.PlainText
                text: Icons.mode("windows") + " " + SheetData.modeDisplayName("windows", root.currentLang)
                color: winHeaderCol.isCur ? root.accent : root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.weight: Font.Medium
              }
              Text {
                visible: winHeaderCol.isCur
                textFormat: Text.PlainText
                text: "(" + root.t("当前") + ")"
                color: root.accent
                opacity: 0.85
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }
            }
            Rectangle {
              anchors.right: parent.right
              anchors.top: parent.top
              anchors.bottom: parent.bottom
              width: 1
              color: root.gridLine
            }
          }

          // Col 3: macOS
          Item {
            id: macHeaderCol
            width: root.colMacWidth
            height: parent.height
            readonly property bool isCur: root.activeMode === "mac"

            Rectangle {
              anchors.fill: parent
              color: macHeaderCol.isCur ? root.activeColTint : "transparent"
            }
            Row {
              anchors.left: parent.left
              anchors.leftMargin: Style.space(10)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(6)
              Text {
                textFormat: Text.PlainText
                text: Icons.mode("mac") + " " + SheetData.modeDisplayName("mac", root.currentLang)
                color: macHeaderCol.isCur ? root.accent : root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.weight: Font.Medium
              }
              Text {
                visible: macHeaderCol.isCur
                textFormat: Text.PlainText
                text: "(" + root.t("当前") + ")"
                color: root.accent
                opacity: 0.85
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }
            }
            Rectangle {
              anchors.right: parent.right
              anchors.top: parent.top
              anchors.bottom: parent.bottom
              width: 1
              color: root.gridLine
            }
          }

          // Col 4: Omarchy
          Item {
            id: omaHeaderCol
            width: root.colOmaWidth
            height: parent.height
            readonly property bool isCur: root.activeMode === "omarchy"

            Rectangle {
              anchors.fill: parent
              color: omaHeaderCol.isCur ? root.activeColTint : "transparent"
            }
            Row {
              anchors.left: parent.left
              anchors.leftMargin: Style.space(10)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(6)
              Text {
                textFormat: Text.PlainText
                text: Icons.mode("omarchy") + " " + SheetData.modeDisplayName("omarchy", root.currentLang)
                color: omaHeaderCol.isCur ? root.accent : root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.weight: Font.Medium
              }
              Text {
                visible: omaHeaderCol.isCur
                textFormat: Text.PlainText
                text: "(" + root.t("当前") + ")"
                color: root.accent
                opacity: 0.85
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }
            }
          }
        }

        // 2-column header (Current Mode focused view)
        Row {
          visible: root.isSingleModeView
          anchors.fill: parent
          anchors.leftMargin: 1
          anchors.rightMargin: 1

          Item {
            width: root.colFocusActionWidth
            height: parent.height
            Text {
              anchors.left: parent.left
              anchors.leftMargin: Style.space(10)
              anchors.verticalCenter: parent.verticalCenter
              textFormat: Text.PlainText
              text: root.t("快捷键")
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              font.weight: Font.Medium
            }
            Rectangle {
              anchors.right: parent.right
              anchors.top: parent.top
              anchors.bottom: parent.bottom
              width: 1
              color: root.gridLine
            }
          }

          Item {
            width: root.colFocusKeyWidth
            height: parent.height
            Rectangle {
              anchors.fill: parent
              color: root.activeColTint
            }
            Row {
              anchors.left: parent.left
              anchors.leftMargin: Style.space(10)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(6)
              Text {
                textFormat: Text.PlainText
                text: Icons.mode(root.activeMode) + " " + root.activeModeDisplayName
                color: root.accent
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.weight: Font.Medium
              }
              Text {
                textFormat: Text.PlainText
                text: "(" + root.t("当前") + ")"
                color: root.accent
                opacity: 0.85
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }
            }
          }
        }
      }

      // ------------------------------------------------------------- body
      Rectangle {
        id: tableFrame
        anchors.top: tableHeader.bottom
        anchors.topMargin: -1
        anchors.left: parent.left
        anchors.leftMargin: card.contentLeftInset
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        height: root.bodyViewportHeight
        color: "transparent"
        border.color: root.gridLine
        border.width: 1
        visible: root.groups.length > 0

        Flickable {
          id: body
          anchors.fill: parent
          anchors.margins: 1
          contentWidth: width
          contentHeight: tableColumn.implicitHeight
          boundsBehavior: Flickable.StopAtBounds
          clip: true
          interactive: contentHeight > height

          Column {
            id: tableColumn
            width: body.width

            Repeater {
              model: root.groups

              delegate: Column {
                id: groupCol
                required property var modelData
                width: tableColumn.width

                // Lightweight group separator row
                Rectangle {
                  width: groupCol.width
                  height: root.groupHeaderHeight
                  color: root.groupRowBg

                  Text {
                    anchors.left: parent.left
                    anchors.leftMargin: Style.space(10)
                    anchors.verticalCenter: parent.verticalCenter
                    textFormat: Text.PlainText
                    text: groupCol.modelData.label + "  ·  " + groupCol.modelData.items.length
                    color: root.foreground
                    opacity: 0.65
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.body
                    font.weight: Font.Medium
                  }

                  Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: root.gridLine
                  }
                }

                // Data rows
                Repeater {
                  model: groupCol.modelData.items

                  delegate: Item {
                    id: rowItem
                    required property var modelData
                    required property int index
                    readonly property bool rowLive: root.modsActive
                      && SheetData.isMatrixRowModifierActive(rowItem.modelData, root.liveMods, root.activeMode)
                    readonly property bool showInlineDesc: root.isSingleModeView
                      && String(rowItem.modelData.description || "") !== ""
                      && String(rowItem.modelData.description || "") !== String(rowItem.modelData.name || "")

                    width: groupCol.width
                    height: Math.max(root.minRowHeight, Math.max(
                      root.isSingleModeView ? nameCol.implicitHeight : matrixNameText.implicitHeight,
                      root.isSingleModeView
                        ? focusCell.implicitHeight
                        : Math.max(winCell.implicitHeight, Math.max(macCell.implicitHeight, omaCell.implicitHeight))
                    ) + Style.space(12))
                    opacity: (root.modsActive && !rowItem.rowLive) ? 0.42 : 1.0

                    Rectangle {
                      anchors.fill: parent
                      color: rowItem.rowLive
                        ? Util.alpha(root.accent, 0.08)
                        : (rowMouse.containsMouse
                            ? Util.alpha(root.foreground, 0.06)
                            : (rowItem.index % 2 === 1 ? root.zebraRowBg : "transparent"))
                    }

                    // 4-column row (All Modes)
                    Row {
                      visible: !root.isSingleModeView
                      anchors.fill: parent

                      // Col 1: Action Name
                      Item {
                        width: root.colActionWidth
                        height: parent.height

                        Text {
                          id: matrixNameText
                          anchors.left: parent.left
                          anchors.right: parent.right
                          anchors.leftMargin: Style.space(10)
                          anchors.rightMargin: Style.space(10)
                          anchors.verticalCenter: parent.verticalCenter
                          wrapMode: Text.Wrap
                          textFormat: root.filterText.trim() !== "" ? Text.StyledText : Text.PlainText
                          text: root.filterText.trim() !== ""
                            ? SheetData.highlightMatches(rowItem.modelData.name, root.filterText, String(root.accent))
                            : rowItem.modelData.name
                          color: (rowMouse.containsMouse || rowItem.rowLive) ? root.accent : root.foreground
                          font.family: root.fontFamily
                          font.pixelSize: Style.font.body
                        }

                        Rectangle {
                          anchors.right: parent.right
                          anchors.top: parent.top
                          anchors.bottom: parent.bottom
                          width: 1
                          color: root.gridLineSoft
                        }
                      }

                      // Col 2: Windows
                      Item {
                        width: root.colWinWidth
                        height: parent.height
                        KeyCell {
                          id: winCell
                          anchors.fill: parent
                          comboText: rowItem.modelData.winKey
                          cellMode: "windows"
                          isActiveCol: root.activeMode === "windows"
                          rowHighlighted: rowMouse.containsMouse || rowItem.rowLive
                          modsActive: root.modsActive
                          liveMods: root.liveMods
                          accent: root.accent
                          foreground: root.foreground
                          activeColTint: root.activeColTint
                          fontFamily: root.fontFamily
                        }
                        Rectangle {
                          anchors.right: parent.right
                          anchors.top: parent.top
                          anchors.bottom: parent.bottom
                          width: 1
                          color: root.gridLineSoft
                        }
                      }

                      // Col 3: macOS
                      Item {
                        width: root.colMacWidth
                        height: parent.height
                        KeyCell {
                          id: macCell
                          anchors.fill: parent
                          comboText: rowItem.modelData.macKey
                          cellMode: "mac"
                          isActiveCol: root.activeMode === "mac"
                          rowHighlighted: rowMouse.containsMouse || rowItem.rowLive
                          modsActive: root.modsActive
                          liveMods: root.liveMods
                          accent: root.accent
                          foreground: root.foreground
                          activeColTint: root.activeColTint
                          fontFamily: root.fontFamily
                        }
                        Rectangle {
                          anchors.right: parent.right
                          anchors.top: parent.top
                          anchors.bottom: parent.bottom
                          width: 1
                          color: root.gridLineSoft
                        }
                      }

                      // Col 4: Omarchy
                      Item {
                        width: root.colOmaWidth
                        height: parent.height
                        KeyCell {
                          id: omaCell
                          anchors.fill: parent
                          comboText: rowItem.modelData.omaKey
                          cellMode: "omarchy"
                          isActiveCol: root.activeMode === "omarchy"
                          rowHighlighted: rowMouse.containsMouse || rowItem.rowLive
                          modsActive: root.modsActive
                          liveMods: root.liveMods
                          accent: root.accent
                          foreground: root.foreground
                          activeColTint: root.activeColTint
                          fontFamily: root.fontFamily
                        }
                      }
                    }

                    // 2-column row (Current Mode focused view with concise description)
                    Row {
                      visible: root.isSingleModeView
                      anchors.fill: parent

                      Item {
                        width: root.colFocusActionWidth
                        height: parent.height

                        Column {
                          id: nameCol
                          anchors.left: parent.left
                          anchors.right: parent.right
                          anchors.leftMargin: Style.space(10)
                          anchors.rightMargin: Style.space(10)
                          anchors.verticalCenter: parent.verticalCenter
                          spacing: Style.space(2)

                          Text {
                            width: parent.width
                            wrapMode: Text.Wrap
                            textFormat: root.filterText.trim() !== "" ? Text.StyledText : Text.PlainText
                            text: root.filterText.trim() !== ""
                              ? SheetData.highlightMatches(rowItem.modelData.name, root.filterText, String(root.accent))
                              : rowItem.modelData.name
                            color: (rowMouse.containsMouse || rowItem.rowLive) ? root.accent : root.foreground
                            font.family: root.fontFamily
                            font.pixelSize: Style.font.body
                          }

                          Text {
                            visible: rowItem.showInlineDesc
                            width: parent.width
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            text: String(rowItem.modelData.description || "")
                            color: root.foreground
                            opacity: 0.52
                            font.family: root.fontFamily
                            font.pixelSize: Style.font.body
                          }
                        }

                        Rectangle {
                          anchors.right: parent.right
                          anchors.top: parent.top
                          anchors.bottom: parent.bottom
                          width: 1
                          color: root.gridLineSoft
                        }
                      }

                      Item {
                        width: root.colFocusKeyWidth
                        height: parent.height
                        KeyCell {
                          id: focusCell
                          anchors.fill: parent
                          comboText: SheetData.modeKeyForRow(rowItem.modelData, root.activeMode)
                          cellMode: root.activeMode
                          isActiveCol: true
                          rowHighlighted: rowMouse.containsMouse || rowItem.rowLive
                          modsActive: root.modsActive
                          liveMods: root.liveMods
                          accent: root.accent
                          foreground: root.foreground
                          activeColTint: root.activeColTint
                          fontFamily: root.fontFamily
                        }
                      }
                    }

                    Rectangle {
                      anchors.left: parent.left
                      anchors.right: parent.right
                      anchors.bottom: parent.bottom
                      height: 1
                      color: root.gridLineSoft
                    }

                    MouseArea {
                      id: rowMouse
                      anchors.fill: parent
                      hoverEnabled: true
                      acceptedButtons: Qt.NoButton
                      onEntered: root.hoveredItem = rowItem.modelData
                      onExited: {
                        if (root.hoveredItem === rowItem.modelData) root.hoveredItem = null
                      }
                    }
                  }
                }
              }
            }

            // Collapsible Takeover summary at bottom of table
            Column {
              width: tableColumn.width
              visible: root.takeoverRows.length > 0

              Rectangle {
                width: parent.width
                height: root.groupHeaderHeight
                color: root.groupRowBg

                Text {
                  anchors.left: parent.left
                  anchors.leftMargin: Style.space(10)
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  text: (root.takeoverExpanded ? "▼ " : "▶ ")
                    + root.t("接管的 Omarchy 原生快捷键") + "  ·  " + root.takeoverRows.length
                  color: root.accent
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                  font.weight: Font.Medium
                }

                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.takeoverExpanded = !root.takeoverExpanded
                }

                Rectangle {
                  anchors.left: parent.left
                  anchors.right: parent.right
                  anchors.bottom: parent.bottom
                  height: 1
                  color: root.gridLine
                }
              }

              Repeater {
                model: root.takeoverExpanded ? root.takeoverRows : []

                delegate: Item {
                  id: takeoverItem
                  required property var modelData
                  width: tableColumn.width
                  height: root.minRowHeight

                  Row {
                    anchors.fill: parent
                    Item {
                      width: root.isSingleModeView ? root.colFocusActionWidth : root.colActionWidth
                      height: parent.height
                      Text {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.leftMargin: Style.space(10)
                        anchors.rightMargin: Style.space(10)
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        text: root.isSingleModeView
                          ? (takeoverItem.modelData.name + "  ·  " + takeoverItem.modelData.was)
                          : takeoverItem.modelData.name
                        color: root.foreground
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.body
                      }
                      Rectangle {
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        width: 1
                        color: root.gridLineSoft
                      }
                    }
                    Item {
                      width: root.isSingleModeView ? root.colFocusKeyWidth : root.colWinWidth
                      height: parent.height
                      KeyCell {
                        anchors.fill: parent
                        comboText: takeoverItem.modelData.key
                        cellMode: root.activeMode
                        isActiveCol: true
                        modsActive: root.modsActive
                        liveMods: root.liveMods
                        accent: root.accent
                        foreground: root.foreground
                        activeColTint: root.activeColTint
                        fontFamily: root.fontFamily
                      }
                      Rectangle {
                        visible: !root.isSingleModeView
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        width: 1
                        color: root.gridLineSoft
                      }
                    }
                    Item {
                      visible: !root.isSingleModeView
                      width: root.colMacWidth + root.colOmaWidth
                      height: parent.height
                      Text {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.leftMargin: Style.space(10)
                        anchors.rightMargin: Style.space(10)
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        text: takeoverItem.modelData.was
                        color: root.foreground
                        opacity: 0.6
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.body
                      }
                    }
                  }

                  Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: root.gridLineSoft
                  }
                }
              }
            }
          }
        }

        // Lightweight native scrollbar indicator
        Item {
          id: scrollTrack
          visible: body.contentHeight > body.height
          anchors.right: parent.right
          anchors.rightMargin: 2
          anchors.top: parent.top
          anchors.topMargin: 3
          anchors.bottom: parent.bottom
          anchors.bottomMargin: 3
          width: Style.space(4)

          readonly property real maxScroll: Math.max(1, body.contentHeight - body.height)
          readonly property real thumbH: Math.max(Style.space(24), Math.round(height * (body.height / Math.max(1, body.contentHeight))))
          readonly property real thumbY: Math.round((height - thumbH) * Math.min(1, Math.max(0, body.contentY / maxScroll)))

          Rectangle {
            id: scrollThumb
            x: 0
            y: scrollTrack.thumbY
            width: parent.width
            height: scrollTrack.thumbH
            radius: width / 2
            color: (scrollMouse.containsMouse || scrollMouse.pressed || body.moving) ? root.accent : root.foreground
            opacity: (scrollMouse.containsMouse || scrollMouse.pressed || body.moving) ? 0.65 : 0.24
          }

          MouseArea {
            id: scrollMouse
            anchors.fill: parent
            anchors.leftMargin: -Style.space(4)
            anchors.rightMargin: -Style.space(2)
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            function jumpTo(mouseY) {
              const span = Math.max(1, scrollTrack.height - scrollTrack.thumbH)
              const ratio = Math.min(1, Math.max(0, (mouseY - scrollTrack.thumbH / 2) / span))
              body.contentY = Math.round(ratio * scrollTrack.maxScroll)
            }
            onPressed: function(mouse) { jumpTo(mouse.y) }
            onPositionChanged: function(mouse) { if (pressed) jumpTo(mouse.y) }
          }
        }
      }

      // -------------------------------------------------- degraded states
      Item {
        id: placeholder
        anchors.top: root.showFilterBar ? filterBar.bottom : header.bottom
        anchors.topMargin: root.blockGap
        anchors.left: parent.left
        anchors.leftMargin: card.contentLeftInset
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        height: root.placeholderHeight
        visible: root.groups.length === 0

        Column {
          anchors.centerIn: parent
          spacing: Style.space(8)

          Text {
            anchors.horizontalCenter: parent.horizontalCenter
            textFormat: Text.PlainText
            text: root.placeholderTitle
            color: root.foreground
            opacity: 0.9
            font.family: root.fontFamily
            font.pixelSize: Style.font.subtitle
          }

          Text {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(Style.space(460), placeholder.width)
            textFormat: Text.PlainText
            text: root.placeholderBody
            color: root.foreground
            opacity: 0.5
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
          }

          BorderSurface {
            visible: root.placeholderCommand !== ""
            anchors.horizontalCenter: parent.horizontalCenter
            width: commandLabel.implicitWidth + Style.spacing.controlPaddingX * 2
            height: Math.max(Style.space(22), Style.font.body + Style.spacing.controlPaddingY * 2)
            radius: Style.cornerRadius
            color: Style.normalFillFor(root.foreground, root.accent)
            borderSpec: Border.controlSpec("normal", root.foreground, root.accent)

            Text {
              id: commandLabel
              textFormat: Text.PlainText
              anchors.centerIn: parent
              text: root.placeholderCommand
              color: root.accent
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
            }
          }
        }
      }

      // ------------------------------------------------------------ footer
      Item {
        id: footer
        anchors.bottom: parent.bottom
        anchors.bottomMargin: card.contentBottomInset
        anchors.left: parent.left
        anchors.leftMargin: card.contentLeftInset
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        height: root.footerHeight

        readonly property bool showingHoverDetail: root.hoveredItem !== null
          && String(root.hoveredItem.description || "") !== ""

        Text {
          textFormat: Text.PlainText
          anchors.left: parent.left
          anchors.right: footerRight.left
          anchors.rightMargin: Style.space(12)
          anchors.verticalCenter: parent.verticalCenter
          elide: Text.ElideRight
          text: footer.showingHoverDetail
            ? (String(root.hoveredItem.name || "") + " — " + String(root.hoveredItem.description || ""))
            : root.t("Esc 关闭 · / 搜索 · Tab 分类 · V 视图 · T 接管 · R 刷新 · G 指南 · 按住修饰键高亮")
          color: footer.showingHoverDetail ? root.accent : root.foreground
          opacity: footer.showingHoverDetail ? 0.9 : 0.48
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
        }

        Text {
          id: footerRight
          textFormat: Text.PlainText
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          text: root.currentLang === "en"
            ? ("OmniPal · " + root.bindingCount + " items")
            : ("OmniPal · 共 " + root.bindingCount + " 项")
          color: root.foreground
          opacity: 0.45
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
        }
      }

      // ------------------------------------------------------- 上手指南
      OnboardingDialog {
        id: guideCard
        visible: root.guideShown
        z: 10
        anchors.centerIn: parent
        currentLang: root.currentLang
        guideSteps: root.guideSteps
        fixedRows: root.fixedRows
        recommendedMode: root.recommendedMode
        platformPref: root.platformPref
        stateKnown: root.stateKnown
        activeMode: root.activeMode
        switchingMode: root.switchingMode
        switchError: root.guideError
        cornerRadius: root.cornerRadius
        fontFamily: root.fontFamily
        onModeSelected: function(modeId) { root.selectGuideMode(modeId) }
        onOpenSettingsRequested: root.openSettings()
        onDismissed: root.guideShown = false
      }
    }
  }

  // 降级状态文案
  readonly property bool filterNoMatches: !root.loading && root.errorKind === ""
    && root.groups.length === 0 && root.hasAnyRows

  readonly property string placeholderTitle: root.loading ? root.t("正在读取…")
    : root.errorKind === "no-cli" ? root.t("未找到 OmniPal 命令行工具")
    : root.errorKind === "cli-failed" ? root.t("读取快捷键失败")
    : root.errorKind === "bad-json" ? root.t("解析 Engine 输出失败")
    : root.groups.length > 0 ? ""
    : root.filterNoMatches ? root.t("没有匹配的条目")
    : root.t("当前没有生效的快捷键覆盖")

  readonly property string placeholderBody: root.loading ? root.t("正在向 Engine 读取快捷键对照表。")
    : root.errorMessage !== "" ? root.errorMessage
    : root.groups.length > 0 ? ""
    : root.filterNoMatches ? root.t("换一个搜索词，或点击「全部」分类 / 切换全部模式重试。")
    : root.t("原生模式沿用 Omarchy 默认键位，没有任何覆盖。切换习惯模式后这里会自动列出对应快捷键。")

  readonly property string placeholderCommand: root.loading ? ""
    : root.errorCommand !== "" ? root.errorCommand : ""
}
