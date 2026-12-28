pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Icons.js" as Icons
import "Model.js" as Model
import "Safety.js" as Safety
import "I18n.js" as I18n

// OmniPal 托盘模式指示器与右键快捷控制面板（omni.mode-indicator）
//
// 遵循 Omarchy Quickshell 规范：
// 1. 与 Omarchy 第一方 bar-widget 同构：根为 qs.Ui Panel，按钮为 BarIconButton，面板为 KeyboardPanel + PanelKeyCatcher
// 2. 通过 FileView 监听 $XDG_RUNTIME_DIR/omnipal/state.json，失败时按指数退避自愈重连
// 3. 左键：轮转模式 | 右键：快捷控制面板 | 中键：设置面板
// 4. 模式与策略数据 100% 来源单一事实源 (omni-profile / state.json)
Panel {
  id: root

  moduleName: "omni.mode-indicator"
  ipcTarget: "omni.mode-indicator"
  manageIpc: false

  readonly property string cliPathEnv: (Quickshell.env("HOME") || "/root") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin")
  readonly property string configDirPath: (Quickshell.env("XDG_CONFIG_HOME") || (Quickshell.env("HOME") + "/.config")) + "/omnipal"
  property string statePath: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/omnipal/state.json"
  property string langPath: root.configDirPath + "/language"
  property string langOverride: ""
  property string pendingLangWrite: ""
  readonly property string currentLang: (root.langOverride === "en" || root.langOverride === "zh")
    ? root.langOverride
    : (String(Commons.I18n.language || "").trim().toLowerCase().slice(0, 2) === "zh" ? "zh" : "en")

  property string currentMode: "omarchy"
  property string currentName: "原生"
  readonly property string currentIcon: Icons.mode(root.currentMode)
  property string currentBrief: "OMA"
  property int activeBindingsCount: 0
  property bool engineRunning: false
  property string engineStatus: "native"
  property int retryDelayMs: 2000
  property string lastHintsMode: ""

  readonly property bool panelOpen: root.opened
  property bool cursorActive: false
  property int cursorIndex: 0
  property bool cursorFromKeyboard: false
  property string windowPolicy: "follow-profile"
  property string floatingSize: "native"
  property string effectiveWindowMode: "tiled"
  property bool compositorConnected: false
  property var actionHints: ({})
  property var autoInfo: null
  readonly property bool autoActive: root.autoInfo !== null
  readonly property bool policyOverridden: Model.normalizePolicy(root.windowPolicy) !== "follow-profile"
  readonly property string autoText: root.autoActive
    ? (root.currentLang === "en"
       ? ("Auto · focused " + (root.autoInfo.app || "") + " · returns to " + Model.resolveName({ id: root.autoInfo.return_to || "omarchy" }, "en"))
       : ("自动 · 因为聚焦了 " + (root.autoInfo.app || "") + " · 离开后回到 " + Model.resolveName({ id: root.autoInfo.return_to || "omarchy" }, "zh")))
    : ""

  function t(text) { return I18n.t(text, root.currentLang) }

  property var profiles: Model.fallbackProfiles()
  function effWindowModeLabel(mode) {
    return Model.effWindowModeLabel(mode, root.currentLang)
  }
  // 菜单顺序与术语表一致：跟随模式（默认）/ 平铺 / 滚动 / 浮动
  readonly property var policyOptions: ["follow-profile", "tiled", "scrolling", "floating"].map(function(id) {
    const all = Model.windowPolicies()
    let icon = ""
    for (let i = 0; i < all.length; i++) if (all[i].id === id) icon = all[i].icon || ""
    const name = id === "follow-profile" ? "跟随模式" : (id === "tiled" ? "平铺" : (id === "scrolling" ? "滚动" : "浮动"))
    return { id: id, name: name, icon: icon }
  })
  readonly property var floatingSizeOptions: Model.floatingSizePresets()

  function loadActionHints(rawText) {
    try {
      const rows = JSON.parse(rawText)
      const hints = {}
      if (Array.isArray(rows)) {
        for (let i = 0; i < rows.length; i++) {
          if (rows[i] && rows[i].action) hints[rows[i].action] = rows[i].key || ""
        }
      }
      root.actionHints = hints
      root.lastHintsMode = root.currentMode
    } catch (e) {
      root.actionHints = ({})
    }
  }

  function loadState(rawText) {
    if (!rawText || rawText.trim() === "") {
      root.engineRunning = false
      return
    }
    try {
      const data = JSON.parse(rawText)
      const prevMode = root.currentMode
      root.currentMode = data.mode || "omarchy"
      root.autoInfo = (data.auto && typeof data.auto === "object") ? data.auto : null
      root.currentName = data.name || Model.resolveName(data)
      root.activeBindingsCount = data.active_bindings_count || 0
      root.engineStatus = data.status || (root.currentMode !== "omarchy" ? "active" : "native")
      root.currentBrief = (data.display && data.display.brief) || Model.defaultBrief(root.currentMode)
      root.windowPolicy = Model.normalizePolicy(data.window_policy)
      root.floatingSize = Model.normalizeFloatingSize(data.floating_size)
      root.effectiveWindowMode = data.effective_window_mode || Model.computeEffectiveMode(root.windowPolicy, root.currentMode, root.profiles)
      root.compositorConnected = (data.compositor_connected !== undefined)
        ? Boolean(data.compositor_connected)
        : (Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE") !== "" && Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE") !== undefined)
      root.engineRunning = true
      root.retryDelayMs = 2000
      stateRetryTimer.stop()
      if ((root.currentMode !== prevMode || root.currentMode !== root.lastHintsMode) && !hintsProcess.running) {
        hintsProcess.running = true
      }
    } catch (e) {
      root.engineRunning = false
    }
  }

  // 合并离线重试定时器，按指数退避（2s -> 4s -> 8s -> 16s -> 30s），连上后停止。
  Timer {
    id: stateRetryTimer
    interval: root.retryDelayMs
    repeat: false
    onTriggered: {
      if (!root.engineRunning) {
        root.retryDelayMs = Math.min(30000, root.retryDelayMs * 2)
        stateFile.reload()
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
      if (!stateRetryTimer.running) stateRetryTimer.start()
    }
    onFileChanged: reload()
  }

  OmniCli {
    id: listProcess
    cliArgs: ["list", "--json"]
    onFinished: function(exitCode, stdoutText) {
      if (!stdoutText || stdoutText.trim() === "") return
      try {
        const parsed = JSON.parse(stdoutText)
        if (Array.isArray(parsed) && parsed.length > 0) {
          root.profiles = parsed
        }
      } catch (e) {}
    }
  }

  OmniCli {
    id: hintsProcess
    cliArgs: ["cheatsheet", "--json"]
    onFinished: function(exitCode, stdoutText) {
      if (stdoutText && stdoutText.trim() !== "") root.loadActionHints(stdoutText)
    }
  }

  property string dockVisibility: ""
  readonly property string dockVisibilityLabel: {
    switch (dockVisibility) {
    case "always": return root.t("常驻")
    case "first-app": return root.t("仅空工作区")
    case "hidden": return root.t("自动隐藏")
    case "off": return root.t("关闭")
    default: return ""
    }
  }
  property bool titlebarEnabled: false

  OmniCli {
    id: dockProbe
    cliArgs: ["dock", "status"]
    onFinished: function(exitCode, stdoutText) {
      root.dockVisibility = String(stdoutText || "").trim()
    }
  }

  OmniCli {
    id: dockToggleProc
    cliArgs: ["dock", "toggle"]
    onFinished: {
      if (!dockProbe.running) dockProbe.running = true
    }
  }

  OmniCli {
    id: titlebarProbe
    cliArgs: ["titlebars", "status", "--json"]
    onFinished: function(exitCode, stdoutText) {
      const raw = String(stdoutText || "").trim()
      try {
        const obj = JSON.parse(raw)
        if (obj && typeof obj.enabled === "boolean") {
          root.titlebarEnabled = obj.enabled
          return
        }
      } catch (e) {}
      root.titlebarEnabled = (raw === "开启" || raw === "true")
    }
  }

  OmniCli {
    id: titlebarToggleProc
    cliArgs: ["titlebars", "toggle"]
    onFinished: {
      if (!titlebarProbe.running) titlebarProbe.running = true
    }
  }

  FileView {
    id: langFile
    path: root.langPath
    watchChanges: true
    atomicWrites: true
    printErrors: false
    onLoaded: {
      const raw = String(text() || "").trim().toLowerCase()
      if (raw === "en" || raw === "zh") root.langOverride = raw
      else root.langOverride = ""
    }
    onLoadFailed: root.langOverride = ""
    onFileChanged: reload()
  }

  Process {
    id: langDirProc
    command: ["mkdir", "-p", root.configDirPath]
    onExited: function(exitCode) {
      if (root.pendingLangWrite !== "") {
        const content = root.pendingLangWrite
        root.pendingLangWrite = ""
        if (exitCode === 0) langFile.setText(content)
      }
    }
  }

  function toggleLanguage() {
    const next = (root.currentLang === "zh" ? "en" : "zh")
    root.langOverride = next
    root.pendingLangWrite = next + "\n"
    if (!langDirProc.running) {
      langDirProc.command = ["mkdir", "-p", root.configDirPath]
      langDirProc.running = true
    }
  }

  Component.onCompleted: {
    listProcess.running = true
    hintsProcess.running = true
    dockProbe.running = true
    titlebarProbe.running = true
  }

  function openPanel() { root.open() }
  function closePanel() { root.close() }
  function togglePanel() { root.toggle() }

  onOpenedChanged: {
    if (opened) {
      if (!listProcess.running) listProcess.running = true
      if (!hintsProcess.running) hintsProcess.running = true
      if (!dockProbe.running) dockProbe.running = true
      if (!titlebarProbe.running) titlebarProbe.running = true
      root.cursorActive = false
      root.cursorIndex = 0
    }
  }

  // ---- keyboard cursor (PanelKeyCatcher) ------------------------------------
  readonly property var actionRows: [
    { icon: Icons.glyph.cheat, label: "速查表", hintKey: "cheat_sheet", run: "cheat", closes: true },
    { icon: Icons.glyph.guide, label: "首次使用引导", hintKey: "", run: "guide", closes: true },
    { icon: Icons.glyph.snap, label: "贴靠布局", hintKey: "snap_layouts", run: "snap", closes: true },
    { icon: Icons.glyph.overview, label: "概览", hintKey: "task_view", run: "overview", closes: true },
    { icon: Icons.glyph.window, label: "窗口标题栏", hintKey: "", run: "titlebar", closes: false },
    { icon: Icons.glyph.dock, label: "Dock 栏 (底栏)", hintKey: "", run: "dock", closes: false }
  ]
  readonly property var systemRows: [
    { icon: Icons.glyph.restore, label: "还原 Omarchy 原生模式", hintKey: "", run: "restore", closes: false },
    { icon: Icons.glyph.doctor, label: "健康诊断", hintKey: "", run: "doctor", closes: true }
  ]
  readonly property var settingsRow: ({ icon: Icons.glyph.settings, label: "打开设置", hintKey: "omni_settings", run: "settings", closes: true })
  readonly property int policyBase: root.profiles.length
  readonly property int floatSizeBase: root.policyBase + root.policyOptions.length
  readonly property int actionBase: root.floatSizeBase + root.floatingSizeOptions.length
  readonly property int systemBase: root.actionBase + root.actionRows.length
  readonly property int settingsRowIndex: root.systemBase + root.systemRows.length
  readonly property int cursorCount: root.settingsRowIndex + 1

  function runAction(row) {
    if (!row) return
    if (row.run === "cheat") root.openCheatSheet()
    else if (row.run === "guide") root.openGuide()
    else if (row.run === "snap") root.triggerSnap()
    else if (row.run === "overview") root.openOverview()
    else if (row.run === "titlebar") root.toggleTitlebars()
    else if (row.run === "dock") root.toggleDock()
    else if (row.run === "restore") root.requestRestore()
    else if (row.run === "doctor") root.runDoctor()
    else if (row.run === "settings") root.openSettings()
    if (row.closes) root.closePanel()
  }

  function moveCursor(dx, dy) {
    if (!root.cursorActive) { root.cursorActive = true; root.cursorFromKeyboard = true; return }
    const groups = [
      { start: 0, count: root.policyBase, cols: 1 },
      { start: root.policyBase, count: root.floatSizeBase - root.policyBase, cols: Math.max(1, root.floatSizeBase - root.policyBase) },
      { start: root.floatSizeBase, count: root.actionBase - root.floatSizeBase, cols: Math.max(1, root.actionBase - root.floatSizeBase) },
      { start: root.actionBase, count: root.systemBase - root.actionBase, cols: 1 },
      { start: root.systemBase, count: root.settingsRowIndex - root.systemBase, cols: Math.max(1, root.settingsRowIndex - root.systemBase) },
      { start: root.settingsRowIndex, count: 1, cols: 1 }
    ]
    let gIdx = groups.length - 1
    for (let g = 0; g < groups.length; g++) {
      if (root.cursorIndex >= groups[g].start && root.cursorIndex < groups[g].start + groups[g].count) {
        gIdx = g
        break
      }
    }
    const grp = groups[gIdx]
    const local = root.cursorIndex - grp.start
    if (dx !== 0) {
      root.cursorIndex = grp.start + Math.max(0, Math.min(grp.count - 1, local + dx))
    } else if (dy !== 0) {
      const target = local + dy * grp.cols
      if (target >= 0 && target < grp.count) {
        root.cursorIndex = grp.start + target
      } else if (dy > 0 && gIdx + 1 < groups.length) {
        root.cursorIndex = groups[gIdx + 1].start
      } else if (dy < 0 && gIdx - 1 >= 0) {
        const prev = groups[gIdx - 1]
        root.cursorIndex = prev.start + (prev.cols === 2 ? Math.max(0, prev.count - 2 + (local % 2)) : 0)
      }
    }
    root.cursorFromKeyboard = true
  }

  function activateCursor() {
    if (!root.cursorActive) return
    const i = root.cursorIndex
    if (i < root.policyBase) root.switchModeWithUndo(root.profiles[i].id)
    else if (i < root.floatSizeBase) {
      // A policy row only applies on Enter when the keyboard put the cursor there.
      if (root.cursorFromKeyboard) root.setPolicy(root.policyOptions[i - root.policyBase].id, "bar-menu-keyboard")
    }
    else if (i < root.actionBase) {
      if (root.cursorFromKeyboard) root.setFloatingSize(root.floatingSizeOptions[i - root.floatSizeBase].id, "bar-menu-keyboard")
    }
    else if (i < root.systemBase) root.runAction(root.actionRows[i - root.actionBase])
    else if (i < root.settingsRowIndex) root.runAction(root.systemRows[i - root.systemBase])
    else root.runAction(root.settingsRow)
  }

  function hoverRow(i, on) {
    if (!on) return
    root.cursorActive = true
    root.cursorIndex = i
    root.cursorFromKeyboard = false
  }

  function cycleMode(reverse) {
    const args = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "cycle"]
    if (reverse) args.push("--reverse")
    Quickshell.execDetached(args)
  }

  // ---- undoable mode switch (same behaviour/texts as SettingsPanel via Safety.js)
  property string undoMode: ""
  property string toastText: ""
  property string pendingSwitchMode: ""
  property string pendingSwitchPrev: ""
  property bool pendingSwitchIsUndo: false
  property bool pendingSwitchIsRestore: false

  function modeNameOf(id) {
    for (let i = 0; i < root.profiles.length; i++)
      if (root.profiles[i].id === id) return Model.resolveName(root.profiles[i], root.currentLang)
    return id
  }

  function applyLocalModeState(modeId) {
    if (modeId === "omarchy") {
      root.currentMode = "omarchy"
      root.currentName = root.currentLang === "en" ? "Native" : "原生"
      root.currentBrief = "OMA"
      root.activeBindingsCount = 0
      root.effectiveWindowMode = Model.computeEffectiveMode(root.windowPolicy, "omarchy", root.profiles)
      return
    }
    root.currentMode = modeId
    root.effectiveWindowMode = Model.computeEffectiveMode(root.windowPolicy, modeId, root.profiles)
    for (let i = 0; i < root.profiles.length; i++) {
      if (root.profiles[i].id === modeId) {
        const p = root.profiles[i]
        root.currentName = Model.resolveName(p, root.currentLang)
        root.currentBrief = Model.resolveBrief(p)
        root.activeBindingsCount = p.bindings_count || 0
        break
      }
    }
  }

  Process {
    id: switchProcess
    running: false
    onExited: function(exitCode) {
      const target = root.pendingSwitchMode
      const prev = root.pendingSwitchPrev
      const wasUndo = root.pendingSwitchIsUndo
      const wasRestore = root.pendingSwitchIsRestore
      root.pendingSwitchMode = ""
      root.pendingSwitchPrev = ""
      root.pendingSwitchIsUndo = false
      root.pendingSwitchIsRestore = false

      if (exitCode === 0 && target !== "") {
        root.applyLocalModeState(target)
        if (wasUndo) {
          root.undoMode = ""
          root.toastText = Safety.undoneText(root.modeNameOf(target), root.currentLang)
        } else {
          root.undoMode = prev
          const displayName = wasRestore
            ? (root.currentLang === "en" ? "Native" : "原生")
            : root.modeNameOf(target)
          root.toastText = Safety.switchedText(displayName, root.currentLang)
        }
        toastTimer.restart()
        stateFile.reload()
      } else {
        root.undoMode = ""
        root.toastText = root.currentLang === "en"
          ? ("Switch failed (exit " + exitCode + "), please retry")
          : ("切换失败（退出码 " + exitCode + "），请重试")
        toastTimer.restart()
      }
    }
  }

  function switchModeWithUndo(modeId) {
    if (!modeId || modeId === root.currentMode || switchProcess.running) return
    const safePattern = /^[a-zA-Z0-9_.][a-zA-Z0-9_.-]*$/
    const cleanMode = String(modeId).trim()
    if (!safePattern.test(cleanMode)) return
    root.pendingSwitchMode = cleanMode
    root.pendingSwitchPrev = root.currentMode
    root.pendingSwitchIsUndo = false
    root.pendingSwitchIsRestore = false
    root.undoMode = ""
    root.toastText = root.currentLang === "en"
      ? ("Switching to " + root.modeNameOf(cleanMode) + "…")
      : ("正在切换到 " + root.modeNameOf(cleanMode) + "…")
    toastTimer.stop()
    switchProcess.command = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "switch", cleanMode]
    switchProcess.running = true
  }

  function undoSwitch() {
    if (!root.undoMode || switchProcess.running) return
    const m = root.undoMode
    const safePattern = /^[a-zA-Z0-9_.][a-zA-Z0-9_.-]*$/
    const cleanMode = String(m).trim()
    if (!safePattern.test(cleanMode)) return
    root.undoMode = ""
    root.pendingSwitchMode = cleanMode
    root.pendingSwitchPrev = ""
    root.pendingSwitchIsUndo = true
    root.pendingSwitchIsRestore = false
    root.toastText = root.currentLang === "en"
      ? ("Reverting to " + root.modeNameOf(cleanMode) + "…")
      : ("正在撤回至 " + root.modeNameOf(cleanMode) + "…")
    toastTimer.stop()
    switchProcess.command = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "switch", cleanMode]
    switchProcess.running = true
  }

  // 还原 Omarchy 原生模式：第一次点击先确认，执行后 ~5s 可按 U 撤销
  property bool restoreArmed: false
  Timer {
    id: restoreArmTimer
    interval: Safety.CONFIRM_MS
    onTriggered: root.restoreArmed = false
  }

  function requestRestore() {
    if (root.currentMode === "omarchy") return
    if (!root.restoreArmed) {
      root.restoreArmed = true
      restoreArmTimer.restart()
      return
    }
    root.restoreArmed = false
    restoreArmTimer.stop()
    root.restoreBaseline()
  }

  function restoreBaseline() {
    if (switchProcess.running) return
    root.pendingSwitchMode = "omarchy"
    root.pendingSwitchPrev = root.currentMode
    root.pendingSwitchIsUndo = false
    root.pendingSwitchIsRestore = true
    root.undoMode = ""
    root.toastText = root.currentLang === "en" ? "Restoring Native…" : "正在还原原生模式…"
    toastTimer.stop()
    switchProcess.command = ["env", "PATH=" + root.cliPathEnv, "omni-profile", "restore"]
    switchProcess.running = true
  }

  Timer {
    id: toastTimer
    interval: Safety.UNDO_MS
    onTriggered: { root.undoMode = ""; root.toastText = "" }
  }

  function switchMode(modeId) {
    root.switchModeWithUndo(modeId)
  }

  function setPolicy(policyId, source) {
    if (!policyId) return
    const norm = Model.normalizePolicy(policyId)
    const rawSrc = String(source || "bar-menu").trim()
    const cleanSrc = /^[a-zA-Z0-9_.-]+$/.test(rawSrc) ? rawSrc : "bar-menu"
    root.windowPolicy = norm
    root.effectiveWindowMode = Model.computeEffectiveMode(norm, root.currentMode, root.profiles)
    Quickshell.execDetached(["env", "PATH=" + root.cliPathEnv, "OMNIPAL_SOURCE=" + cleanSrc, "omni-profile", "window-policy", "set", norm])
  }

  function setFloatingSize(presetId, source) {
    if (!presetId) return
    const norm = Model.normalizeFloatingSize(presetId)
    const rawSrc = String(source || "bar-menu").trim()
    const cleanSrc = /^[a-zA-Z0-9_.-]+$/.test(rawSrc) ? rawSrc : "bar-menu"
    root.floatingSize = norm
    Quickshell.execDetached(["env", "PATH=" + root.cliPathEnv, "OMNIPAL_SOURCE=" + cleanSrc, "omni-profile", "floating-size", "set", norm])
  }

  function openSettings() {
    Quickshell.execDetached(["omarchy-shell", "shell", "toggle", "omni.settings"])
  }

  function openCheatSheet() {
    Quickshell.execDetached(["omarchy-shell", "shell", "toggle", "omni.cheat-sheet"])
  }

  function openGuide() {
    Quickshell.execDetached(["omarchy-shell", "shell", "summon", "omni.cheat-sheet", '{"guide":true}'])
  }

  function triggerSnap() {
    Quickshell.execDetached(["env", "PATH=" + root.cliPathEnv, "omni-profile", "snap", "layouts"])
  }

  function openOverview() {
    Quickshell.execDetached(["omarchy-shell", "shell", "toggle", "omni.overview"])
  }

  function runDoctor() {
    Quickshell.execDetached([
      "env", "PATH=" + root.cliPathEnv,
      "sh", "-c",
      "if command -v omarchy-launch-floating-terminal-with-presentation >/dev/null 2>&1; then omarchy-launch-floating-terminal-with-presentation 'omni-profile doctor'; elif command -v xdg-terminal-exec >/dev/null 2>&1; then xdg-terminal-exec -e omni-profile doctor; else omni-profile doctor; fi"
    ])
  }

  function toggleTitlebars() {
    root.titlebarEnabled = !root.titlebarEnabled
    if (!titlebarToggleProc.running) titlebarToggleProc.running = true
  }

  function toggleDock() {
    if (!dockToggleProc.running) dockToggleProc.running = true
  }

  IpcHandler {
    target: "omni.mode-indicator"
    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.toggle() }
    function cycle(): void { root.cycleMode(false) }
    function cycleReverse(): void { root.cycleMode(true) }
    function refresh(): void {
      stateFile.reload()
      if (!listProcess.running) listProcess.running = true
      if (!hintsProcess.running) hintsProcess.running = true
    }
    function openPanel(): void { root.openPanel() }
    function closePanel(): void { root.closePanel() }
    function togglePanel(): void { root.togglePanel() }
    function getMode(): string { return root.currentMode }
    function switchMode(mode: string): void { root.switchMode(mode) }
    function getWindowPolicy(): string { return root.windowPolicy }
    function getEffectiveWindowMode(): string { return root.effectiveWindowMode }
    function setWindowPolicy(policy: string): void { root.setPolicy(policy, "ipc") }
    function getFloatingSize(): string { return root.floatingSize }
    function setFloatingSize(preset: string): void { root.setFloatingSize(preset, "ipc") }
    function toggleLanguage(): void { root.toggleLanguage() }
    function getLanguage(): string { return root.currentLang }
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.engineRunning ? root.currentIcon : Icons.glyph.pause
    active: root.engineRunning && root.autoActive
    activeColor: Commons.Color.accent
    tooltipText: root.engineRunning
      ? ("OmniPal: " + Model.resolveName({ id: root.currentMode, name: root.currentName }, root.currentLang) + (root.autoActive ? "\n" + root.autoText : "")
         + "\n" + (root.currentLang === "en" ? "Active bindings: " : "生效快捷键: ") + root.activeBindingsCount
         + "\n" + (root.currentLang === "en" ? "Window policy: " : "窗口策略: ") + Model.resolvePolicyName(root.windowPolicy, root.currentLang) + (root.policyOverridden ? (" (" + root.t("已覆盖") + ")") : "")
         + " · " + (root.currentLang === "en" ? "Effective: " : "生效: ") + Model.effWindowModeLabel(root.effectiveWindowMode, root.currentLang)
         + "\n" + (root.currentLang === "en" ? "Left: Cycle mode | Right: Quick menu | Middle: Settings" : "左键: 轮转模式 | 右键: 快捷控制面板 | 中键: 设置"))
      : (root.currentLang === "en" ? "OmniPal Engine stopped\nLeft: Start/switch | Right: Quick menu" : "OmniPal Engine 未运行\n左键: 启动/切换 | 右键: 快捷控制面板")

    onPressed: function(b) {
      if (b === Qt.RightButton) {
        root.togglePanel()
      } else if (b === Qt.MiddleButton) {
        root.openSettings()
      } else {
        root.cycleMode(false)
      }
    }
  }

  // 快捷控制面板 — native KeyboardPanel
  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(348))
    contentHeight: panel.fittedContentHeight(keyCatcher.implicitHeight)

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      implicitHeight: panelLayout.implicitHeight
      onMoveRequested: function(dx, dy) { root.moveCursor(dx, dy) }
      onActivateRequested: root.activateCursor()
      onCloseRequested: root.closePanel()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onTextKey: function(t) { if ((t === "u" || t === "U") && root.undoMode !== "") root.undoSwitch() }

      Column {
        id: panelLayout
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Style.spacing.sm

        // 1. Hero 概览区
        PanelHero {
          id: hero
          foreground: Commons.Color.popups.text
          title: root.engineRunning ? Model.resolveName({ id: root.currentMode, name: root.currentName }, root.currentLang) : root.t("OmniPal Engine 未运行")
          detail: ""
          meta: root.engineRunning
            ? (root.autoActive
               ? root.autoText
               : ((root.activeBindingsCount > 0 ? (root.activeBindingsCount + " " + (root.currentLang === "en" ? "binds" : "项覆盖")) : (root.currentLang === "en" ? "Native" : "原生零覆盖"))
                  + "  ·  " + (root.compositorConnected ? "Hyprland" : root.t("未连接 Compositor"))))
            : root.t("引擎已停止")
          iconComponent: Text {
            textFormat: Text.PlainText
            text: root.engineRunning ? root.currentIcon : Icons.glyph.pause
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.display
          }
          trailingControl: Component {
            Row {
              spacing: Style.space(6)
              anchors.verticalCenter: parent ? parent.verticalCenter : undefined

              BorderSurface {
                id: langPill
                implicitWidth: langText.implicitWidth + Style.space(12)
                implicitHeight: langText.implicitHeight + Style.space(4)
                anchors.verticalCenter: parent ? parent.verticalCenter : undefined
                color: langMouse.containsMouse ? Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent"
                borderSpec: Border.controlSpec(langMouse.containsMouse ? "selected" : "normal", Commons.Color.popups.text, Commons.Color.accent)
                radius: Style.cornerRadius

                Text {
                  id: langText
                  textFormat: Text.PlainText
                  anchors.centerIn: parent
                  text: root.currentLang
                  color: langMouse.containsMouse ? Commons.Color.accent : Commons.Color.popups.text
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  font.weight: Font.Medium
                }

                MouseArea {
                  id: langMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  acceptedButtons: Qt.LeftButton | Qt.RightButton
                  z: 100001
                  onClicked: root.toggleLanguage()
                }
              }

              BorderSurface {
                id: briefPill
                visible: root.engineRunning && root.currentBrief !== ""
                implicitWidth: briefText.implicitWidth + Style.space(10)
                implicitHeight: briefText.implicitHeight + Style.space(4)
                anchors.verticalCenter: parent ? parent.verticalCenter : undefined
                color: "transparent"
                borderSpec: Border.controlSpec("normal", Commons.Color.popups.text, Commons.Color.accent)
                radius: Style.cornerRadius

                Text {
                  id: briefText
                  textFormat: Text.PlainText
                  anchors.centerIn: parent
                  text: root.currentBrief
                  color: Commons.Color.muted
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  font.weight: Font.Medium
                }
              }
            }
          }
        }

        // 模式切换撤销提示
        Text {
          width: parent.width
          visible: root.toastText !== ""
          textFormat: Text.PlainText
          text: root.toastText
          color: Commons.Color.accent
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          leftPadding: Style.spacing.controlPaddingX
          MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.undoSwitch() }
        }

        PanelSeparator { foreground: Commons.Color.popups.text }

        // 2. 肌肉记忆模式选择区 (PROFILES — 无边框 + 左侧高亮竖线)
        PanelSectionHeader {
          text: root.t("模式")
          foreground: Commons.Color.popups.text
        }

        Column {
          width: parent.width
          spacing: Style.space(2)

          Repeater {
            model: root.profiles

            delegate: Rectangle {
              id: profileRow
              required property var modelData
              required property int index
              readonly property bool isActive: root.engineRunning && root.currentMode === modelData.id
              readonly property bool isHovered: profileMouse.containsMouse || (root.cursorActive && root.cursorIndex === index)
              readonly property bool isReturn: root.autoActive && root.autoInfo.return_to === profileRow.modelData.id

              width: parent.width
              implicitHeight: profileContent.implicitHeight + Style.space(12)
              radius: Style.cornerRadius
              color: (isActive || isHovered)
                ? Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent)
                : "transparent"

              // 左侧高亮竖线
              Rectangle {
                visible: profileRow.isActive || profileRow.isHovered
                width: Style.space(3)
                height: parent.height - Style.space(8)
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                radius: Style.space(1)
                color: profileRow.isActive ? Commons.Color.accent : Commons.Color.muted
              }

              Row {
                id: profileContent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Style.space(12)
                anchors.rightMargin: Style.space(10)
                spacing: Style.space(8)

                Text {
                  width: Math.max(0, profileContent.width - profileHint.width - profileContent.spacing)
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  elide: Text.ElideRight
                  text: Icons.mode(profileRow.modelData.id) + "  " + Model.resolveName(profileRow.modelData, root.currentLang)
                  color: profileRow.isActive ? Commons.Color.popups.text : Util.alpha(Commons.Color.popups.text, 0.78)
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                  font.weight: profileRow.isActive ? Font.Medium : Font.Normal
                }

                Text {
                  id: profileHint
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  text: profileRow.isActive ? (root.autoActive ? root.t("自动") : "active")
                    : (profileRow.isReturn ? root.t("离开后回到") : String(profileRow.modelData.bindings_count))
                  color: (profileRow.isActive || profileRow.isReturn) ? Commons.Color.accent : Commons.Color.muted
                  font.family: Style.font.family
                  font.pixelSize: Style.font.body
                }
              }

              MouseArea {
                id: profileMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onEntered: root.hoverRow(profileRow.index, true)
                onClicked: root.switchModeWithUndo(profileRow.modelData.id)
              }
            }
          }
        }

        PanelSeparator { foreground: Commons.Color.popups.text }

        // 3. 窗口策略 + 浮动比例 (紧凑成组，单行无边框分段条)
        Column {
          width: parent.width
          spacing: Style.spacing.xs

          Item {
            width: parent.width
            implicitHeight: Math.max(wpHeader.implicitHeight, effPolicyBadge.implicitHeight)

            PanelSectionHeader {
              id: wpHeader
              text: root.t("窗口策略")
              foreground: Commons.Color.popups.text
              anchors.left: parent.left
              anchors.right: effPolicyBadge.left
              anchors.rightMargin: Style.spacing.sm
              anchors.verticalCenter: parent.verticalCenter
              elide: Text.ElideRight
            }

            Text {
              id: effPolicyBadge
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              textFormat: Text.PlainText
              text: (root.policyOverridden ? (root.currentLang === "en" ? "overridden · " : "已覆盖 · ") : "") + (root.currentLang === "en" ? "effective: " : "生效: ") + Model.effWindowModeLabel(root.effectiveWindowMode, root.currentLang)
              color: root.policyOverridden ? Commons.Color.accent : Commons.Color.muted
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
            }
          }

          Rectangle {
            width: parent.width
            implicitHeight: policySegBar.implicitHeight + Style.space(4)
            radius: Style.cornerRadius
            color: Util.alpha(Commons.Color.popups.text, 0.05)

            Row {
              id: policySegBar
              anchors.fill: parent
              anchors.margins: Style.space(2)
              spacing: Style.space(2)

              Repeater {
                model: root.policyOptions
                delegate: Rectangle {
                  id: policyRow
                  required property var modelData
                  required property int index
                  readonly property bool isCurrent: Model.normalizePolicy(root.windowPolicy) === modelData.id
                  readonly property bool isHovered: policyMouse.containsMouse || (root.cursorActive && root.cursorIndex === root.policyBase + index)

                  width: Math.floor((policySegBar.width - Style.space(2) * Math.max(0, root.policyOptions.length - 1)) / Math.max(1, root.policyOptions.length))
                  implicitHeight: policyCellLabel.implicitHeight + Style.space(10)
                  radius: Style.cornerRadius
                  color: isCurrent
                    ? Util.alpha(Commons.Color.accent, 0.16)
                    : (isHovered ? Util.alpha(Commons.Color.popups.text, 0.07) : "transparent")
                  border.width: isCurrent ? 1 : 0
                  border.color: isCurrent ? Util.alpha(Commons.Color.accent, 0.55) : "transparent"

                  Text {
                    id: policyCellLabel
                    anchors.centerIn: parent
                    width: parent.width - Style.space(4)
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    text: Model.resolvePolicyName(policyRow.modelData.id, root.currentLang)
                    color: policyRow.isCurrent ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.78)
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body
                    font.weight: policyRow.isCurrent ? Font.Medium : Font.Normal
                  }

                  MouseArea {
                    id: policyMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onEntered: root.hoverRow(root.policyBase + policyRow.index, true)
                    onClicked: root.setPolicy(policyRow.modelData.id, "bar-menu-click")
                  }
                }
              }
            }
          }

          PanelSectionHeader {
            text: root.t("浮动窗口比例")
            foreground: Commons.Color.popups.text
            topPadding: Style.space(2)
          }

          Rectangle {
            width: parent.width
            implicitHeight: floatSizeRowBar.implicitHeight + Style.space(4)
            radius: Style.cornerRadius
            color: Util.alpha(Commons.Color.popups.text, 0.05)

            Row {
              id: floatSizeRowBar
              anchors.fill: parent
              anchors.margins: Style.space(2)
              spacing: Style.space(2)

              Repeater {
                model: root.floatingSizeOptions
                delegate: Rectangle {
                  id: floatSizeCell
                  required property var modelData
                  required property int index
                  readonly property bool isCurrent: Model.normalizeFloatingSize(root.floatingSize) === modelData.id
                  readonly property bool isHovered: floatSizeMouse.containsMouse || (root.cursorActive && root.cursorIndex === root.floatSizeBase + index)

                  width: Math.floor((floatSizeRowBar.width - Style.space(2) * Math.max(0, root.floatingSizeOptions.length - 1)) / Math.max(1, root.floatingSizeOptions.length))
                  implicitHeight: floatRatioLabel.implicitHeight + Style.space(10)
                  radius: Style.cornerRadius
                  color: isCurrent
                    ? Util.alpha(Commons.Color.accent, 0.16)
                    : (isHovered ? Util.alpha(Commons.Color.popups.text, 0.07) : "transparent")
                  border.width: isCurrent ? 1 : 0
                  border.color: isCurrent ? Util.alpha(Commons.Color.accent, 0.55) : "transparent"

                  Text {
                    id: floatRatioLabel
                    anchors.centerIn: parent
                    width: parent.width - Style.space(4)
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    text: floatSizeCell.modelData.ratio || ""
                    color: floatSizeCell.isCurrent ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.78)
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                    font.weight: floatSizeCell.isCurrent ? Font.Medium : Font.Normal
                  }

                  MouseArea {
                    id: floatSizeMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onEntered: root.hoverRow(root.floatSizeBase + floatSizeCell.index, true)
                    onClicked: root.setFloatingSize(floatSizeCell.modelData.id, "bar-menu-click")
                  }
                }
              }
            }
          }
        }

        PanelSeparator { foreground: Commons.Color.popups.text }

        // 4. 快捷入口 (ACTIONS — 窄长无边框纵向列表)
        PanelSectionHeader {
          text: root.t("快捷入口")
          foreground: Commons.Color.popups.text
        }

        Column {
          width: parent.width
          spacing: Style.space(2)

          Repeater {
            model: root.actionRows
            delegate: CompactTile {
              required property var modelData
              required property int index
              width: parent.width
              row: modelData
              rowIndex: root.actionBase + index
              accentHint: modelData.run === "dock" || modelData.run === "titlebar"
              hint: modelData.run === "dock"
                ? root.dockVisibilityLabel
                : (modelData.run === "titlebar"
                   ? (root.titlebarEnabled ? root.t("开启") : root.t("关闭"))
                   : (modelData.hintKey ? (root.actionHints[modelData.hintKey] || "") : ""))
            }
          }
        }

        PanelSeparator { foreground: Commons.Color.popups.text }

        // 5. 系统 (SYSTEM — 横向无边框工具栏)
        PanelSectionHeader {
          text: root.t("系统")
          foreground: Commons.Color.popups.text
        }

        Row {
          id: systemRowBar
          width: parent.width
          spacing: Style.space(4)

          Repeater {
            model: root.systemRows
            delegate: CompactTile {
              required property var modelData
              required property int index
              width: index === 0
                ? Math.floor((systemRowBar.width - Style.space(4)) * 0.62)
                : Math.floor((systemRowBar.width - Style.space(4)) * 0.38)
              row: modelData
              rowIndex: root.systemBase + index
              accentHint: modelData.run === "restore" && root.restoreArmed
              hint: modelData.run === "restore"
                ? (root.currentMode === "omarchy" ? root.t("当前") : (root.restoreArmed ? root.t("再按一次还原") : ""))
                : ""
            }
          }
        }

        PanelSeparator { foreground: Commons.Color.popups.text }

        // 6. 打开设置（与上方保持统一的极简无边框高亮竖线风格）
        CompactTile {
          width: parent.width
          row: root.settingsRow
          rowIndex: root.settingsRowIndex
          hint: root.actionHints[root.settingsRow.hintKey] || ""
        }
      }
    }
  }

  component CompactTile: Rectangle {
    id: tileItem
    property var row: ({})
    property int rowIndex: -1
    property string hint: ""
    property bool accentHint: false
    readonly property bool isHovered: tileMouse.containsMouse || (root.cursorActive && root.cursorIndex === rowIndex)

    implicitHeight: tileRow.implicitHeight + Style.space(10)
    radius: Style.cornerRadius
    color: isHovered ? Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent"

    // 悬停/键盘焦点左侧高亮竖线
    Rectangle {
      visible: tileItem.isHovered
      width: Style.space(3)
      height: parent.height - Style.space(8)
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      radius: Style.space(1)
      color: Commons.Color.accent
    }

    Row {
      id: tileRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(12)
      anchors.rightMargin: Style.space(10)
      spacing: Style.space(8)

      Text {
        id: tileLabel
        width: Math.max(0, tileRow.width - (tileHint.visible ? (tileHint.width + tileRow.spacing) : 0))
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        elide: Text.ElideRight
        text: (tileItem.row.icon ? (tileItem.row.icon + "  ") : "") + root.t(tileItem.row.label || "")
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.body
      }

      Text {
        id: tileHint
        visible: tileItem.hint !== ""
        width: Math.min(implicitWidth, Math.floor(tileRow.width * 0.45))
        horizontalAlignment: Text.AlignRight
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        elide: Text.ElideRight
        text: tileItem.hint
        color: tileItem.accentHint ? Commons.Color.accent : Commons.Color.muted
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }
    }

    MouseArea {
      id: tileMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: root.hoverRow(tileItem.rowIndex, true)
      onClicked: root.runAction(tileItem.row)
    }
  }

  component ActionRow: Button {
    id: rowItem
    property var row: ({})
    property int rowIndex: -1
    property string hint: ""

    width: parent ? parent.width : implicitWidth
    leftAlign: true
    iconText: row.icon || ""
    text: root.t(row.label || "")
    foreground: Commons.Color.popups.text
    hasCursor: root.cursorActive && root.cursorIndex === rowIndex
    onHovered: function(on) { root.hoverRow(rowItem.rowIndex, on) }
    onClicked: root.runAction(rowItem.row)

    RowHint {
      visible: rowItem.hint !== ""
      text: rowItem.hint
    }
  }

  component RowHint: Text {
    textFormat: Text.PlainText
    anchors.right: parent.right
    anchors.rightMargin: Style.spacing.controlPaddingX
    anchors.verticalCenter: parent.verticalCenter
    color: Commons.Color.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.body
  }
}
