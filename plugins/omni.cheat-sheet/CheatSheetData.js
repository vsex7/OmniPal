.pragma library

// Pure data helpers for the cheat-sheet HUD.
//
// Everything here operates on rows handed over by the OmniPal Engine
// (`omni-profile cheatsheet --json`, which joins profiles/*.json with
// schema/actions.json). This file deliberately contains NO keybindings:
// AGENTS.md 铁律 3 keeps the shortcut truth in schema/ + profiles/.
//
// CATEGORY_LABELS is cosmetic display metadata only. A category that is not
// listed renders with its raw schema id, so adding a new category to
// schema/actions.json surfaces in the HUD without a plugin change.

var CATEGORY_LABELS = {
  window: "窗口管理",
  snap: "窗口贴靠",
  navigation: "工作区 / 导航",
  launcher: "启动器",
  apps: "系统应用",
  app: "应用快捷键转发",
  tools: "效率工具",
  system: "会话与安全",
  omarchy: "Omarchy 原生与智能体",
  omnipal: "OmniPal 固定入口（所有模式通用）",
  other: "其他"
};

var CATEGORY_LABELS_EN = {
  window: "Window Management",
  snap: "Window Snapping",
  navigation: "Workspaces & Navigation",
  launcher: "Launcher",
  apps: "System Apps",
  app: "App Shortcut Forwarding",
  tools: "Tools",
  system: "Session & System",
  omarchy: "Omarchy Native & Agents",
  omnipal: "OmniPal Fixed Shortcuts (All Modes)",
  other: "Other"
};

function categoryLabel(category, lang) {
  var id = String(category || "other");
  if (lang === "en" && CATEGORY_LABELS_EN[id] !== undefined) return CATEGORY_LABELS_EN[id];
  return CATEGORY_LABELS[id] !== undefined ? CATEGORY_LABELS[id] : id;
}

// rows: [{ key, name, category, description }, ...]
//   -> [{ id, label, items: [{ key, name, description }, ...] }, ...]
//
// Group order follows first appearance, i.e. the order of the active profile's
// bindings. Sorting here would silently override the profile author's intent.
function groupByCategory(rows, lang) {
  var out = [];
  var index = {};
  if (!rows || !rows.length) return out;

  for (var i = 0; i < rows.length; i++) {
    var row = rows[i];
    if (!row) continue;
    var id = String(row.category || "other");
    var group = index[id];
    if (!group) {
      group = { id: id, label: categoryLabel(id, lang), items: [] };
      index[id] = group;
      out.push(group);
    }
    group.items.push({
      key: String(row.key || ""),
      name: String(row.name || ""),
      description: String(row.description || "")
    });
  }
  return out;
}

// "SUPER + SHIFT + S" -> ["SUPER", "SHIFT", "S"] for one chip per key.
function splitCombo(key) {
  var raw = String(key || "");
  var out = [];
  var groups = raw.split("/");
  for (var gi = 0; gi < groups.length; gi++) {
    if (gi > 0) out.push("/");
    var parts = groups[gi].split("+");
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i].trim();
      if (part) out.push(part);
    }
  }
  return out.length ? out : [raw];
}

// Deterministic body height so the card sizes itself before any delegate is
// laid out — no post-layout resize flash when the HUD is summoned.
function contentHeight(groups, rowHeight, headerHeight, groupGap) {
  var total = 0;
  if (!groups || !groups.length) return total;
  for (var i = 0; i < groups.length; i++) {
    total += headerHeight + groups[i].items.length * rowHeight;
    if (i < groups.length - 1) total += groupGap;
  }
  return total;
}

// ------------------------------------------------------------- keycaps ---

var MODIFIER_ALIASES = {
  SUPER: "super", MOD4: "super", WIN: "super", META: "super",
  CMD: "super", COMMAND: "super",
  ALT: "alt", OPTION: "alt", MOD1: "alt",
  CTRL: "ctrl", CONTROL: "ctrl",
  SHIFT: "shift"
};

function partModifier(part) {
  var up = String(part || "").trim().toUpperCase();
  return MODIFIER_ALIASES[up] !== undefined ? MODIFIER_ALIASES[up] : "";
}

var SHARED_KEY_LABELS = {
  RETURN: "↵", ENTER: "↵", ESCAPE: "Esc", ESC: "Esc",
  BACKSPACE: "⌫", DELETE: "Del", TAB: "⇥", SPACE: "␣",
  UP: "↑", DOWN: "↓", LEFT: "←", RIGHT: "→",
  COMMA: ",", PERIOD: ".", SLASH: "/", SEMICOLON: ";", APOSTROPHE: "'",
  MINUS: "-", EQUAL: "=", BACKSLASH: "\\", GRAVE: "`",
  BRACKETLEFT: "[", BRACKETRIGHT: "]",
  PRINT: "PrtSc", PAUSE: "Pause", CAPS_LOCK: "Caps"
};

