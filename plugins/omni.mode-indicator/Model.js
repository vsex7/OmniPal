// Model.js - OmniPal Mode Indicator Pure Helper Functions

.pragma library

var DEFAULT_ICONS = {
  "windows": "⊞",
  "mac":     "◆",
  "omarchy": "⊡"
};

var DEFAULT_BRIEFS = {
  "windows": "WIN",
  "mac":     "MAC",
  "omarchy": "OMA"
};

var DEFAULT_NAMES = {
  "windows": "Windows 11",
  "mac":     "macOS",
  "omarchy": "原生"
};

function defaultIcon(id) {
  var key = String(id || "").toLowerCase();
  return DEFAULT_ICONS[key] || "◇";
}

function defaultBrief(id) {
  var key = String(id || "").toLowerCase();
  if (DEFAULT_BRIEFS[key]) return DEFAULT_BRIEFS[key];
  if (!id) return "OMA";
  return id.length > 4 ? id.substring(0, 3).toUpperCase() : id.toUpperCase();
}

function resolveIcon(item) {
  if (!item) return "◇";
  if (item.display && item.display.icon) return item.display.icon;
  return defaultIcon(item.id || item.mode);
}

function resolveBrief(item) {
  if (!item) return "OMA";
  if (item.display && item.display.brief) return item.display.brief;
  return defaultBrief(item.id || item.mode);
}

function resolveName(item, lang) {
  var isEn = (lang === "en");
  if (!item) return (isEn ? "Native" : "原生");
  var key = String(item.id || item.mode || "").toLowerCase();
  if (key === "omarchy") return (isEn ? "Native" : "原生");
  if (key === "windows") return "Windows 11";
  if (key === "mac") return "macOS";
  if (item.name) {
    if (isEn && (item.name === "原生" || item.name === "Omarchy 原生模式")) return "Native";
    return item.name;
  }
  return DEFAULT_NAMES[key] || item.id || (isEn ? "Unknown Mode" : "未知模式");
}

// Fallback shown only when the engine is unreachable. Kept synced with profiles/*.json.
function fallbackProfiles() {
  return [
    {
      "id": "windows",
      "name": "Windows 11",
      "description": "还原 Windows 11 常用快捷键（Alt+F4 关闭窗口、Super+方向键贴靠、Super+E 文件管理器、Super+Alt+V 剪贴板历史等；Super+V 粘贴与 Super+Ctrl+L 锁屏沿用 Omarchy 原生）",
      "bindings_count": 19,
      "display": { "icon": "⊞", "brief": "WIN" },
      "window_mode": "tiled"
    },
    {
      "id": "mac",
      "name": "macOS",
      "description": "还原 macOS 常用快捷键（Cmd 键转发、Super+Shift+4 区域截图、Super+Ctrl+Q 锁屏、Super+Up 任务概览等）",
      "bindings_count": 43,
      "display": { "icon": "◆", "brief": "MAC" },
      "window_mode": "floating"
    },
    {
      "id": "omarchy",
      "name": "原生",
      "description": "Omarchy 原生快捷键，不做任何覆盖，适合学习与对照",
      "bindings_count": 0,
      "display": { "icon": "⊡", "brief": "OMA" },
      "window_mode": "tiled"
    }
  ];
}

var DEFAULT_POLICIES = [
  {
    "id": "tiled",
    "name": "平铺",
    "english": "Tiled",
    "icon": "◫",
    "desc": "新常规窗口自动平铺分屏"
  },
  {
    "id": "scrolling",
    "name": "滚动",
    "english": "Scrolling",
    "icon": "▥",
    "desc": "新常规窗口横向滚动排列"
  },
  {
    "id": "floating",
    "name": "浮动",
    "english": "Floating",
    "icon": "❐",
    "desc": "新常规窗口居中自由浮动"
  },
  {
    "id": "follow-profile",
    "name": "跟随模式",
    "english": "Follow",
    "icon": "⇄",
    "desc": "随快捷键模式决定窗口模式"
  }
];

function windowPolicies() {
  return DEFAULT_POLICIES;
}

function normalizePolicy(id) {
  var key = String(id || "").toLowerCase().trim();
  if (key === "follow" || key === "follow_profile" || key === "follow-profile") return "follow-profile";
  if (key === "float" || key === "floating") return "floating";
  if (key === "scroll" || key === "scrolling") return "scrolling";
  if (key === "tile" || key === "tiled") return "tiled";
  return "follow-profile";
}

