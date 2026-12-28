.pragma library

var DIALOG_KEYWORDS = [
  "polkit",
  "pinentry",
  "xdg-desktop-portal",
  "gcr-prompter",
  "ksshaskpass"
]

function normalizeWindowAddress(addr) {
  var s = String(addr || "").trim()
  var m = s.match(/^(?:address:)?(0x[0-9a-fA-F]+)$/)
  return m ? m[1] : ""
}

function isDialogOrTiny(win) {
  if (!win || !Array.isArray(win.size) || win.size.length < 2) return true
  if (Number(win.size[0]) < 180 || Number(win.size[1]) < 120) return true
  var cls = String(win.cls || win["class"] || "").toLowerCase()
  for (var i = 0; i < DIALOG_KEYWORDS.length; i++) {
    if (cls.indexOf(DIALOG_KEYWORDS[i]) !== -1) return true
  }
  return false
}

function iconCandidates(entryIcon, cls) {
  var seen = ({})
  var out = []
  function add(name) {
    var v = String(name || "").trim()
    if (!v || seen[v]) return
    seen[v] = true
    out.push(v)
  }

  add(entryIcon)
  var raw = String(cls || "").trim()
  var lower = raw.toLowerCase()
  add(raw)
  add(lower)
  if (lower.length > 4 && lower.slice(-4) === "-app") {
    add(lower.slice(0, -4))
  }

  if (lower.indexOf("chrome") !== -1) {
    add("google-chrome")
    add("web-browser")
  } else if (lower.indexOf("code") !== -1) {
    add(lower)
    add("visual-studio-code")
  } else if (lower.indexOf("antigravity") !== -1) {
    add("antigravity")
    add("applications-development")
  } else if (lower.indexOf("chatgpt") !== -1) {
    add("chatgpt")
  } else if (lower.indexOf("firefox") !== -1) {
    add("firefox")
    add("web-browser")
  } else if (lower.indexOf("foot") !== -1) {
    add("foot")
    add("utilities-terminal")
  } else if (lower.indexOf("kitty") !== -1) {
    add("kitty")
    add("utilities-terminal")
  } else if (lower.indexOf("ghostty") !== -1) {
    add("ghostty")
    add("utilities-terminal")
  } else if (lower.indexOf("alacritty") !== -1) {
    add("Alacritty")
    add("utilities-terminal")
  }

  add("application-x-executable")
  return out
}

function shortTitle(title, cls, maxLen) {
  var limit = (typeof maxLen === "number" && maxLen > 4) ? Math.floor(maxLen) : 28
  var t = String(title || "").trim()
  if (!t) {
    var c = String(cls || "").trim()
    if (!c) return ""
    var parts = c.split(".")
    t = parts[parts.length - 1] || c
  }
  if (t.length <= limit) return t
  return t.slice(0, limit - 1) + "…"
}

function keysEqual(a, b) {
  if (!Array.isArray(a) || !Array.isArray(b)) return false
  if (a.length !== b.length) return false
  for (var i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false
  }
  return true
}

