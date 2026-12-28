#!/usr/bin/env bash
# OmniPal Installation Script
# Adheres strictly to AGENTS.md: zero config pollution, non-root, user-scoped.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
XDG_DATA_HOME_DIR="${XDG_DATA_HOME:-${HOME}/.local/share}"
XDG_CONFIG_HOME_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}"
BIN_TARGET="${HOME}/.local/bin/omni-profile"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME_DIR}/systemd/user"
SERVICE_FILE="${SYSTEMD_USER_DIR}/omnipal.service"

export PYTHONDONTWRITEBYTECODE=1

echo "=== OmniPal 安装程序 ==="
echo "项目路径: ${PROJECT_ROOT}"

# 1. 依赖检查
command -v python3 >/dev/null 2>&1 || { echo "❌ 缺少依赖: python3" >&2; exit 1; }
command -v hyprctl >/dev/null 2>&1 || { echo "❌ 缺少依赖: hyprctl。OmniPal 只支持运行在 Hyprland 上的 Omarchy，请在 Omarchy 桌面里安装。" >&2; exit 1; }

# 1.5 Omarchy 版本检查：插件依赖 Omarchy >= minOmarchy（manifest.json）的 shell，旧版本会加载失败。
# 检测逻辑与 `omni-profile doctor` 共用 engine/omarchy_version.py。
read -r OMARCHY_STATUS OMARCHY_VERSION MIN_OMARCHY < <(python3 "${PROJECT_ROOT}/engine/omarchy_version.py" "${PROJECT_ROOT}")
case "${OMARCHY_STATUS}" in
    ok)
        echo "✅ Omarchy ${OMARCHY_VERSION}（要求 >= ${MIN_OMARCHY}）" ;;
    too_old)
        echo "❌ 当前 Omarchy 版本 ${OMARCHY_VERSION} 过旧，OmniPal 插件需要 Omarchy >= ${MIN_OMARCHY}（插件将无法加载）。请先运行 omarchy-update 升级后再安装。" >&2
        exit 1 ;;
    *)
        echo "⚠️  无法检测 Omarchy 版本（pacman -Q omarchy / \$OMARCHY_PATH/version 均不可用），继续安装。"
        echo "   OmniPal 需要 Omarchy >= ${MIN_OMARCHY}；安装完成后请运行 omni-profile doctor 确认插件可正常加载。" ;;
esac

# 2. 预先校验一致性
echo "🔍 运行 Profile 与 Schema 一致性校验..."
python3 "${PROJECT_ROOT}/scripts/check_consistency.py"

