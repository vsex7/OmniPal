"""Static schema, profile, snap-layout, and plugin shared-asset consistency validators."""

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.omnipal.profiles import (
    FORWARD_ACTION,
    LUA_DISPATCHERS,
    combo_key,
    find_protected_violations,
    load_protected_combos,
    parse_forward,
)

_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

SHARED_PLUGIN_FILES: Tuple[str, ...] = (
    "I18n.js",
    "Icons.js",
    "OmniCli.qml",
    "OmniTheme.qml",
    "OverlayWindow.qml",
    "Safety.js",
    "Takeovers.js",
    "qmldir",
)


def validate_protected_bindings(root_dir, profile_files) -> bool:
    """Validates that no profile file overrides protected system combos."""
    try:
        combos = load_protected_combos(root_dir)
    except FileNotFoundError:
        print("❌ Missing schema/protected_bindings.json (system-critical combos)", file=sys.stderr)
        return False
    except Exception as e:
        print(f"❌ Invalid protected_bindings.json: {e}", file=sys.stderr)
        return False
    profiles = {}
    for p_file in profile_files:
        try:
            profiles[Path(p_file).name] = json.loads(Path(p_file).read_text(encoding="utf-8"))
        except Exception:
            continue
    ok = True
    for p_name, mod, key, reason in find_protected_violations(root_dir, profiles):
        print(
            f"❌ [{p_name}] {mod} {key} is a protected system "
            f"entry ({reason}); profiles must not override it",
            file=sys.stderr,
        )
        ok = False
    if ok:
        print(f"✅ Protected system entries ({len(combos)}) not overridden by any profile")
    return ok


