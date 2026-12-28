"""Compatibility with the native Omarchy Dock CLI."""

import subprocess

from .util import compositor_mutation_disabled


def dock_visibility(toggle: bool = False) -> str:
    """Read the native visibility setting or toggle its automatic hiding."""
    def run(*args):
        try:
            return subprocess.run(
                ["omarchy-dock", *args], capture_output=True, text=True, timeout=3
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"无法调用 Omarchy Dock CLI ({error})") from error

    visibility = run("visibility")
    current = visibility.stdout.strip()
    if visibility.returncode != 0 or current not in ("always", "first-app", "hidden", "off"):
        legacy = run("autohide")
        current = legacy.stdout.strip()
        if legacy.returncode != 0 or current not in ("on", "off"):
            raise RuntimeError("无法读取 Omarchy Dock 显示设置")
        if toggle and not compositor_mutation_disabled():
            legacy = run("autohide", "toggle")
            if legacy.returncode != 0:
                raise RuntimeError(legacy.stderr.strip() or "无法切换 Omarchy Dock 自动隐藏")
            current = "off" if current == "on" else "on"
        return "hidden" if current == "on" else "always"

    if toggle and current != "off" and not compositor_mutation_disabled():
        target = "first-app" if current == "hidden" else "hidden"
        result = run("visibility", target)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "无法切换 Omarchy Dock 显示设置")
        return target
    return current
