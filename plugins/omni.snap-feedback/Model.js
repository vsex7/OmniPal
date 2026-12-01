.pragma library

// OmniPal 窗口贴靠与 Snap Layouts 布局模型 (Model.js)
// 遵循 AGENTS.md 单一事实源规范：从 schema/snap_layouts.json 动态载入，零硬编码副本

var ZONES = {};
var TEMPLATES = [];

function loadSchemaJson(rawJson) {
  if (!rawJson) return;
  try {
    var d = typeof rawJson === "string" ? JSON.parse(rawJson) : rawJson;
    if (d.zones) ZONES = d.zones;
    if (d.templates && Array.isArray(d.templates)) TEMPLATES = d.templates;
  } catch (e) {}
}

function hitRect(slot) {
  if (slot && slot.hit && typeof slot.hit === "object") {
    return slot.hit;
  }
  return {
    xr: slot ? slot.xr : 0,
    yr: slot ? slot.yr : 0,
    wr: slot ? slot.wr : 1,
    hr: slot ? slot.hr : 1
  };
}

function slotById(templates, zoneId) {
  if (!zoneId || !Array.isArray(templates)) return null;
  for (var i = 0; i < templates.length; i++) {
    var tpl = templates[i];
    if (!tpl || !Array.isArray(tpl.slots)) continue;
    for (var j = 0; j < tpl.slots.length; j++) {
      var s = tpl.slots[j];
      if (s && s.id === zoneId) {
        return { template: tpl, templateIndex: i, slot: s, slotIndex: j };
      }
    }
  }
  return null;
}

function companionZones(templates, activeZoneId, focusedTemplateIndex) {
  if (!activeZoneId || !Array.isArray(templates)) return [];
  var tpl = null;
  var slot = null;
  if (typeof focusedTemplateIndex === "number" && focusedTemplateIndex >= 0 && focusedTemplateIndex < templates.length) {
    tpl = templates[focusedTemplateIndex];
    if (tpl && Array.isArray(tpl.slots)) {
      for (var i = 0; i < tpl.slots.length; i++) {
        if (tpl.slots[i] && tpl.slots[i].id === activeZoneId) {
          slot = tpl.slots[i];
          break;
        }
      }
    }
  }
  if (!slot) {
    var found = slotById(templates, activeZoneId);
    if (!found) return [];
    tpl = found.template;
    slot = found.slot;
  }
  if (slot && Array.isArray(slot.companions) && slot.companions.length > 0) {
    var explicit = [];
    for (var ci = 0; ci < slot.companions.length; ci++) {
      var cid = slot.companions[ci];
      if (cid && cid !== activeZoneId) explicit.push({ id: cid });
    }
    return explicit;
  }
  var out = [];
  if (tpl && Array.isArray(tpl.slots)) {
    for (var si = 0; si < tpl.slots.length; si++) {
      var sib = tpl.slots[si];
      if (sib && sib.id && sib.id !== activeZoneId) out.push({ id: sib.id });
    }
  }
  return out;
}

/**
 * 根据屏幕和避让距离计算指定区域的高亮几何盒；未知区域返回显式降级提示盒。
 */
function calculateBox(zone, screenWidth, screenHeight, gap, reserved, lang) {
  var g = typeof gap === "number" ? gap : 10;
  var res = (reserved && typeof reserved === "object") ? reserved : { top: 34, bottom: 0, left: 0, right: 0 };
  var resTop = typeof res.top === "number" ? res.top : 0;
  var resBottom = typeof res.bottom === "number" ? res.bottom : 0;
  var resLeft = typeof res.left === "number" ? res.left : 0;
  var resRight = typeof res.right === "number" ? res.right : 0;

  var sw = Math.max(200, typeof screenWidth === "number" ? screenWidth : 1920);
  var sh = Math.max(200, typeof screenHeight === "number" ? screenHeight : 1080);

  if (!zone || !ZONES[zone]) {
    var prefix = (lang === "en") ? "Unknown zone: " : "未知区域: ";
    var dw = Math.min(360, Math.max(200, Math.round(sw * 0.25)));
    var dh = Math.min(140, Math.max(80, Math.round(sh * 0.14)));
    return {
      x: Math.round((sw - dw) / 2),
      y: Math.round((sh - dh) / 2),
      width: dw,
      height: dh,
      dim: "",
      icon: "",
      label: prefix + String(zone || ""),
      unknown: true
    };
  }

  var z = ZONES[zone];
  var usableW = sw - resLeft - resRight - g * 2;
  var usableH = sh - resTop - resBottom - g * 2;

  var isLeftEdge = (z.xr === 0.0);
  var isRightEdge = (z.xr + z.wr >= 0.99);
  var isTopEdge = (z.yr === 0.0);
  var isBottomEdge = (z.yr + z.hr >= 0.99);

  var tw = Math.floor(usableW * z.wr) - Math.floor(g * (1 - (isRightEdge && isLeftEdge ? 1 : 0)) / 2);
  var th = Math.floor(usableH * z.hr) - Math.floor(g * (1 - (isTopEdge && isBottomEdge ? 1 : 0)) / 2);
  var tx = resLeft + g + Math.floor(usableW * z.xr) + Math.floor(g * (isLeftEdge ? 0 : 0.5));
  var ty = resTop + g + Math.floor(usableH * z.yr) + Math.floor(g * (isTopEdge ? 0 : 0.5));

  var finalW = Math.max(40, tw);
  var finalH = Math.max(40, th);

  return {
    x: tx,
    y: ty,
    width: finalW,
    height: finalH,
    dim: finalW + " × " + finalH + " px",
    icon: z.icon || "",
    label: z.label || zone,
    unknown: false
  };
}