def validate_fixed_bindings(root_dir: Path, valid_action_ids: dict, profile_files) -> bool:
    """Validates schema/fixed_bindings.json and ensures no profile overrides fixed entry points."""
    fixed_file = Path(root_dir) / "schema" / "fixed_bindings.json"
    if not fixed_file.exists():
        print("❌ Missing schema/fixed_bindings.json (fixed OmniPal entry points)", file=sys.stderr)
        return False
    try:
        fixed = json.loads(fixed_file.read_text(encoding="utf-8")).get("bindings", [])
    except Exception as e:
        print(f"❌ Invalid fixed_bindings.json: {e}", file=sys.stderr)
        return False
    ok = True
    combos: Dict[str, str] = {}
    for b in fixed:
        if not isinstance(b, dict):
            print("❌ fixed_bindings.json contains a non-object entry", file=sys.stderr)
            ok = False
            continue
        if b.get("action") not in valid_action_ids:
            print(f"❌ fixed binding uses unknown action {b.get('action')!r}", file=sys.stderr)
            ok = False
        combos[combo_key(b.get("mod", ""), b.get("key", ""))] = b.get("action", "")
    for p_file in profile_files:
        try:
            prof = json.loads(Path(p_file).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(prof, dict):
            continue
        for b in prof.get("bindings", []):
            if not isinstance(b, dict):
                continue
            ck = combo_key(b.get("mod", ""), b.get("key", ""))
            if ck in combos and b.get("action") != combos[ck]:
                print(
                    f"❌ [{Path(p_file).name}] {b.get('mod')} {b.get('key')} is a fixed OmniPal entry "
                    f"({combos[ck]}); profiles may not rebind it to {b.get('action')!r}",
                    file=sys.stderr,
                )
                ok = False
    if ok:
        print(f"✅ Fixed entry points ({len(fixed)}) not overridden by any profile")
    return ok


def validate_profile_file(p_file: Path, valid_action_ids: dict) -> bool:
    """Validates a profile JSON file against actions schema, runtime dispatchers, and combo uniqueness."""
    p_file = Path(p_file)
    try:
        with open(p_file, "r", encoding="utf-8") as f:
            p_data = json.load(f)
    except Exception as e:
        print(f"❌ Error in {p_file.name}: JSON parse failure: {e}", file=sys.stderr)
        return False

    if not isinstance(p_data, dict):
        print(f"  ❌ [{p_file.name}] Root must be a JSON object", file=sys.stderr)
        return False

    p_id = p_data.get("id")
    if not isinstance(p_id, str) or not _PROFILE_ID_RE.match(p_id):
        print(f"  ❌ [{p_file.name}] Invalid or missing 'id': {p_id!r}", file=sys.stderr)
        return False

    p_name = p_data.get("name", p_id)
    for field in ("name", "description"):
        if field in p_data and not isinstance(p_data[field], str):
            print(f"  ❌ [{p_file.name}] '{field}' must be a string", file=sys.stderr)
            return False

    if "window_mode" in p_data and p_data["window_mode"] not in ("tiled", "floating", "scrolling"):
        print(
            f"  ❌ [{p_file.name}] Invalid 'window_mode': {p_data['window_mode']!r}",
            file=sys.stderr,
        )
        return False

    bindings = p_data.get("bindings", [])
    if not isinstance(bindings, list):
        print(f"  ❌ [{p_file.name}] 'bindings' must be a list", file=sys.stderr)
        return False

    print(f"🔍 Validating profile: {p_name} ({p_file.name}) [{len(bindings)} bindings]...")

    seen_keys = set()
    file_passed = True
    for i, b in enumerate(bindings):
        if not isinstance(b, dict):
            print(f"  ❌ [{p_file.name} #binding {i + 1}] Binding must be an object", file=sys.stderr)
            file_passed = False
            continue
        action = b.get("action")
        mod = b.get("mod", "")
        key = b.get("key", "")

        if not isinstance(action, str) or not action or action not in valid_action_ids:
            print(f"  ❌ [{p_file.name} #binding {i + 1}] Invalid action ID: '{action}'", file=sys.stderr)
            file_passed = False
        else:
            meta = valid_action_ids.get(action)
            if isinstance(meta, dict):
                if meta.get("display_only") is True:
                    print(
                        f"  ❌ [{p_file.name} #binding {i + 1}] Action '{action}' is display_only and cannot be bound",
                        file=sys.stderr,
                    )
                    file_passed = False
                else:
                    disp = meta.get("dispatcher")
                    if disp and disp not in ("exec", "__lua") and action not in LUA_DISPATCHERS:
                        print(
                            f"  ❌ [{p_file.name} #binding {i + 1}] Action '{action}' (dispatcher '{disp}') has no LUA_DISPATCHERS mapping",
                            file=sys.stderr,
                        )
                        file_passed = False

        if not isinstance(mod, str) or not isinstance(key, str):
            print(f"  ❌ [{p_file.name} #binding {i + 1}] 'mod'/'key' must be strings", file=sys.stderr)
            file_passed = False
            continue

        if "name" in b and not isinstance(b["name"], str):
            print(f"  ❌ [{p_file.name} #binding {i + 1}] 'name' must be a string", file=sys.stderr)
            file_passed = False

        if "arg" in b and not isinstance(b["arg"], str):
            print(f"  ❌ [{p_file.name} #binding {i + 1}] 'arg' must be a string", file=sys.stderr)
            file_passed = False

        if action == FORWARD_ACTION:
            fwd = b.get("forward")
            if not isinstance(fwd, str) or not fwd.strip():
                print(
                    f"  ❌ [{p_file.name} #binding {i + 1}] forward_shortcut requires a non-empty 'forward' string",
                    file=sys.stderr,
                )
                file_passed = False
            else:
                try:
                    parse_forward(fwd)
                except ValueError as e:
                    print(
                        f"  ❌ [{p_file.name} #binding {i + 1}] Invalid 'forward' spec {fwd!r}: {e}",
                        file=sys.stderr,
                    )
                    file_passed = False
            if "when_apps" in b:
                wa = b["when_apps"]
                if not isinstance(wa, list) or not wa or not all(isinstance(x, str) and x.strip() for x in wa):
                    print(
                        f"  ❌ [{p_file.name} #binding {i + 1}] 'when_apps' must be a non-empty list of strings",
                        file=sys.stderr,
                    )
                    file_passed = False
            if "fallback_action" in b:
                fb = b["fallback_action"]
                fb_meta = valid_action_ids.get(fb) if isinstance(fb, str) else None
                if not isinstance(fb, str) or not fb or fb not in valid_action_ids or fb == FORWARD_ACTION:
                    print(
                        f"  ❌ [{p_file.name} #binding {i + 1}] Invalid 'fallback_action': {fb!r}",
                        file=sys.stderr,
                    )
                    file_passed = False
                elif isinstance(fb_meta, dict) and fb_meta.get("display_only") is True:
                    print(
                        f"  ❌ [{p_file.name} #binding {i + 1}] 'fallback_action' '{fb}' is display_only",
                        file=sys.stderr,
                    )
                    file_passed = False
                elif isinstance(fb_meta, dict):
                    fb_disp = fb_meta.get("dispatcher")
                    if fb_disp and fb_disp not in ("exec", "__lua") and fb not in LUA_DISPATCHERS:
                        print(
                            f"  ❌ [{p_file.name} #binding {i + 1}] 'fallback_action' '{fb}' has no LUA_DISPATCHERS mapping",
                            file=sys.stderr,
                        )
                        file_passed = False

        mod = mod.strip()
        key = key.strip()
        if not key:
            print(f"  ❌ [{p_file.name} #binding {i + 1}] Missing key definition", file=sys.stderr)
            file_passed = False

        ck = combo_key(mod, key)
        if ck in seen_keys:
            print(
                f"  ❌ [{p_file.name} #binding {i + 1}] Duplicate key combination: '{ck}'",
                file=sys.stderr,
            )
            file_passed = False
        seen_keys.add(ck)

    display = p_data.get("display")
    if display is not None:
        if not isinstance(display, dict):
            print(f"  ❌ [{p_file.name}] 'display' must be an object", file=sys.stderr)
            file_passed = False
        else:
            if "icon" in display and not isinstance(display["icon"], str):
                print(f"  ❌ [{p_file.name}] 'display.icon' must be a string", file=sys.stderr)
                file_passed = False
            if "brief" in display and (not isinstance(display["brief"], str) or len(display["brief"]) > 8):
                print(f"  ❌ [{p_file.name}] 'display.brief' must be a string (<= 8 chars)", file=sys.stderr)
                file_passed = False
            if "color" in display:
                color = display["color"]
                if not isinstance(color, str) or not color.startswith("#") or len(color) not in (4, 7, 9):
                    print(f"  ❌ [{p_file.name}] 'display.color' must be a valid hex color string", file=sys.stderr)
                    file_passed = False

    return file_passed


def _is_ratio(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_rect(entry: dict) -> Optional[str]:
    """Validates fractional screen geometry fields of a zone/slot."""
    for field in ("xr", "yr", "wr", "hr"):
        v = entry.get(field)
        if not _is_ratio(v) or not (0.0 <= v <= 1.0):
            return f"'{field}' must be a number within [0.0, 1.0], got {v!r}"
    if entry["xr"] + entry["wr"] > 1.01:
        return f"xr+wr = {entry['xr'] + entry['wr']:.3f} exceeds 1.01"
    if entry["yr"] + entry["hr"] > 1.01:
        return f"yr+hr = {entry['yr'] + entry['hr']:.3f} exceeds 1.01"
    return None


def validate_snap_layouts(project_root: Path) -> bool:
    """Validates schema/snap_layouts.json including zone/slot geometry correspondence."""
    project_root = Path(project_root)
    snap_file = project_root / "schema" / "snap_layouts.json"
    print(f"\n📐 Validating snap layouts catalog: {snap_file.name}...")

    if not snap_file.exists():
        print(f"  ❌ Error: Snap layouts schema not found: {snap_file}", file=sys.stderr)
        return False

    try:
        with open(snap_file, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"  ❌ Error in {snap_file.name}: JSON parse failure: {e}", file=sys.stderr)
        return False

    if not isinstance(data, dict):
        print(f"  ❌ [{snap_file.name}] Root must be a JSON object", file=sys.stderr)
        return False

    file_passed = True
    zones = data.get("zones")
    if not isinstance(zones, dict) or not zones:
        print("  ❌ 'zones' must be a non-empty object", file=sys.stderr)
        file_passed = False
        zones = {}

    for zid, zone in zones.items():
        ctx = f"zone '{zid}'"
        if not isinstance(zone, dict):
            print(f"  ❌ [{ctx}] must be an object", file=sys.stderr)
            file_passed = False
            continue
        rect_err = _check_rect(zone)
        if rect_err:
            print(f"  ❌ [{ctx}] {rect_err}", file=sys.stderr)
            file_passed = False
        for field in ("icon", "label"):
            v = zone.get(field)
            if not isinstance(v, str) or not v.strip():
                print(f"  ❌ [{ctx}] '{field}' must be a non-empty string", file=sys.stderr)
                file_passed = False

    templates = data.get("templates")
    if not isinstance(templates, list) or not templates:
        print("  ❌ 'templates' must be a non-empty array", file=sys.stderr)
        file_passed = False
        templates = []

    def _validate_slots(slots: Any, owner_ctx: str) -> Tuple[bool, int]:
        ok = True
        count = 0
        if not isinstance(slots, list) or not slots:
            print(f"  ❌ [{owner_ctx}] 'slots' must be a non-empty array", file=sys.stderr)
            return False, 0

        seen_slot_ids = set()
        for j, slot in enumerate(slots):
            sctx = f"{owner_ctx} slot #{j + 1}"
            count += 1
            if not isinstance(slot, dict):
                print(f"  ❌ [{sctx}] must be an object", file=sys.stderr)
                ok = False
                continue
            sid = slot.get("id")
            if not isinstance(sid, str) or not sid.strip():
                print(f"  ❌ [{sctx}] 'id' must be a non-empty string", file=sys.stderr)
                ok = False
                sid = ""
            elif sid in seen_slot_ids:
                print(f"  ❌ [{sctx}] Duplicate slot id within template: {sid!r}", file=sys.stderr)
                ok = False
            else:
                seen_slot_ids.add(sid)
            slabel = slot.get("label")
            if not isinstance(slabel, str) or not slabel.strip():
                print(f"  ❌ [{sctx}] 'label' must be a non-empty string", file=sys.stderr)
                ok = False
            rect_err = _check_rect(slot)
            if rect_err:
                print(f"  ❌ [{sctx}] {rect_err}", file=sys.stderr)
                ok = False
            elif sid and zones:
                if sid not in zones:
                    print(f"  ❌ [{sctx}] slot id {sid!r} does not exist in 'zones'", file=sys.stderr)
                    ok = False
                elif isinstance(zones[sid], dict) and _check_rect(zones[sid]) is None:
                    z = zones[sid]
                    for field in ("xr", "yr", "wr", "hr"):
                        if abs(float(slot[field]) - float(z[field])) > 1e-6:
                            print(
                                f"  ❌ [{sctx}] slot {sid!r} {field}={slot[field]} differs from zone {z[field]}",
                                file=sys.stderr,
                            )
                            ok = False
            if "hit" in slot:
                hit_obj = slot.get("hit")
                if not isinstance(hit_obj, dict):
                    print(f"  ❌ [{sctx}] 'hit' must be an object", file=sys.stderr)
                    ok = False
                else:
                    hit_err = _check_rect(hit_obj)
                    if hit_err:
                        print(f"  ❌ [{sctx}] hit {hit_err}", file=sys.stderr)
                        ok = False
            if "companions" in slot:
                companions = slot.get("companions")
                if not isinstance(companions, list) or not companions:
                    print(f"  ❌ [{sctx}] 'companions' must be a non-empty array", file=sys.stderr)
                    ok = False
                else:
                    for cid in companions:
                        if not isinstance(cid, str) or not cid.strip():
                            print(f"  ❌ [{sctx}] companion id must be a non-empty string", file=sys.stderr)
                            ok = False
                        elif zones and cid not in zones:
                            print(f"  ❌ [{sctx}] companion id {cid!r} does not exist in 'zones'", file=sys.stderr)
                            ok = False
        return ok, count

    seen_tpl_ids = set()
    seen_tpl_keys = set()
    slot_count = 0
    for i, tpl in enumerate(templates):
        ctx = f"template #{i + 1}"
        if not isinstance(tpl, dict):
            print(f"  ❌ [{ctx}] must be an object", file=sys.stderr)
            file_passed = False
            continue

        tid = tpl.get("id")
        if tid is None or (isinstance(tid, str) and not tid.strip()):
            print(f"  ❌ [{ctx}] Missing or empty 'id'", file=sys.stderr)
            file_passed = False
        elif tid in seen_tpl_ids:
            print(f"  ❌ [{ctx}] Duplicate template id: {tid!r}", file=sys.stderr)
            file_passed = False
        else:
            seen_tpl_ids.add(tid)

        tkey = tpl.get("key")
        if not isinstance(tkey, str) or not tkey.strip():
            print(f"  ❌ [{ctx}] 'key' must be a non-empty string", file=sys.stderr)
            file_passed = False
        elif tkey in seen_tpl_keys:
            print(f"  ❌ [{ctx}] Duplicate template key: {tkey!r}", file=sys.stderr)
            file_passed = False
        else:
            seen_tpl_keys.add(tkey)

        for field in ("title", "hint"):
            v = tpl.get(field)
            if not isinstance(v, str) or not v.strip():
                print(f"  ❌ [{ctx}] '{field}' must be a non-empty string", file=sys.stderr)
                file_passed = False

        slots_ok, tpl_slots_count = _validate_slots(tpl.get("slots"), ctx)
        slot_count += tpl_slots_count
        if not slots_ok:
            file_passed = False

    if file_passed:
        print(f"  ✅ {len(zones)} zones, {len(templates)} templates ({slot_count} slots) validated cleanly")
    else:
        print(f"  💥 Snap layouts validation failed for {snap_file.name}", file=sys.stderr)
    return file_passed


def check_plugin_shared_files(project_root: Path) -> Tuple[List[str], List[str]]:
    """Checks plugins/omni.* for forbidden symlinks and shared-file byte drift vs plugins/shared/."""
    shared_dir = Path(project_root) / "plugins" / "shared"
    symlink_bad: List[str] = []
    sync_bad: List[str] = []
    for p_dir in sorted((Path(project_root) / "plugins").glob("omni.*")):
        if not p_dir.is_dir():
            continue
        for entry in sorted(p_dir.rglob("*")):
            if entry.is_symlink():
                symlink_bad.append(f"{p_dir.name}/{entry.relative_to(p_dir)}")
        if shared_dir.is_dir():
            for name in SHARED_PLUGIN_FILES:
                src = shared_dir / name
                if not src.is_file():
                    continue
                dst = p_dir / name
                if not dst.exists() or dst.is_symlink():
                    sync_bad.append(f"{p_dir.name}/{name}")
                else:
                    try:
                        if dst.read_bytes() != src.read_bytes():
                            sync_bad.append(f"{p_dir.name}/{name}")
                    except OSError:
                        sync_bad.append(f"{p_dir.name}/{name}")
    return symlink_bad, sync_bad


def validate_repo_consistency(project_root: Path, user_profiles_dir: Optional[Path] = None) -> bool:
    """In-engine consistency validation used by `doctor()` without reverse-importing scripts/."""
    from engine.omnipal.version import __version__ as engine_version

    project_root = Path(project_root)
    schema_file = project_root / "schema" / "actions.json"
    profiles_dir = project_root / "profiles"
    if not schema_file.exists() or not profiles_dir.exists():
        return False
    try:
        schema_data = json.loads(schema_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False

    valid_action_ids = {a["id"]: a for a in schema_data.get("actions", []) if isinstance(a, dict) and "id" in a}
    profile_files = sorted(profiles_dir.glob("*.json"))
    if not profile_files:
        return False

    ok = True
    for pf in profile_files:
        if not validate_profile_file(pf, valid_action_ids):
            ok = False
    if not validate_fixed_bindings(project_root, valid_action_ids, profile_files):
        ok = False
    if not validate_protected_bindings(project_root, profile_files):
        ok = False

    if user_profiles_dir and Path(user_profiles_dir).is_dir():
        u_files = sorted(Path(user_profiles_dir).glob("*.json"))
        if u_files:
            for uf in u_files:
                if not validate_profile_file(uf, valid_action_ids):
                    ok = False
            if not validate_fixed_bindings(project_root, valid_action_ids, u_files):
                ok = False
            if not validate_protected_bindings(project_root, u_files):
                ok = False

    if not validate_snap_layouts(project_root):
        ok = False

    plugins_dir = project_root / "plugins"
    if plugins_dir.exists():
        for p_dir in sorted(p for p in plugins_dir.iterdir() if p.is_dir() and p.name != "shared"):
            mf = p_dir / "manifest.json"
            if not mf.exists():
                ok = False
                continue
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                ok = False
                continue
            if m.get("schemaVersion") != 1 or m.get("version") != engine_version:
                ok = False
            for rf in ("id", "name", "version", "kinds", "entryPoints", "minOmarchy"):
                if rf not in m:
                    ok = False
            eps = m.get("entryPoints")
            if not isinstance(eps, dict) or not eps:
                ok = False
            else:
                for ep_rel in eps.values():
                    if not (p_dir / ep_rel).exists():
                        ok = False

    return ok