var KEYCAP_MAC = {
  SUPER: "⌘", MOD4: "⌘", WIN: "⌘", META: "⌘", CMD: "⌘", COMMAND: "⌘",
  ALT: "⌥", OPTION: "⌥", MOD1: "⌥",
  CTRL: "⌃", CONTROL: "⌃",
  SHIFT: "⇧",
  RETURN: "↵", ENTER: "↵", ESCAPE: "⎋", ESC: "⎋",
  BACKSPACE: "⌫", DELETE: "⌦", TAB: "⇥", SPACE: "␣",
  UP: "↑", DOWN: "↓", LEFT: "←", RIGHT: "→"
};

var KEYCAP_WINDOWS = {
  SUPER: "⊞ Win", MOD4: "⊞ Win", WIN: "⊞ Win", META: "⊞ Win", CMD: "⊞ Win",
  ALT: "Alt", OPTION: "Alt", MOD1: "Alt",
  CTRL: "Ctrl", CONTROL: "Ctrl",
  SHIFT: "Shift",
  RETURN: "↵ Enter", ENTER: "↵ Enter", ESCAPE: "Esc", ESC: "Esc",
  BACKSPACE: "⌫", DELETE: "Del", TAB: "⇥ Tab", SPACE: "␣",
  UP: "↑", DOWN: "↓", LEFT: "←", RIGHT: "→"
};

var KEYCAP_GENERIC = {
  SUPER: "Super", MOD4: "Super", WIN: "Super", META: "Super", CMD: "Super",
  ALT: "Alt", OPTION: "Alt", MOD1: "Alt",
  CTRL: "Ctrl", CONTROL: "Ctrl",
  SHIFT: "Shift",
  RETURN: "Enter", ENTER: "Enter", ESCAPE: "Esc", ESC: "Esc",
  BACKSPACE: "⌫", DELETE: "Del", TAB: "Tab", SPACE: "␣",
  UP: "↑", DOWN: "↓", LEFT: "←", RIGHT: "→"
};

function formatKeyCap(part, mode) {
  var raw = String(part || "").trim();
  if (!raw) return "";
  var up = raw.toUpperCase();
  var m = String(mode || "").toLowerCase();
  var table = m === "mac" ? KEYCAP_MAC : (m === "windows" ? KEYCAP_WINDOWS : KEYCAP_GENERIC);
  if (table[up] !== undefined) return table[up];
  if (SHARED_KEY_LABELS[up] !== undefined) return SHARED_KEY_LABELS[up];
  if (up.length <= 2 && up >= "A" && up !== "") return up;
  return raw.charAt(0).toUpperCase() + raw.slice(1).toLowerCase();
}

var KEY_SEARCH_ALIASES = {
  SUPER: "super win cmd command meta ⌘ ⊞",
  MOD4: "super win cmd command meta ⌘ ⊞",
  WIN: "super win cmd command meta ⌘ ⊞",
  META: "super win cmd command meta ⌘ ⊞",
  CMD: "super win cmd command meta ⌘ ⊞",
  COMMAND: "super win cmd command meta ⌘ ⊞",
  ALT: "alt option opt ⌥",
  OPTION: "alt option opt ⌥",
  MOD1: "alt option opt ⌥",
  CTRL: "ctrl control ⌃",
  CONTROL: "ctrl control ⌃",
  SHIFT: "shift ⇧",
  RETURN: "return enter ↵",
  ENTER: "return enter ↵",
  ESCAPE: "escape esc ⎋",
  ESC: "escape esc ⎋",
  BACKSPACE: "backspace bs ⌫",
  DELETE: "delete del ⌦",
  TAB: "tab ⇥",
  SPACE: "space ␣",
  UP: "up ↑",
  DOWN: "down ↓",
  LEFT: "left ←",
  RIGHT: "right →",
  COMMA: "comma ,",
  PERIOD: "period .",
  SLASH: "slash /",
  SEMICOLON: "semicolon ;",
  APOSTROPHE: "apostrophe '",
  MINUS: "minus -",
  EQUAL: "equal =",
  BACKSLASH: "backslash \\",
  GRAVE: "grave `",
  PRINT: "print prtsc prtscr",
  PAUSE: "pause",
  CAPS_LOCK: "caps capslock"
};

function modeDisplayName(mode, lang) {
  var m = String(mode || "").toLowerCase();
  if (m === "windows") return "Windows 11";
  if (m === "mac") return "macOS";
  if (m === "omarchy") return lang === "en" ? "Omarchy Native" : "Omarchy 原生";
  return String(mode || "");
}

