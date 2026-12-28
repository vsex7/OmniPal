.pragma library
// OmniPal icon set: monochrome Nerd Font glyphs (JetBrainsMono Nerd Font is
// Omarchy's Style.font.family), rendered in foreground/accent only, never emoji.
// Mode identity in the UI = glyph + name, never colour. Profile JSON
// display.icon / display.color stay in the schema for compatibility but are
// not rendered.
// Single source: plugins/shared/Icons.js (symlinked into each plugin as ../shared/Icons.js).

var glyph = {
  windows: "󰖳",
  mac: "󰀵",
  omarchy: "󰕰",
  custom: "󰌌",
  cheat: "󰌌",
  settings: "󰒓",
  snap: "󰯌",
  overview: "󰕮",
  cycle: "󰓦",
  restore: "󰦛",
  doctor: "󰓷",
  close: "󰅖",
  save: "󰆓",
  search: "󰍉",
  browser: "󰖟",
  folder: "󰉋",
  terminal: "󰆍",
  music: "󰝚",
  chat: "󰍡",
  image: "󰋩",
  window: "󰖶",
  focus: "󰓾",
  plus: "󰐕",
  check: "󰄬",
  rules: "󰘔",
  magnet: "󰌢",
  layout: "󰕰",
  cascade: "󰓩",
  warning: "󰀦",
  busy: "󰔟",
  pause: "󰏤",
  history: "󰋚",
  compass: "󰆋",
  trash: "󰩺",
  code: "󰅩",
  dot: "󰝥",
  keyboard: "󰌌",
  book: "󰂺",
  guide: "󰂺",
  dock: "󱂩",
  bar: "󰈈",
}

function mode(id) {
  var k = String(id || "").toLowerCase()
  if (k === "windows" || k === "mac" || k === "omarchy") return glyph[k]
  return glyph.custom
}

function appForClass(cls) {
  var c = String(cls || "").toLowerCase()
  if (!c) return glyph.window
  if (/chrome|firefox|chromium|zen|edge|brave/.test(c)) return glyph.browser
  if (/thunar|nautilus|dolphin|file/.test(c)) return glyph.folder
  if (/alacritty|kitty|foot|ghostty|terminal|wezterm/.test(c)) return glyph.terminal
  if (/code|cursor|zed|nvim/.test(c)) return glyph.code
  if (/settings|control|pavucontrol/.test(c)) return glyph.settings
  if (/spotify|music|sound|vlc|mpv|video|media|monologue|omacut/.test(c)) return glyph.music
  if (/discord|telegram|wechat|slack|qq|signal/.test(c)) return glyph.chat
  if (/image|gimp|photo|krita/.test(c)) return glyph.image
  if (/steam|game/.test(c)) return glyph.focus
  return glyph.window
}
