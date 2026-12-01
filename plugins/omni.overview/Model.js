// OmniPal Overview 数据模型与工具方法
// 负责 Hyprland 窗口元数据解析、极坐标武器轮盘几何排布与模糊搜索过滤

.pragma library

function detectAppType(cls, title) {
  var c = (cls || "").toLowerCase()

  if (c.indexOf("code") !== -1 || c.indexOf("vsc") !== -1 || c.indexOf("zed") !== -1 ||
      c.indexOf("sublime") !== -1 || c.indexOf("nvim") !== -1 || c.indexOf("idea") !== -1 ||
      c.indexOf("pycharm") !== -1 || c.indexOf("webstorm") !== -1 || c.indexOf("emacs") !== -1 ||
      c.indexOf("antigravity") !== -1 || c.indexOf("cursor") !== -1) {
    return "code"
  }
  if (c.indexOf("chrome") !== -1 || c.indexOf("firefox") !== -1 || c.indexOf("browser") !== -1 ||
      c.indexOf("brave") !== -1 || c.indexOf("chromium") !== -1 || c.indexOf("edge") !== -1 ||
      c.indexOf("vivaldi") !== -1 || c.indexOf("zen") !== -1 || c.indexOf("epiphany") !== -1) {
    return "browser"
  }
  if (c.indexOf("foot") !== -1 || c.indexOf("kitty") !== -1 || c.indexOf("alacritty") !== -1 ||
      c.indexOf("ghostty") !== -1 || c.indexOf("terminal") !== -1 || c.indexOf("wezterm") !== -1 ||
      c.indexOf("konsole") !== -1 || c.indexOf("xterm") !== -1 || c.indexOf("agent") !== -1) {
    return "terminal"
  }
  if (c.indexOf("thunar") !== -1 || c.indexOf("nautilus") !== -1 || c.indexOf("dolphin") !== -1 ||
      c.indexOf("nemo") !== -1 || c.indexOf("pcmanfm") !== -1 || c.indexOf("file") !== -1) {
    return "files"
  }
  if (c.indexOf("spotify") !== -1 || c.indexOf("music") !== -1 || c.indexOf("audacious") !== -1 ||
      c.indexOf("vlc") !== -1 || c.indexOf("mpv") !== -1) {
    return "media"
  }
  if (c.indexOf("discord") !== -1 || c.indexOf("telegram") !== -1 || c.indexOf("slack") !== -1 ||
      c.indexOf("element") !== -1 || c.indexOf("qq") !== -1 || c.indexOf("wechat") !== -1) {
    return "chat"
  }
  if (c.indexOf("pen") !== -1 || c.indexOf("gimp") !== -1 || c.indexOf("inkscape") !== -1 ||
      c.indexOf("blender") !== -1 || c.indexOf("figma") !== -1) {
    return "graphics"
  }
  return "generic"
}

function formatAppName(cls, title) {
  var c = (cls || "").trim()
  if (!c) {
    return (title && title.trim()) ? title.trim() : "Application"
  }
  var lower = c.toLowerCase()
  var appMap = {
    "code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "vscodium": "VSCodium",
    "google-chrome": "Google Chrome",
    "chromium": "Chromium",
    "firefox": "Firefox",
    "zen-browser": "Zen Browser",
    "brave-browser": "Brave Browser",
    "foot": "Foot Terminal",
    "kitty": "Kitty Terminal",
    "alacritty": "Alacritty",
    "ghostty": "Ghostty",
    "wezterm": "WezTerm",
    "thunar": "Thunar File Manager",
    "org.gnome.nautilus": "Files",
    "nautilus": "Files",
    "org.kde.dolphin": "Dolphin",
    "dolphin": "Dolphin",
    "spotify": "Spotify",
    "discord": "Discord",
    "telegram-desktop": "Telegram",
    "org.telegram.desktop": "Telegram",
    "obsidian": "Obsidian",
    "gimp": "GIMP",
    "inkscape": "Inkscape",
    "blender": "Blender",
    "pen": "Pen Design",
    "antigravity": "Antigravity IDE",
    "org.omarchy.agent": "Omarchy Agent"
  }
  if (appMap[lower]) {
    return appMap[lower]
  }
  var parts = c.split(".")
  var last = parts[parts.length - 1]
  if (last.length > 0) {
    return last.charAt(0).toUpperCase() + last.slice(1)
  }
  return c
}