# 2.5 提醒：服务和软链接都指向当前目录，移动或删除它会让 OmniPal 失效
case "${PROJECT_ROOT}" in
    /tmp/*|"${HOME}/Downloads"/*)
        echo "⚠️  OmniPal 位于临时目录 ${PROJECT_ROOT}，删除后服务会失效。建议先移到 ~/.local/share/omnipal 再安装。" ;;
esac
echo "ℹ️  安装后请不要移动或删除 ${PROJECT_ROOT}；如需移动，请先卸载再重新安装。"

# 3. 创建 CLI 符号链接
# 记录本次安装新建的目录，卸载时只删除这些目录（且仅在为空时）
CREATED_DIRS_FILE="${XDG_DATA_HOME_DIR}/omnipal/created-dirs"
record_dir() {
    mkdir -p "$(dirname "${CREATED_DIRS_FILE}")"
    if [ ! -f "${CREATED_DIRS_FILE}" ] || ! grep -qxF "$1" "${CREATED_DIRS_FILE}"; then
        echo "$1" >> "${CREATED_DIRS_FILE}"
    fi
}
# 把 mkdir -p 会连带新建的每一级上级目录都记下来（由外到内），卸载时由内到外删除
track_mkdir() {
    local missing=() d="$1"
    while [ ! -d "${d}" ] && [ "${d}" != "${HOME}" ] && [ "${d}" != "/" ]; do
        missing=("${d}" "${missing[@]}")
        d="$(dirname "${d}")"
    done
    [ ${#missing[@]} -eq 0 ] && return 0
    mkdir -p "$1"
    for d in "${missing[@]}"; do record_dir "${d}"; done
}
track_mkdir "$(dirname "${CREATED_DIRS_FILE}")"

track_mkdir "${HOME}/.local/bin"
ln -sf "${PROJECT_ROOT}/bin/omni-profile" "${BIN_TARGET}"
chmod +x "${PROJECT_ROOT}/bin/omni-profile"
echo "✅ CLI 链接已创建: ${BIN_TARGET}"

# 4. 校验并挂载 Quickshell 插件（符号链接至 ${XDG_CONFIG_HOME}/omarchy/plugins/）
OMARCHY_PLUGINS_DIR="${XDG_CONFIG_HOME_DIR}/omarchy/plugins"
track_mkdir "${OMARCHY_PLUGINS_DIR}"
echo "🧩 校验并部署 OmniPal Quickshell 插件..."

# 清理旧版本废弃的插件软链接（如 omni.mac-dock）以及遗留的 plugins/shared 软链接
for deprecated_item in omni.mac-dock shared; do
    if [ -L "${OMARCHY_PLUGINS_DIR}/${deprecated_item}" ] || [ -f "${OMARCHY_PLUGINS_DIR}/${deprecated_item}" ]; then
        rm -f "${OMARCHY_PLUGINS_DIR}/${deprecated_item}"
        echo "  🧹 已清理旧版遗留链接: ${deprecated_item}"
    fi
done

VALIDATE_CMD=""
if command -v omarchy-plugin-validate >/dev/null 2>&1; then
    VALIDATE_CMD="omarchy-plugin-validate"
elif [ -n "${OMARCHY_PATH:-}" ] && [ -x "${OMARCHY_PATH}/bin/omarchy-plugin-validate" ]; then
    VALIDATE_CMD="${OMARCHY_PATH}/bin/omarchy-plugin-validate"
fi

for p_path in "${PROJECT_ROOT}/plugins"/omni.*; do
    if [ -d "${p_path}" ]; then
        p_name="$(basename "${p_path}")"
        target_link="${OMARCHY_PLUGINS_DIR}/${p_name}"
        if [ -d "${target_link}" ] && [ ! -L "${target_link}" ]; then
            echo "❌ 目标位置已存在非软链接真实目录: ${target_link}。请手动备份或清理后再执行安装。" >&2
            exit 1
        fi
        if [ -n "${VALIDATE_CMD}" ]; then
            "${VALIDATE_CMD}" "${p_path}"
        elif command -v omarchy >/dev/null 2>&1; then
            omarchy plugin validate "${p_path}"
        fi
        ln -sfn "${p_path}" "${target_link}"
        echo "  ✅ 已挂载插件: ${p_name} -> ${target_link}"
    fi
done

# 4.5 在图形会话在线时通过官方 CLI 刷新并启用插件（严禁直接文本改写 shell.json）
if command -v omarchy-shell >/dev/null 2>&1; then
    omarchy-shell -q shell rescanPlugins 2>/dev/null || true
fi
SHELL_REG_OK=1
if command -v omarchy >/dev/null 2>&1; then
    for overlay_id in omni.cheat-sheet omni.overview omni.settings omni.snap-feedback omni.cascade-badges; do
        omarchy plugin enable "${overlay_id}" >/dev/null 2>&1 || SHELL_REG_OK=0
    done
    OMARCHY_SHELL_ABSENT_ATTEMPTS=2 omarchy bar put omni.mode-indicator --section right >/dev/null 2>&1 || SHELL_REG_OK=0
else
    SHELL_REG_OK=0
fi
if [ "${SHELL_REG_OK}" -eq 0 ]; then
    echo "  ℹ️  当前未检测到运行中的 Omarchy Shell，登录后请运行: omarchy-shell -q shell rescanPlugins && for p in omni.cheat-sheet omni.overview omni.settings omni.snap-feedback omni.cascade-badges; do omarchy plugin enable \"\$p\"; done && omarchy bar put omni.mode-indicator --section right"
fi

# 5. 创建 systemd 用户守护进程（用于在会话退出时自动执行 teardown）
track_mkdir "${SYSTEMD_USER_DIR}"
cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=OmniPal Runtime Hot-Switching Daemon
Documentation=https://github.com/vsex7/OmniPal
PartOf=graphical-session.target
ConditionPathExists=${PROJECT_ROOT}/bin/omni-profile
StartLimitIntervalSec=60
StartLimitBurst=3
After=graphical-session.target

[Service]
Type=simple
ExecStart="${PROJECT_ROOT}/bin/omni-profile" daemon
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
EOF

systemctl --user daemon-reload 2>/dev/null || echo "⚠️ systemd 用户会话不可用（SSH/无 DBUS）：服务文件已生成，登录图形会话后自动生效"
systemctl --user enable --now omnipal.service 2>/dev/null || true
echo "✅ 用户守护服务已生成: ${SERVICE_FILE}"

# 6. 在 Omarchy 菜单（Super+Space）Setup 下注册「快捷键模式」子菜单
#    走 Omarchy 官方用户扩展 ~/.config/omarchy/extensions/omarchy-menu.jsonc，
#    只写入带标记的 OmniPal 区块，不改 Omarchy 系统文件（H-6）。
track_mkdir "${XDG_CONFIG_HOME_DIR}/omarchy/extensions"
"${BIN_TARGET}" menu install || echo "⚠️ 菜单注册失败，可稍后手动运行: omni-profile menu install"

echo ""
echo "🎉 OmniPal 安装完成！"
echo ""
echo "记住三个固定快捷键（所有模式通用）:"
python3 - "${PROJECT_ROOT}" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
actions = {
    a["id"]: a.get("name", a["id"])
    for a in json.loads((root / "schema" / "actions.json").read_text(encoding="utf-8")).get("actions", [])
    if isinstance(a, dict) and a.get("id")
}
keys = {"SLASH": "/", "SPACE": "Space"}
fixed = json.loads((root / "schema" / "fixed_bindings.json").read_text(encoding="utf-8"))["bindings"]
for b in fixed:
    mods = [m.capitalize() for m in b["mod"].split()]
    key = keys.get(b["key"].upper(), b["key"].upper() if len(b["key"]) == 1 else b["key"].capitalize())
    print(f"  {'+'.join(mods + [key]):<16}{actions.get(b['action'], b['action'])}")
PY
echo ""
echo "首次登录会自动打开一次速查表和上手指南；之后可在 Omarchy 菜单 Setup → 快捷键模式 → 上手指南 重新打开。"
echo ""
echo "命令行:"
echo "  omni-profile status               # 查看当前模式"
echo "  omni-profile switch windows       # 切换到 Windows 11 习惯模式"
echo "  omni-profile switch mac           # 切换到 macOS 习惯模式"
echo "  omni-profile cycle                # 轮流切换模式"
echo "  omni-profile cheatsheet           # 查看当前模式的速查表"
echo "  omni-profile restore              # 恢复 Omarchy 原生快捷键"
