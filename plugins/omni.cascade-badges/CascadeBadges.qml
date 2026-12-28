pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import "Model.js" as Model

// OmniPal 浮动梯田右上角程序图标服务 (omni.cascade-badges)
// 仅在 effective_window_mode === "floating" 时启用；零截图、零轮询常驻。
Item {
  id: serviceRoot

  property string omarchyPath: Quickshell.env("OMARCHY_PATH")
  property var shell: null
  property var manifest: null

  readonly property string cliPathEnv: (Quickshell.env("HOME") || "") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin:/bin")
  property string statePath: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/omnipal/state.json"
  property string effectiveWindowMode: "tiled"
  property bool engineRunning: false
  property int retryDelayMs: 2000
  readonly property bool floatingActive: serviceRoot.engineRunning && serviceRoot.effectiveWindowMode === "floating"

  property var badgeKeys: []
  property var badgesByKey: ({})

  function loadState(rawText) {
    if (!rawText || rawText.trim() === "") {
      serviceRoot.engineRunning = false
      return
    }
    try {
      const data = JSON.parse(rawText)
      serviceRoot.effectiveWindowMode = String(data.effective_window_mode || "tiled").trim().toLowerCase()
      serviceRoot.engineRunning = true
      serviceRoot.retryDelayMs = 2000
      stateRetryTimer.stop()
      if (serviceRoot.floatingActive) {
        Hyprland.refreshMonitors()
        Hyprland.refreshToplevels()
      }
      serviceRoot.syncBadges()
    } catch (e) {
      serviceRoot.engineRunning = false
    }
  }

  FileView {
    id: stateFile
    path: serviceRoot.statePath
    watchChanges: true
    printErrors: false
    onLoaded: serviceRoot.loadState(text())
    onLoadFailed: {
      serviceRoot.engineRunning = false
      stateRetryTimer.start()
    }
    onFileChanged: reload()
  }

  Timer {
    id: stateRetryTimer
    interval: serviceRoot.retryDelayMs
    repeat: false
    onTriggered: {
      if (!serviceRoot.engineRunning) {
        serviceRoot.retryDelayMs = Math.min(30000, serviceRoot.retryDelayMs * 2)
        stateFile.reload()
      }
    }
  }

  function findDesktopEntry(cls) {
    const appId = String(cls || "").trim()
    if (!appId) return null
    const direct = DesktopEntries.heuristicLookup(appId)
    if (direct) return direct
    const lower = appId.toLowerCase()
    const values = DesktopEntries.applications.values
    for (let i = 0; i < values.length; i++) {
      const e = values[i]
      if (!e) continue
      const sc = String(e.startupClass || "").toLowerCase()
      const eid = String(e.id || "").toLowerCase()
      const base = eid.endsWith(".desktop") ? eid.slice(0, -8) : eid
      if ((sc && sc === lower) || eid === lower || base === lower) return e
    }
    return null
  }

  function resolveIconSource(cls) {
    const entry = serviceRoot.findDesktopEntry(cls)
    const candidates = Model.iconCandidates(entry ? entry.icon : "", cls)
    if (serviceRoot.shell && serviceRoot.shell.appLibrary && typeof serviceRoot.shell.appLibrary.iconSource === "function") {
      const resolved = serviceRoot.shell.appLibrary.iconSource(candidates)
      if (resolved && resolved.length > 0) return resolved
    }
    for (let i = 0; i < candidates.length; i++) {
      const themed = Quickshell.iconPath(candidates[i], true)
      if (themed && themed.length > 0) return themed
    }
    return Quickshell.iconPath("application-x-executable", true)
  }

  function focusWindow(addr) {
    const clean = Model.normalizeWindowAddress(addr)
    if (!clean) return
    Quickshell.execDetached(["env", "PATH=" + serviceRoot.cliPathEnv, "omni-profile", "window", "focus", "--no-warp", "--", clean])
  }

  readonly property var toplevelSnapshots: {
    const list = Hyprland.toplevels.values
    const out = []
    for (let i = 0; i < list.length; i++) {
      const t = list[i]
      if (!t) continue
      const ipc = t.lastIpcObject || ({})
      const wsId = (ipc.workspace && ipc.workspace.id !== undefined)
        ? Number(ipc.workspace.id)
        : (t.workspace ? Number(t.workspace.id) : -1)
      out.push({
        address: String(ipc.address || t.address || ""),
        cls: String(ipc["class"] || (t.wayland ? t.wayland.appId : "") || ""),
        title: String(ipc.title || t.title || ""),
        workspaceId: wsId,
        at: (ipc.at && ipc.at.length >= 2) ? [Number(ipc.at[0]), Number(ipc.at[1])] : null,
        size: (ipc.size && ipc.size.length >= 2) ? [Number(ipc.size[0]), Number(ipc.size[1])] : null,
        floating: ipc.floating === true,
        pinned: Boolean(ipc.pinned),
        hidden: Boolean(ipc.hidden),
        mapped: ipc.mapped !== false,
        fullscreen: Number(ipc.fullscreen || 0),
        focusHistoryID: (ipc.focusHistoryID !== undefined && ipc.focusHistoryID !== null) ? Number(ipc.focusHistoryID) : 9999,
        activated: Boolean(t.activated)
      })
    }
    return out
  }

  readonly property var monitorSnapshots: {
    const screens = Quickshell.screens
    const out = []
    for (let i = 0; i < screens.length; i++) {
      const scr = screens[i]
      if (!scr) continue
      const mon = Hyprland.monitorFor(scr)
      const activeWsId = (mon && mon.activeWorkspace) ? Number(mon.activeWorkspace.id) : -1
      const ipc = (mon && mon.lastIpcObject) ? mon.lastIpcObject : null
      const r = (ipc && ipc.reserved && ipc.reserved.length >= 4) ? ipc.reserved : [0, 0, 0, 0]
      const x = (ipc && ipc.x !== undefined) ? Number(ipc.x) : Number(scr.x || 0)
      const y = (ipc && ipc.y !== undefined) ? Number(ipc.y) : Number(scr.y || 0)
      out.push({
        screen: scr,
        screenName: String(scr.name || ("scr-" + i)),
        activeWorkspaceId: activeWsId,
        rect: {
          x: x,
          y: y,
          width: Number(scr.width || 0),
          height: Number(scr.height || 0),
          reservedLeft: Number(r[0] || 0),
          reservedTop: Number(r[1] || 0),
          reservedRight: Number(r[2] || 0),
          reservedBottom: Number(r[3] || 0)
        }
      })
    }
    return out
  }

  function syncBadges() {
    if (!serviceRoot.floatingActive) {
      if (serviceRoot.badgeKeys.length > 0) {
        serviceRoot.badgesByKey = ({})
        serviceRoot.badgeKeys = []
      }
      return
    }

    const nextMap = ({})
    const nextKeys = []
    const mons = serviceRoot.monitorSnapshots
    const clients = serviceRoot.toplevelSnapshots

    for (let i = 0; i < mons.length; i++) {
      const m = mons[i]
      if (!m || m.activeWorkspaceId <= 0) continue
      const rawList = Model.computeBadges(clients, m.rect, m.activeWorkspaceId)
      for (let j = 0; j < rawList.length; j++) {
        const item = rawList[j]
        const key = m.screenName + "::" + item.address
        item.key = key
        item.screen = m.screen
        item.iconSource = serviceRoot.resolveIconSource(item.cls)
        nextMap[key] = item
        nextKeys.push(key)
      }
    }

    serviceRoot.badgesByKey = nextMap
    if (!Model.keysEqual(serviceRoot.badgeKeys, nextKeys)) {
      serviceRoot.badgeKeys = nextKeys
    }
    console.warn("CASCADE_DIAG floating=" + serviceRoot.floatingActive + " mons=" + mons.length + " clients=" + clients.length + " keys=" + nextKeys.length)
  }

  onFloatingActiveChanged: syncBadges()
  onToplevelSnapshotsChanged: syncBadges()
  onMonitorSnapshotsChanged: syncBadges()

  Timer {
    id: syncDebounceTimer
    interval: 60
    repeat: false
    onTriggered: {
      if (!serviceRoot.floatingActive) return
      Hyprland.refreshMonitors()
      Hyprland.refreshToplevels()
    }
  }

  Timer {
    id: dragSyncTimer
    interval: 450
    repeat: true
    running: serviceRoot.floatingActive && serviceRoot.badgeKeys.length > 0
    onTriggered: Hyprland.refreshToplevels()
  }

  Connections {
    target: Hyprland
    function onRawEvent(event) {
      if (!serviceRoot.floatingActive) return
      const name = event ? String(event.name || "") : ""
      if (name === "openwindow" || name === "closewindow" || name === "activewindow"
          || name === "activewindowv2" || name === "workspace" || name === "workspacev2"
          || name === "changefloatingmode" || name === "fullscreen" || name === "movewindow"
          || name === "movewindowv2" || name === "windowtitle" || name === "windowtitlev2"
          || name === "configreloaded") {
        syncDebounceTimer.restart()
      }
    }
  }

  function open(payloadJson) {
    Hyprland.refreshMonitors()
    Hyprland.refreshToplevels()
    serviceRoot.syncBadges()
  }

  function diag() {
    return JSON.stringify({
      engineRunning: serviceRoot.engineRunning,
      effectiveWindowMode: serviceRoot.effectiveWindowMode,
      floatingActive: serviceRoot.floatingActive,
      mons: serviceRoot.monitorSnapshots.length,
      mon0: serviceRoot.monitorSnapshots[0] ? { ws: serviceRoot.monitorSnapshots[0].activeWorkspaceId, rect: serviceRoot.monitorSnapshots[0].rect } : null,
      clients: serviceRoot.toplevelSnapshots.length,
      c0: serviceRoot.toplevelSnapshots[0] || null,
      keys: serviceRoot.badgeKeys
    })
  }

  function close() {
  }

  Component.onCompleted: {
    Hyprland.refreshMonitors()
    Hyprland.refreshToplevels()
    syncBadges()
  }

  Variants {
    model: serviceRoot.badgeKeys
    delegate: Component {
      BadgeWindow {
        required property var modelData
        readonly property var entry: serviceRoot.badgesByKey[modelData] || null
        screen: entry ? entry.screen : null
        service: serviceRoot
        badge: entry
      }
    }
  }
}