function resolveIconName(cls, appType) {
  var c = (cls || "").toLowerCase()
  if (c.indexOf("code") !== -1) return "visual-studio-code"
  if (c.indexOf("chrome") !== -1) return "google-chrome"
  if (c.indexOf("firefox") !== -1) return "firefox"
  if (c.indexOf("foot") !== -1) return "foot"
  if (c.indexOf("kitty") !== -1) return "kitty"
  if (c.indexOf("ghostty") !== -1) return "ghostty"
  if (c.indexOf("alacritty") !== -1) return "Alacritty"
  if (c.indexOf("thunar") !== -1 || c.indexOf("nautilus") !== -1 || c.indexOf("dolphin") !== -1) return "system-file-manager"
  if (c.indexOf("spotify") !== -1) return "spotify"
  if (c.indexOf("vlc") !== -1) return "vlc"
  if (c.indexOf("mpv") !== -1) return "mpv"
  if (c.indexOf("steam") !== -1) return "steam"
  if (c.indexOf("discord") !== -1) return "discord"
  if (c.indexOf("telegram") !== -1) return "telegram"
  if (c.indexOf("pen") !== -1) return "pen"
  if (c.indexOf("agent") !== -1 || c.indexOf("omarchy") !== -1) return "omarchy"
  if (c.indexOf("antigravity") !== -1) return "applications-development"
  if (appType === "code") return "text-editor"
  if (appType === "browser") return "web-browser"
  if (appType === "terminal") return "utilities-terminal"
  if (appType === "files") return "system-file-manager"
  if (appType === "media") return "applications-multimedia"
  if (appType === "chat") return "applications-chat"
  if (appType === "graphics") return "applications-graphics"
  return "application-x-executable"
}