function computeBadges(clients, monitorRect, activeWsId, options) {
  if (!Array.isArray(clients) || !monitorRect || !(Number(activeWsId) > 0)) return []

  var opts = options || {}
  var badgeSize = Number(opts.badgeSize) > 0 ? Number(opts.badgeSize) : 42
  var gapX = (opts.gapX !== undefined) ? Number(opts.gapX) : 8
  var offsetY = (opts.offsetY !== undefined) ? Number(opts.offsetY) : 2
  var minRightMargin = (opts.minRightMargin !== undefined) ? Number(opts.minRightMargin) : 4
  var maxExpand = Number(opts.maxExpand) > 0 ? Number(opts.maxExpand) : 260

  var monX = Number(monitorRect.x || 0)
  var monY = Number(monitorRect.y || 0)
  var monW = Number(monitorRect.width || 0)
  var monH = Number(monitorRect.height || 0)
  if (monW <= 0 || monH <= 0) return []

  var resTop = Number(monitorRect.reservedTop || 0)
  var resBottom = Number(monitorRect.reservedBottom || 0)
  var wsTarget = Number(activeWsId)

  for (var f = 0; f < clients.length; f++) {
    var fc = clients[f]
    if (!fc) continue
    var fWsId = fc.workspaceId !== undefined ? Number(fc.workspaceId)
      : (fc.workspace && fc.workspace.id !== undefined ? Number(fc.workspace.id) : -1)
    if (fWsId === wsTarget && fc.mapped !== false && !fc.hidden && Number(fc.fullscreen || 0) >= 2) {
      return []
    }
  }

  var candidates = []
  for (var i = 0; i < clients.length; i++) {
    var c = clients[i]
    if (!c || c.mapped === false || c.hidden) continue
    var wsId = c.workspaceId !== undefined ? Number(c.workspaceId)
      : (c.workspace && c.workspace.id !== undefined ? Number(c.workspace.id) : -1)
    if (wsId !== wsTarget) continue
    if (c.floating !== true || c.pinned) continue
    if (Number(c.fullscreen || 0) !== 0) continue

    var addr = normalizeWindowAddress(c.address)
    if (!addr) continue
    if (!Array.isArray(c.at) || c.at.length < 2 || !Array.isArray(c.size) || c.size.length < 2) continue
    if (isDialogOrTiny(c)) continue

    candidates.push({
      address: addr,
      cls: String(c.cls || c["class"] || ""),
      title: String(c.title || ""),
      at: c.at,
      size: c.size,
      focusHistoryID: (c.focusHistoryID !== undefined && c.focusHistoryID !== null) ? Number(c.focusHistoryID) : 9999,
      activated: Boolean(c.activated)
    })
  }

  candidates.sort(function(a, b) {
    if (a.focusHistoryID !== b.focusHistoryID) return a.focusHistoryID - b.focusHistoryID
    return a.address < b.address ? -1 : (a.address > b.address ? 1 : 0)
  })

  var minY = resTop + 4
  var maxY = monH - resBottom - badgeSize - 4
  if (maxY < minY) return []

  var placed = []
  for (var j = 0; j < candidates.length; j++) {
    var win = candidates[j]
    var winLeft = Number(win.at[0]) - monX
    var winTop = Number(win.at[1]) - monY
    var winW = Number(win.size[0])
    var winH = Number(win.size[1])
    var winRight = winLeft + winW

    if (winTop >= monH - resBottom || (winTop + winH) <= resTop) continue

    var bx = Math.round(winRight + gapX)
    if (bx < 4 || (bx + badgeSize) > (monW - minRightMargin)) continue

    var by = Math.max(minY, Math.min(maxY, Math.round(winTop + offsetY)))
    var winMaxY = Math.round(winTop + winH - badgeSize)
    var validPos = true

    for (var guard = 0; guard < 24; guard++) {
      var collided = null
      for (var p = 0; p < placed.length; p++) {
        var other = placed[p]
        if (Math.abs(bx - other.x) < badgeSize && Math.abs(by - other.y) < badgeSize) {
          collided = other
          break
        }
      }
      if (!collided) break
      by = collided.y + badgeSize + 4
      if (by > maxY || by > winMaxY) {
        validPos = false
        break
      }
    }

    if (!validPos) continue

    var maxExpandWidth = Math.max(badgeSize, Math.min(maxExpand, monW - bx - 8))
    placed.push({
      address: win.address,
      cls: win.cls,
      title: win.title,
      shortTitle: shortTitle(win.title, win.cls, 28),
      x: bx,
      y: by,
      maxExpandWidth: maxExpandWidth,
      focused: win.activated || win.focusHistoryID === 0
    })
  }

  placed.sort(function(a, b) {
    return a.address < b.address ? -1 : (a.address > b.address ? 1 : 0)
  })
  return placed
}