function searchableKeyText(keyCombo, mode) {
  var raw = String(keyCombo || "").trim();
  if (!raw) return "";
  var tokens = [raw];
  var parts = splitCombo(raw);
  for (var i = 0; i < parts.length; i++) {
    var p = parts[i];
    if (!p || p === "/") continue;
    var up = p.toUpperCase();
    if (KEY_SEARCH_ALIASES[up] !== undefined) tokens.push(KEY_SEARCH_ALIASES[up]);
    if (mode) {
      tokens.push(formatKeyCap(p, mode));
    } else {
      tokens.push(formatKeyCap(p, "windows"));
      tokens.push(formatKeyCap(p, "mac"));
      tokens.push(formatKeyCap(p, "omarchy"));
    }
  }
  return tokens.join(" ").toLowerCase();
}

function _pressedModList(pressedModifiers) {
  if (!pressedModifiers) return [];
  if (Array.isArray(pressedModifiers)) {
    var arr = [];
    for (var i = 0; i < pressedModifiers.length; i++) {
      var v = String(pressedModifiers[i] || "").toLowerCase();
      if (v) arr.push(v);
    }
    return arr;
  }
  var out = [];
  for (var k in pressedModifiers) {
    if (pressedModifiers[k]) out.push(String(k).toLowerCase());
  }
  return out;
}

function isModifierActive(keyCombo, pressedModifiers) {
  var pressed = _pressedModList(pressedModifiers);
  if (!pressed.length) return false;
  var parts = splitCombo(keyCombo);
  for (var i = 0; i < parts.length; i++) {
    var mod = partModifier(parts[i]);
    if (mod && pressed.indexOf(mod) !== -1) return true;
  }
  return false;
}

// True when at least one combo alternative ("A / B") uses EVERY pressed modifier.
function matchesComboModifiers(keyCombo, pressedModifiers) {
  var pressed = _pressedModList(pressedModifiers);
  if (!pressed.length) return false;
  var groups = splitComboGroups(keyCombo);
  for (var gi = 0; gi < groups.length; gi++) {
    var comboMods = {};
    var parts = groups[gi];
    for (var i = 0; i < parts.length; i++) {
      var mod = partModifier(parts[i]);
      if (mod) comboMods[mod] = true;
    }
    var allHit = true;
    for (var pi = 0; pi < pressed.length; pi++) {
      if (!comboMods[pressed[pi]]) {
        allHit = false;
        break;
      }
    }
    if (allHit) return true;
  }
  return false;
}

// ------------------------------------------------------- category filter ---

function extractCategories(rows, lang) {
  var out = [{ id: "all", label: lang === "en" ? "All" : "全部", count: 0 }];
  if (!rows || !rows.length) return out;
  out[0].count = rows.length;
  var index = {};
  for (var i = 0; i < rows.length; i++) {
    var row = rows[i];
    if (!row) continue;
    var id = String(row.category || "other");
    if (index[id] === undefined) {
      index[id] = out.length;
      out.push({ id: id, label: categoryLabel(id, lang), count: 1 });
    } else {
      out[index[id]].count += 1;
    }
  }
  return out;
}

function filterRows(rawRows, query, selectedCategory) {
  var rows = rawRows || [];
  var q = String(query || "").trim().toLowerCase();
  var cat = String(selectedCategory || "all");
  var out = [];
  for (var i = 0; i < rows.length; i++) {
    var row = rows[i];
    if (!row) continue;
    if (cat !== "all" && String(row.category || "other") !== cat) continue;
    if (q !== "") {
      var k = searchableKeyText(row.key, "");
      var n = String(row.name || "").toLowerCase();
      var d = String(row.description || "").toLowerCase();
      if (k.indexOf(q) === -1 && n.indexOf(q) === -1 && d.indexOf(q) === -1) continue;
    }
    out.push(row);
  }
  return out;
}

function escapeStyled(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function highlightMatches(text, query, color) {
  var src = String(text || "");
  var q = String(query || "").trim();
  if (q === "") return escapeStyled(src);
  var lower = src.toLowerCase();
  var ql = q.toLowerCase();
  var out = "";
  var pos = 0;
  while (true) {
    var hit = lower.indexOf(ql, pos);
    if (hit === -1) break;
    out += escapeStyled(src.substring(pos, hit));
    out += '<b><font color="' + escapeStyled(color || "#e2a03f") + '">' + escapeStyled(src.substring(hit, hit + q.length)) + "</font></b>";
    pos = hit + q.length;
  }
  return out + escapeStyled(src.substring(pos));
}

// ------------------------------------------------ multi-mode matrix table ---

function splitComboGroups(key) {
  var raw = String(key || "").trim();
  if (!raw) return [];
  var groups = raw.split("/");
  var out = [];
  for (var gi = 0; gi < groups.length; gi++) {
    var parts = groups[gi].split("+");
    var combo = [];
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i].trim();
      if (part) combo.push(part);
    }
    if (combo.length) out.push(combo);
  }
  return out;
}