function parseFetchOutput(rawText) {
  var text = String(rawText || "")
  var activeAddress = ""
  var activeWsId = 1
  var clientsList = []
  var monitorWidth = 2560
  var monitorHeight = 1440

  var actMatch = text.match(/<<<ACTIVE>>>([\s\S]*?)<<<CLIENTS>>>/)
  var cliMatch = text.match(/<<<CLIENTS>>>([\s\S]*?)<<<WORKSPACES>>>/)
  var monMatch = text.match(/<<<MONITORS>>>([\s\S]*)/)

  var rawActive = actMatch ? actMatch[1].trim() : ""
  var rawClients = cliMatch ? cliMatch[1].trim() : (text.indexOf("<<<CLIENTS>>>") !== -1 ? text.substring(text.indexOf("<<<CLIENTS>>>") + 13).trim() : text)
  var rawMonitors = monMatch ? monMatch[1].trim() : ""

  try {
    var actObj = JSON.parse(rawActive || "{}")
    activeAddress = actObj.address || ""
    if (actObj.workspace && actObj.workspace.id !== undefined) {
      activeWsId = actObj.workspace.id
    }
  } catch (e) {}

  try {
    var monList = JSON.parse(rawMonitors || "[]")
    if (Array.isArray(monList) && monList.length > 0) {
      var targetMon = null
      for (var m = 0; m < monList.length; m++) {
        if (monList[m] && monList[m].focused === true) {
          targetMon = monList[m]
          break
        }
      }
      if (!targetMon) targetMon = monList[0]
      if (targetMon) {
        if (targetMon.width && targetMon.height) {
          var scale = (targetMon.scale && targetMon.scale > 0) ? targetMon.scale : 1
          monitorWidth = Math.round(targetMon.width / scale)
          monitorHeight = Math.round(targetMon.height / scale)
        }
        if (targetMon.activeWorkspace && targetMon.activeWorkspace.id !== undefined) {
          activeWsId = targetMon.activeWorkspace.id
        }
      }
    }
  } catch (e) {}

  try {
    var rawList = JSON.parse(rawClients || "[]")
    if (Array.isArray(rawList)) {
      for (var i = 0; i < rawList.length; i++) {
        var item = rawList[i]
        if (!item || !item.address) continue
        if (item.mapped === false || item.hidden === true) continue
        if (item.class === "Quickshell" || item.class === "omarchy-shell") continue

        var appType = detectAppType(item.class, item.title)
        var appName = formatAppName(item.class, item.title)
        var icon = resolveIconName(item.class, appType)
        var wsId = (item.workspace && item.workspace.id !== undefined) ? item.workspace.id : 1
        var wsName = (item.workspace && item.workspace.name) ? item.workspace.name : String(wsId)

        var posX = (item.at && item.at[0] !== undefined) ? item.at[0] : 0
        var posY = (item.at && item.at[1] !== undefined) ? item.at[1] : 0
        var winW = (item.size && item.size[0] !== undefined) ? item.size[0] : 800
        var winH = (item.size && item.size[1] !== undefined) ? item.size[1] : 600

        var mW = monitorWidth > 0 ? monitorWidth : 2560
        var mH = monitorHeight > 0 ? monitorHeight : 1440
        var normX = Math.max(0, Math.min(1, posX / mW))
        var normY = Math.max(0, Math.min(1, posY / mH))
        var normW = Math.max(0.05, Math.min(1, winW / mW))
        var normH = Math.max(0.05, Math.min(1, winH / mH))

        var layoutMode = "TILED"
        if (item.fullscreen) layoutMode = "FULL"
        else if (item.floating) layoutMode = "FLOAT"

        clientsList.push({
          address: item.address,
          title: item.title || appName,
          initialTitle: item.initialTitle || item.title || "",
          class: item.class || "",
          appName: appName,
          appType: appType,
          iconName: icon,
          pid: item.pid || 0,
          workspaceId: wsId,
          workspaceName: wsName,
          floating: Boolean(item.floating),
          fullscreen: Boolean(item.fullscreen),
          layoutMode: layoutMode,
          resolutionStr: winW + "×" + winH,
          focusHistoryID: (item.focusHistoryID !== undefined) ? item.focusHistoryID : i,
          isFocused: (item.address === activeAddress),
          rawX: posX,
          rawY: posY,
          rawWidth: winW,
          rawHeight: winH,
          normX: normX,
          normY: normY,
          normW: normW,
          normH: normH
        })
      }
    }
  } catch (e) {}

  var wsMap = {}
  for (var k = 0; k < clientsList.length; k++) {
    var c = clientsList[k]
    if (!wsMap[c.workspaceId]) {
      wsMap[c.workspaceId] = {
        id: c.workspaceId,
        name: c.workspaceName,
        count: 0,
        active: (c.workspaceId === activeWsId)
      }
    }
    wsMap[c.workspaceId].count++
  }

  var sortedWs = []
  for (var wId in wsMap) {
    sortedWs.push(wsMap[wId])
  }
  sortedWs.sort(function(a, b) { return a.id - b.id })

  return {
    clients: clientsList,
    activeAddress: activeAddress,
    activeWorkspaceId: activeWsId,
    workspaces: sortedWs,
    monitorWidth: monitorWidth,
    monitorHeight: monitorHeight
  }
}

// 窗口模糊搜索过滤（支持应用名、窗口标题、Class）
function filterWindows(windows, query) {
  if (!windows || !Array.isArray(windows)) return []
  var q = (query || "").trim().toLowerCase()
  if (!q) return windows

  return windows.filter(function(w) {
    var title = (w.title || "").toLowerCase()
    var app = (w.appName || "").toLowerCase()
    var cls = (w.class || "").toLowerCase()
    var initTitle = (w.initialTitle || "").toLowerCase()

    return title.indexOf(q) !== -1 ||
           app.indexOf(q) !== -1 ||
           cls.indexOf(q) !== -1 ||
           initTitle.indexOf(q) !== -1
  })
}