function resolvePolicyName(id, lang) {
  var key = normalizePolicy(id);
  var isEn = (lang === "en");
  for (var i = 0; i < DEFAULT_POLICIES.length; i++) {
    if (DEFAULT_POLICIES[i].id === key) {
      return (isEn && DEFAULT_POLICIES[i].english) ? DEFAULT_POLICIES[i].english : DEFAULT_POLICIES[i].name;
    }
  }
  return (isEn ? "Tiled" : "平铺");
}

function resolvePolicyIcon(id) {
  var key = normalizePolicy(id);
  for (var i = 0; i < DEFAULT_POLICIES.length; i++) {
    if (DEFAULT_POLICIES[i].id === key) return DEFAULT_POLICIES[i].icon;
  }
  return "◫";
}

function effWindowModeLabel(mode, lang) {
  var isEn = (lang === "en");
  if (mode === "floating") return (isEn ? "Floating" : "浮动");
  if (mode === "scrolling") return (isEn ? "Scrolling" : "滚动");
  return (isEn ? "Tiled" : "平铺");
}

// 模式自带的 window_mode（跟随模式时生效）。优先读取传入的 profiles（来自 omni-profile list --json），
// 若调用方传入空数组则读取 fallbackProfiles() 声明的 window_mode，其余未知情况默认平铺。
function effectiveWindowMode(currentMode, profiles) {
  var key = String(currentMode || "").toLowerCase().trim();
  var list = (profiles && profiles.length > 0) ? profiles : fallbackProfiles();
  for (var i = 0; i < list.length; i++) {
    if (list[i] && list[i].id === key) {
      var wm = list[i].window_mode;
      if (wm === "floating" || wm === "tiled" || wm === "scrolling") return wm;
    }
  }
  return "tiled";
}

// 全局窗口策略：跟随模式时由模式自带的 window_mode 决定；平铺/浮动/滚动时全局覆盖。
function computeEffectiveMode(policy, currentMode, profiles) {
  var p = normalizePolicy(policy);
  if (p === "follow-profile") return effectiveWindowMode(currentMode, profiles);
  if (p === "floating") return "floating";
  if (p === "scrolling") return "scrolling";
  return "tiled";
}

var DEFAULT_FLOATING_SIZES = [
  { "id": "native",      "name": "原生默认",   "english": "Native Default", "ratio": "64%×68%",    "icon": "⊡" },
  { "id": "golden",      "name": "边长黄金比", "english": "Golden Ratio",   "ratio": "0.618×0.70", "icon": "◫" },
  { "id": "silver",      "name": "白银甜点比", "english": "Silver Ratio",   "ratio": "0.70×0.78",  "icon": "❐" },
  { "id": "area-golden", "name": "面积黄金比", "english": "Area Golden",    "ratio": "0.75×0.82",  "icon": "□" }
];

function floatingSizePresets() {
  return DEFAULT_FLOATING_SIZES;
}

function normalizeFloatingSize(id) {
  var key = String(id || "").toLowerCase().trim();
  if (key === "golden" || key === "0.618") return "golden";
  if (key === "silver" || key === "0.70") return "silver";
  if (key === "area-golden" || key === "area_golden" || key === "0.75") return "area-golden";
  return "native";
}

function resolveFloatingSizeName(id, lang) {
  var key = normalizeFloatingSize(id);
  var isEn = (lang === "en");
  for (var i = 0; i < DEFAULT_FLOATING_SIZES.length; i++) {
    if (DEFAULT_FLOATING_SIZES[i].id === key) {
      return (isEn && DEFAULT_FLOATING_SIZES[i].english) ? DEFAULT_FLOATING_SIZES[i].english : DEFAULT_FLOATING_SIZES[i].name;
    }
  }
  return isEn ? "Native Default" : "原生默认";
}

function resolveFloatingSizeRatio(id) {
  var key = normalizeFloatingSize(id);
  for (var i = 0; i < DEFAULT_FLOATING_SIZES.length; i++) {
    if (DEFAULT_FLOATING_SIZES[i].id === key) return DEFAULT_FLOATING_SIZES[i].ratio;
  }
  return "64%×68%";
}