function modeKeyForRow(row, mode) {
  if (!row) return "";
  var m = String(mode || "").toLowerCase();
  if (m === "windows") return String(row.winKey || "");
  if (m === "mac") return String(row.macKey || "");
  if (m === "omarchy") return String(row.omaKey || "");
  return "";
}

function isMatrixRowModifierActive(row, pressedModifiers, activeMode) {
  if (!row || !pressedModifiers) return false;
  var m = String(activeMode || "").toLowerCase();
  if (m === "windows" || m === "mac" || m === "omarchy") {
    return matchesComboModifiers(modeKeyForRow(row, m), pressedModifiers);
  }
  return matchesComboModifiers(row.winKey, pressedModifiers)
    || matchesComboModifiers(row.macKey, pressedModifiers)
    || matchesComboModifiers(row.omaKey, pressedModifiers);
}

function _matrixMergeKey(row) {
  var act = String(row.action || "");
  if (!act || act === "forward_shortcut") return act + "\0" + String(row.name || "");
  return act;
}

function _mergeMatrixEntries(winRows, macRows, omaRows) {
  var entries = [];
  var byKey = {};

  function ingest(rows, field) {
    var list = rows || [];
    for (var i = 0; i < list.length; i++) {
      var r = list[i];
      if (!r) continue;
      var mk = _matrixMergeKey(r);
      var item = byKey[mk];
      if (!item) {
        item = {
          action: String(r.action || ""),
          name: String(r.name || ""),
          description: String(r.description || ""),
          category: String(r.category || "other"),
          fixed: r.fixed === true,
          fixedKey: String(r.fixed_key || ""),
          winKey: "",
          macKey: "",
          omaKey: ""
        };
        byKey[mk] = item;
        entries.push(item);
      } else {
        if (!item.name && r.name) item.name = String(r.name);
        if (!item.description && r.description) item.description = String(r.description);
        if (r.fixed === true) {
          item.fixed = true;
          if (r.fixed_key) item.fixedKey = String(r.fixed_key);
        }
      }
      if (r.key) item[field] = String(r.key);
    }
  }

  ingest(winRows, "winKey");
  ingest(macRows, "macKey");
  ingest(omaRows, "omaKey");
  return entries;
}

function extractMatrixCategories(winRows, macRows, omaRows, lang, onlyMode) {
  var entries = _mergeMatrixEntries(winRows, macRows, omaRows);
  var modeFilter = String(onlyMode || "").toLowerCase();
  var scoped = [];
  for (var i = 0; i < entries.length; i++) {
    if (modeFilter && !modeKeyForRow(entries[i], modeFilter)) continue;
    scoped.push(entries[i]);
  }
  return extractCategories(scoped, lang);
}

function buildMatrixGroups(winRows, macRows, omaRows, query, lang, selectedCategory, onlyMode) {
  var entries = _mergeMatrixEntries(winRows, macRows, omaRows);
  var q = String(query || "").trim().toLowerCase();
  var cat = String(selectedCategory || "all");
  var modeFilter = String(onlyMode || "").toLowerCase();

  var scoped = [];
  for (var si = 0; si < entries.length; si++) {
    var se = entries[si];
    if (modeFilter && !modeKeyForRow(se, modeFilter)) continue;
    scoped.push(se);
  }
  var categories = extractCategories(scoped, lang);

  var groups = [];
  var groupIndex = {};
  var totalCount = 0;

  for (var i = 0; i < scoped.length; i++) {
    var e = scoped[i];
    if (cat !== "all" && e.category !== cat) continue;
    var catLabel = categoryLabel(e.category, lang);
    if (q !== "") {
      var keyHay = modeFilter
        ? searchableKeyText(modeKeyForRow(e, modeFilter), modeFilter)
        : (searchableKeyText(e.winKey, "windows") + " " + searchableKeyText(e.macKey, "mac") + " " + searchableKeyText(e.omaKey, "omarchy"));
      var hay = (e.name + " " + e.description + " " + e.category + " " + catLabel + " " + keyHay).toLowerCase();
      if (hay.indexOf(q) === -1) continue;
    }
    var g = groupIndex[e.category];
    if (!g) {
      g = { id: e.category, label: catLabel, items: [] };
      groupIndex[e.category] = g;
      groups.push(g);
    }
    g.items.push(e);
    totalCount += 1;
  }

  return { groups: groups, count: totalCount, categories: categories };
}