function computeWheelRadii(availW, availH) {
  var w = (availW && availW > 0) ? availW : 1920
  var h = (availH && availH > 0) ? availH : 1080
  var minDim = Math.min(w, h)
  // On screens narrower than 1400px, shrink wheel outer radius so right-hand BlackHole (~200px) never overlaps.
  var rOuter = (w < 1400)
    ? Math.max(210, Math.min(minDim * 0.34, w * 0.5 - 250))
    : Math.max(280, Math.min(minDim * 0.36, 440))
  if (w >= 1400 && w < 1680) {
    rOuter = Math.round(rOuter * 0.88)
  } else {
    rOuter = Math.round(rOuter)
  }
  var rInner = Math.max(130, Math.min(Math.round(rOuter * 0.50), 220))
  var rOuterHover = rOuter + Math.max(18, Math.round(rOuter * 0.068))
  return {
    rInner: rInner,
    rOuter: rOuter,
    rOuterHover: rOuterHover,
    midRadius: Math.round((rInner + rOuter) / 2)
  }
}

// GTA V 经典战术武器轮盘排布算法 (纯真实窗口动态等分，0 虚假占位符)
function calculateGtaWheelLayout(windows, availW, availH) {
  if (!windows || windows.length === 0) return []
  var n = windows.length
  var w = (availW && availW > 0) ? availW : 1920
  var h = (availH && availH > 0) ? availH : 1080
  var cx = w / 2
  var cy = h / 2
  var radii = computeWheelRadii(w, h)
  var rInner = radii.rInner
  var rOuter = radii.rOuter
  var rOuterHover = radii.rOuterHover
  var midR = radii.midRadius

  var results = []
  if (n === 1) {
    var win = windows[0]
    var copy = {}
    for (var p in win) copy[p] = win[p]
    copy.index = 0
    copy.startAngle = 0
    copy.endAngle = 2 * Math.PI
    copy.midAngle = -Math.PI / 2
    copy.rInner = rInner
    copy.rOuter = rOuter
    copy.rOuterHover = rOuterHover
    copy.midRadius = midR
    copy.cx = cx
    copy.cy = cy
    copy.anchorX = cx
    copy.anchorY = cy - midR
    copy.shortcutKey = "1"
    copy.activeName = (win.appName || "APP").toUpperCase()
    copy.hasWindow = true
    copy.cardScale = (w < 1400) ? 0.85 : 1.0
    results.push(copy)
    return results
  }

  var gap = (n <= 2) ? 0.06 : (n <= 4 ? 0.045 : 0.035)
  var step = (2 * Math.PI) / n
  var wedgeSpan = step - gap
  // 槽位 0 始终位于 12 点钟正上方
  var startBase = -Math.PI / 2 - (step / 2)
  var baseScale = (w < 1400) ? 0.85 : 1.0
  var cardScale = baseScale * ((n > 8) ? Math.max(0.65, 8.0 / n) : 1.0)

  for (var i = 0; i < n; i++) {
    var item = windows[i]
    var startA = startBase + i * step + gap / 2
    var endA = startA + wedgeSpan
    var midA = (startA + endA) / 2

    var rowCopy = {}
    for (var prop in item) rowCopy[prop] = item[prop]

    rowCopy.index = i
    rowCopy.hasWindow = true
    rowCopy.startAngle = startA
    rowCopy.endAngle = endA
    rowCopy.midAngle = midA
    rowCopy.rInner = rInner
    rowCopy.rOuter = rOuter
    rowCopy.rOuterHover = rOuterHover
    rowCopy.midRadius = midR
    rowCopy.cx = cx
    rowCopy.cy = cy

    rowCopy.anchorX = Math.round(cx + midR * Math.cos(midA))
    rowCopy.anchorY = Math.round(cy + midR * Math.sin(midA))
    rowCopy.angleDeg = Math.round(midA * 180 / Math.PI)
    rowCopy.shortcutKey = (i < 9) ? String(i + 1) : ""
    rowCopy.activeName = (item.appName || "WINDOW").toUpperCase()
    rowCopy.cardScale = cardScale

    results.push(rowCopy)
  }

  return results
}

// 鼠标极坐标角度转换为选中的武器轮盘扇区索引 (0 到 n-1)
function getWedgeIndexFromAngle(angleRad, n) {
  if (n <= 0) return 0
  var step = (2 * Math.PI) / n
  var startBase = -Math.PI / 2 - (step / 2)
  var diff = angleRad - startBase
  while (diff < 0) diff += 2 * Math.PI
  while (diff >= 2 * Math.PI) diff -= 2 * Math.PI
  var idx = Math.floor(diff / step) % n
  return idx
}
