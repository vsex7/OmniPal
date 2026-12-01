"""Per-app automatic profile switching rules and focus-change handling."""

import datetime
from typing import Any, Dict, List, Optional

from engine.omnipal import paths
from engine.omnipal.profiles import (
    invalid_app_rules_file,
    load_app_rules_dict,
    match_app_rule_dict,
    validate_app_rules_dict,
)
from engine.omnipal.util import atomic_write_json, engine_lock, notify_user


class AppRulesMixin:
    """Per-app auto-switching rules, manual override clearing, and focus handlers."""

    def load_app_rules(self) -> Dict[str, Any]:
        return load_app_rules_dict(self.profiles)

    def invalid_app_rules(self) -> List[Dict[str, str]]:
        return invalid_app_rules_file()

    def save_app_rules(self, data: Dict[str, Any]) -> None:
        with engine_lock():
            validate_app_rules_dict(self.profiles, data)
            atomic_write_json(paths.app_rules_file_path(), data)

    def match_app_rule(self, window_class: str, rules: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        return match_app_rule_dict(window_class, rules if rules is not None else self.load_app_rules())

    def mode_display_name(self, mode: Optional[str]) -> str:
        return self.profiles.get(mode or "", {}).get("name", mode or "")

    def cancel_auto(self) -> Optional[Dict[str, Any]]:
        """Manual switch while an app rule is active: drop the auto-return marker atomically."""
        with engine_lock():
            self._sync_state_from_disk()
            st = self.get_state()
            auto = st.get("auto")
            if not isinstance(auto, dict):
                return None
            self._write_state(st.get("mode", "omarchy"), int(st.get("active_bindings_count", 0) or 0), auto=None)
            return auto

    def notify_manual_override(self, prev_auto: Optional[Dict[str, Any]], new_mode: str) -> None:
        if not prev_auto:
            return
        notify_user(
            f"已手动切换到 {self.mode_display_name(new_mode)}",
            f"已取消自动返回 {self.mode_display_name(prev_auto.get('return_to'))}；"
            f"{self.mode_display_name(new_mode)} 成为新的基础模式",
        )

    def apply_app_rule(self, window_class: str) -> Optional[str]:
        """Focus-change handler under engine_lock; never overwrites persistence.json."""
        with engine_lock():
            self._sync_state_from_disk()
            rules = self.load_app_rules()
            rule = self.match_app_rule(window_class, rules)
            st = self.get_state()
            current = st.get("mode", "omarchy")
            auto = st.get("auto") if isinstance(st.get("auto"), dict) else None
            self._write_app_rule_state(window_class, rule)

            if rule is not None:
                target = rule["mode"]
                if target not in self.profiles:
                    return None
                if (auto and auto.get("mode") == target and current == target) or (not auto and target == current):
                    return None
                base = auto.get("return_to") if auto else current
                return_to = rules.get("default_mode") if rules.get("default_mode") in self.profiles else base
                new_auto = {
                    "app": window_class, "mode": target, "return_to": return_to,
                    "since": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                }
                ok = self.switch_mode(target, auto=new_auto, sync_persistence=False)
                if ok:
                    notify_user(
                        f"因为聚焦了 {window_class}，切到 {self.mode_display_name(target)}",
                        f"离开后回到 {self.mode_display_name(return_to)}",
                    )
                return target if ok else None

            if not auto:
                return None
            target = auto.get("return_to") or current
            if target not in self.profiles or target == current:
                self.cancel_auto()
                return None
            ok = self.switch_mode(target, auto=None, sync_persistence=False)
            if ok:
                notify_user(f"离开了 {auto.get('app', '')}，回到 {self.mode_display_name(target)}")
            return target if ok else None

    def _write_app_rule_state(self, window_class: str, rule: Optional[Dict[str, Any]]) -> None:
        self._ensure_run_dir()
        atomic_write_json(paths.APP_RULE_STATE_FILE, {"window_class": window_class, "rule": rule}, indent=None)
