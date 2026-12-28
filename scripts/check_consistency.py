#!/usr/bin/env python3
"""
OmniPal Consistency Checker
Validates that profiles adhere strictly to schema/actions.json,
ensures no duplicate/protected/fixed keybindings collide, validates snap_layouts,
checks plugin manifests/versions, and verifies shared plugin assets without symlinks.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

# Protected-combos and profile rules live in the engine (engine/omnipal/profiles.py)
# so the consistency checker, `omni-profile import`, engine.doctor() and the engine's
# switch-time filter all share one copy (scripts -> engine is forward deps).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
from engine.omnipal.profiles import combo_key as _combo_key
from engine.omnipal.profiles import find_protected_violations
from engine.omnipal.validation import validate_fixed_bindings as _validate_fixed_bindings
from engine.omnipal.validation import validate_profile_file as _validate_profile_file
from engine.omnipal.validation import validate_protected_bindings as _validate_protected_bindings
from engine.omnipal.validation import validate_snap_layouts as _validate_snap_layouts


def _validate_version_consistency(project_root: Path) -> bool:
    """All plugin manifest.json versions must equal the engine __version__."""
    engine_version = None
    for candidate in (project_root / "engine" / "omnipal" / "version.py",
                      project_root / "engine" / "engine.py"):
        if candidate.exists():
            m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']',
                          candidate.read_text(encoding="utf-8"), re.MULTILINE)
            if m:
                engine_version = m.group(1)
                break
    if not engine_version:
        print("❌ __version__ not found in engine/omnipal/version.py "
              "nor engine/engine.py", file=sys.stderr)
        return False
    print(f"\n🔖 Engine version: {engine_version}")

    ok = True
    plugins_dir = project_root / "plugins"
    for p_dir in sorted(p for p in plugins_dir.glob("omni.*") if p.is_dir()):
        manifest_file = p_dir / "manifest.json"
        if not manifest_file.exists():
            continue
        try:
            with open(manifest_file, "r", encoding="utf-8") as f:
                manifest_version = json.load(f).get("version")
        except Exception as e:
            print(f"  ❌ [{p_dir.name}] cannot read manifest version: {e}",
                  file=sys.stderr)
            ok = False
            continue
        if manifest_version != engine_version:
            print(f"  ❌ [{p_dir.name}] manifest version '{manifest_version}' "
                  f"!= engine version '{engine_version}'", file=sys.stderr)
            ok = False
        else:
            print(f"  ✅ [{p_dir.name}] version {manifest_version} matches engine")
    return ok


def _shared_asset_files(project_root: Path) -> List[Path]:
    """Lists regular shared asset files in plugins/shared/."""
    shared_dir = project_root / "plugins" / "shared"
    if not shared_dir.is_dir():
        return []
    return [
        p for p in sorted(shared_dir.iterdir())
        if p.is_file() and not p.is_symlink()
    ]


def sync_shared_files(project_root: Path) -> int:
    """Copies plugins/shared/* into every plugins/omni.* as regular files."""
    shared_files = _shared_asset_files(project_root)
    if not shared_files:
        print("❌ plugins/shared/ has no shared files to sync", file=sys.stderr)
        return 0
    plugins_dir = project_root / "plugins"
    synced = 0
    for p_dir in sorted(plugins_dir.glob("omni.*")):
        if not p_dir.is_dir() or p_dir.is_symlink():
            continue
        for sf in shared_files:
            dst = p_dir / sf.name
            data = sf.read_bytes()
            if dst.is_symlink():
                dst.unlink()
            if not dst.exists() or dst.read_bytes() != data:
                dst.write_bytes(data)
                synced += 1
    return synced


def _validate_plugin_shared_files(project_root: Path) -> bool:
    """Ensures plugins/omni.* contain zero symlinks and byte-identical copies of plugins/shared/*."""
    plugins_dir = project_root / "plugins"
    shared_files = _shared_asset_files(project_root)
    if not shared_files:
        print("❌ plugins/shared/ missing or contains no shared assets", file=sys.stderr)
        return False

    shared_bytes: Dict[str, bytes] = {sf.name: sf.read_bytes() for sf in shared_files}
    print(f"\n📦 Validating plugin symlinks & shared files ({len(shared_bytes)} assets)...")
    ok = True
    for p_dir in sorted(plugins_dir.glob("omni.*")):
        if p_dir.is_symlink():
            print(f"  ❌ [{p_dir.name}] Plugin directory must not be a symlink", file=sys.stderr)
            ok = False
            continue
        if not p_dir.is_dir():
            continue

        for entry in sorted(p_dir.rglob("*")):
            if ".git" in entry.parts:
                continue
            if entry.is_symlink():
                print(
                    f"  ❌ [{p_dir.name}] Symlink forbidden inside plugin folder: {entry.relative_to(project_root)}",
                    file=sys.stderr,
                )
                ok = False

        for name, expected in shared_bytes.items():
            target = p_dir / name
            if target.is_symlink():
                continue
            if not target.exists() or not target.is_file():
                print(
                    f"  ❌ [{p_dir.name}] Missing shared file '{name}' (run scripts/check_consistency.py --sync-shared)",
                    file=sys.stderr,
                )
                ok = False
            elif target.read_bytes() != expected:
                print(
                    f"  ❌ [{p_dir.name}] Shared file '{name}' differs from plugins/shared/{name} "
                    f"(run scripts/check_consistency.py --sync-shared)",
                    file=sys.stderr,
                )
                ok = False

    if ok:
        print("  ✅ All plugin folders have zero symlinks and byte-identical shared assets")
    return ok


def check_consistency(project_root: Path, user_profiles_dir: Optional[Path] = None) -> bool:
    schema_file = project_root / "schema" / "actions.json"
    profiles_dir = project_root / "profiles"

    if not schema_file.exists():
        print(f"❌ Error: Schema file not found: {schema_file}", file=sys.stderr)
        return False

    try:
        with open(schema_file, "r", encoding="utf-8") as f:
            schema_data = json.load(f)
    except Exception as e:
        print(f"❌ Error: Failed to parse schema: {e}", file=sys.stderr)
        return False

    if not isinstance(schema_data, dict) or not isinstance(schema_data.get("actions"), list):
        print(f"❌ Error: Invalid schema structure in {schema_file.name}: expected object with 'actions' list", file=sys.stderr)
        return False

    valid_action_ids = {}
    for idx, action in enumerate(schema_data["actions"]):
        if not isinstance(action, dict) or not isinstance(action.get("id"), str) or not action["id"].strip():
            print(f"❌ Error: Invalid action entry at index {idx} in {schema_file.name}: missing non-empty string 'id'", file=sys.stderr)
            return False
        valid_action_ids[action["id"]] = action
    print(f"✅ Loaded {len(valid_action_ids)} actions from {schema_file.name}")

    if not profiles_dir.exists():
        print(f"❌ Error: Profiles directory not found: {profiles_dir}", file=sys.stderr)
        return False

    all_passed = True
    profile_files = sorted(profiles_dir.glob("*.json"))
    if not profile_files:
        print(f"❌ Error: No profile JSON files found in {profiles_dir}", file=sys.stderr)
        return False

    for p_file in profile_files:
        if not _validate_profile_file(p_file, valid_action_ids):
            all_passed = False

    if not _validate_fixed_bindings(project_root, valid_action_ids, profile_files):
        all_passed = False

    if not _validate_protected_bindings(project_root, profile_files):
        all_passed = False

    target_user_dir = user_profiles_dir
    if target_user_dir is None and "OMNIPAL_USER_PROFILES_DIR" in os.environ:
        target_user_dir = Path(os.environ["OMNIPAL_USER_PROFILES_DIR"])

    if target_user_dir and target_user_dir.exists() and target_user_dir.is_dir():
        user_profile_files = sorted(target_user_dir.glob("*.json"))
        if user_profile_files:
            print(f"\n👤 Validating {len(user_profile_files)} user custom profiles in {target_user_dir}...")
            for u_file in user_profile_files:
                if not _validate_profile_file(u_file, valid_action_ids):
                    all_passed = False
            if not _validate_fixed_bindings(project_root, valid_action_ids, user_profile_files):
                all_passed = False
            if not _validate_protected_bindings(project_root, user_profile_files):
                all_passed = False

    if not _validate_snap_layouts(project_root):
        all_passed = False

    plugins_dir = project_root / "plugins"
    if plugins_dir.exists():
        plugin_dirs = [p for p in plugins_dir.iterdir() if p.is_dir() and p.name != "shared"]
        print(f"\n🧩 Validating {len(plugin_dirs)} Quickshell plugins in {plugins_dir.name}...")
        for p_dir in sorted(plugin_dirs):
            manifest_file = p_dir / "manifest.json"
            if not manifest_file.exists():
                print(f"  ❌ [{p_dir.name}] Missing manifest.json", file=sys.stderr)
                all_passed = False
                continue

            try:
                with open(manifest_file, "r", encoding="utf-8") as f:
                    m = json.load(f)
            except Exception as e:
                print(f"  ❌ [{p_dir.name}] Invalid manifest.json JSON: {e}", file=sys.stderr)
                all_passed = False
                continue

            if m.get("schemaVersion") != 1:
                print(f"  ❌ [{p_dir.name}] schemaVersion must be 1, got {m.get('schemaVersion')}", file=sys.stderr)
                all_passed = False

            required_fields = ["id", "name", "version", "kinds", "entryPoints", "minOmarchy"]
            for rf in required_fields:
                if rf not in m:
                    print(f"  ❌ [{p_dir.name}] Missing required manifest field: '{rf}'", file=sys.stderr)
                    all_passed = False

            entry_points = m.get("entryPoints", {})
            if not isinstance(entry_points, dict) or not entry_points:
                print(f"  ❌ [{p_dir.name}] entryPoints must be a non-empty object", file=sys.stderr)
                all_passed = False
            else:
                for ep_kind, ep_rel in entry_points.items():
                    if not isinstance(ep_rel, str) or not ep_rel or ep_rel.startswith("/") or ".." in Path(ep_rel).parts:
                        print(f"  ❌ [{p_dir.name}] Entry point '{ep_kind}': invalid relative path {ep_rel!r}", file=sys.stderr)
                        all_passed = False
                        continue
                    target_qml = p_dir / ep_rel
                    if not target_qml.exists():
                        print(f"  ❌ [{p_dir.name}] Entry point '{ep_kind}': file not found: {ep_rel}", file=sys.stderr)
                        all_passed = False
                    else:
                        print(f"  ✅ [{p_dir.name}] ({m.get('id')}) -> {ep_kind}: {ep_rel}")

    if not _validate_version_consistency(project_root):
        all_passed = False

    if not _validate_plugin_shared_files(project_root):
        all_passed = False

    if all_passed:
        print("\n🎉 All consistency and plugin validation checks passed cleanly!")
    else:
        print("\n💥 Consistency check failed.", file=sys.stderr)
    return all_passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OmniPal Consistency & Plugin Validator")
    parser.add_argument(
        "--sync-shared",
        action="store_true",
        help="Copy plugins/shared/* into each plugins/omni.* as regular files before validating",
    )
    cli_args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    if cli_args.sync_shared:
        count = sync_shared_files(root)
        print(f"🔄 Synced {count} shared asset file(s) into plugins/omni.*")
    success = check_consistency(root)
    sys.exit(0 if success else 1)
