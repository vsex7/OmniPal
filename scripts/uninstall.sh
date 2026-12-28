#!/usr/bin/env bash
# OmniPal Complete Uninstallation Script
# 100% cleans up binaries, runtime states, and restores original Hyprland keybindings.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_CLI="$(cd "${SCRIPT_DIR}/.." && pwd)/bin/omni-profile"
XDG_DATA_HOME_DIR="${XDG_DATA_HOME:-${HOME}/.local/share}"
XDG_CONFIG_HOME_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}"
BIN_TARGET="${HOME}/.local/bin/omni-profile"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME_DIR}/systemd/user"
SERVICE_FILE="${SYSTEMD_USER_DIR}/omnipal.service"
RUN_DIR="${OMNIPAL_RUN_DIR:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/omnipal}"

export PYTHONDONTWRITEBYTECODE=1

echo "=== OmniPal 卸载程序 ==="

# 1. 先停用并移除 systemd 用户服务，再精准向 daemon.pid 发 SIGTERM 并等待退出（不用高危 pkill -f）
if [ -f "${SERVICE_FILE}" ]; then
    echo "🛑 停止并清理 systemd 用户服务..."
    systemctl --user stop omnipal.service 2>/dev/null || true
    systemctl --user disable omnipal.service 2>/dev/null || true
    rm -f "${SERVICE_FILE}"
    systemctl --user daemon-reload 2>/dev/null || true
fi

PID_FILE="${RUN_DIR}/daemon.pid"
if [ -f "${PID_FILE}" ]; then
    DAEMON_PID="$(tr -d '[:space:]' < "${PID_FILE}" 2>/dev/null || true)"
    if [[ "${DAEMON_PID}" =~ ^[0-9]+$ ]] && [ "${DAEMON_PID}" -gt 1 ] && kill -0 "${DAEMON_PID}" 2>/dev/null; then
        CMDLINE=""
        if [ -r "/proc/${DAEMON_PID}/cmdline" ]; then
            CMDLINE="$(tr '\0' ' ' < "/proc/${DAEMON_PID}/cmdline" 2>/dev/null || true)"
        fi
        if [ -n "${CMDLINE}" ] && { [[ "${CMDLINE}" == *"omni-profile"* && "${CMDLINE}" == *"daemon"* ]] || [[ "${CMDLINE}" == *"omnipal.daemon"* ]]; }; then
            echo "🛑 正在停止 OmniPal 守护进程 (PID ${DAEMON_PID})..."
            kill -TERM "${DAEMON_PID}" 2>/dev/null || true
            for _ in {1..30}; do
                kill -0 "${DAEMON_PID}" 2>/dev/null || break
                sleep 0.1
            done
        fi
    fi
fi

# 2. 彻底清除全部 OmniPal 绑定（含固定入口）并强制还原工作区布局
echo "🔄 恢复系统原始快捷键绑定与工作区布局 (Teardown)..."
RESTORED=0
for cli in "${BIN_TARGET}" "${PROJECT_CLI}"; do
    if [ -x "${cli}" ]; then
        if "${cli}" restore --teardown; then
            RESTORED=1
            break
        fi
    fi
done
if [ "${RESTORED}" -eq 0 ]; then
    echo "⚠️ restore --teardown 未能完全成功，继续清理其余受管文件" >&2
fi

# 3. 从 Omarchy 菜单移除「快捷键模式」（只删 OmniPal 标记区块，用户自己的条目保留）
for cli in "${BIN_TARGET}" "${PROJECT_CLI}"; do
    if [ -x "${cli}" ]; then
        "${cli}" menu uninstall || echo "⚠️ 菜单移除失败，请手动删除 ${XDG_CONFIG_HOME_DIR}/omarchy/extensions/omarchy-menu.jsonc 中的 OmniPal 区块"
        break
    fi
done

# 4. 移除 CLI 软链接
if [ -L "${BIN_TARGET}" ] || [ -f "${BIN_TARGET}" ]; then
    rm -f "${BIN_TARGET}"
    echo "🗑️ 已移除 CLI: ${BIN_TARGET}"
fi

# 5. 停用并移除 Quickshell 插件软链接，再通知 Shell 重新扫描
if command -v omarchy >/dev/null 2>&1; then
    for p_id in omni.cheat-sheet omni.mode-indicator omni.overview omni.settings omni.snap-feedback omni.cascade-badges; do
        omarchy plugin disable "${p_id}" >/dev/null 2>&1 || true
    done
fi

OMARCHY_PLUGINS_DIR="${XDG_CONFIG_HOME_DIR}/omarchy/plugins"
if [ -d "${OMARCHY_PLUGINS_DIR}" ]; then
    # 显式清理旧版遗留的 omni.mac-dock 软链接（若存在）
    if [ -L "${OMARCHY_PLUGINS_DIR}/omni.mac-dock" ] || [ -f "${OMARCHY_PLUGINS_DIR}/omni.mac-dock" ]; then
        rm -f "${OMARCHY_PLUGINS_DIR}/omni.mac-dock"
        echo "🗑️ 已移除旧版遗留插件软链接: omni.mac-dock"
    fi
    for p_link in "${OMARCHY_PLUGINS_DIR}"/omni.*; do
        if [ -L "${p_link}" ]; then
            rm -f "${p_link}"
            echo "🗑️ 已移除插件软链接: $(basename "${p_link}")"
        elif [ -d "${p_link}" ]; then
            # 真实目录（非安装脚本创建的软链接）不做递归删除，避免误删用户文件。
            echo "⚠️ 跳过非软链接目录（请确认归属后手动处理）: ${p_link}"
        fi
    done
    if [ -L "${OMARCHY_PLUGINS_DIR}/shared" ]; then
        rm -f "${OMARCHY_PLUGINS_DIR}/shared"
        echo "🗑️ 已移除共享目录软链接: shared"
    fi
fi

if command -v omarchy-shell >/dev/null 2>&1; then
    omarchy-shell -q shell rescanPlugins 2>/dev/null || true
fi

# 6. 清理内存运行时临时目录（严格校验目录名，拒绝误删 / 或 $HOME）
if [ -d "${RUN_DIR}" ]; then
    RESOLVED_RUN_DIR="$(cd "${RUN_DIR}" && pwd -P 2>/dev/null || true)"
    RESOLVED_HOME="$(cd "${HOME}" && pwd -P 2>/dev/null || true)"
    if [ -n "${RESOLVED_RUN_DIR}" ] \
        && [ "${RESOLVED_RUN_DIR}" != "/" ] \
        && [ "${RESOLVED_RUN_DIR}" != "${RESOLVED_HOME}" ] \
        && [ "$(basename "${RESOLVED_RUN_DIR}")" = "omnipal" ]; then
        rm -rf "${RESOLVED_RUN_DIR}"
        echo "🧹 已清理运行目录: ${RESOLVED_RUN_DIR}"
    else
        echo "⚠️ 跳过不安全的运行目录清理（basename 必须为 omnipal）: ${RUN_DIR}" >&2
    fi
fi

# 7. 清理受管持久化与日志状态（仅限白名单受管文件；保留用户自定义 profiles/*.json / app_rules.json / terminals.json）
OMNIPAL_CONFIG_DIR_PATH="${OMNIPAL_CONFIG_DIR:-${XDG_CONFIG_HOME_DIR}/omnipal}"
for user_file in persistence.json workspace_layouts_ledger.json onboarding.json menu.json language policy-audit.log policy-audit.log.1; do
    if [ -f "${OMNIPAL_CONFIG_DIR_PATH}/${user_file}" ]; then
        rm -f "${OMNIPAL_CONFIG_DIR_PATH}/${user_file}"
        echo "🗑️ 已移除: ${OMNIPAL_CONFIG_DIR_PATH}/${user_file}"
    fi
done
if [ -d "${OMNIPAL_CONFIG_DIR_PATH}" ] && [ -z "$(ls -A "${OMNIPAL_CONFIG_DIR_PATH}" 2>/dev/null)" ]; then
    rmdir "${OMNIPAL_CONFIG_DIR_PATH}" && echo "🧹 已移除空配置目录: ${OMNIPAL_CONFIG_DIR_PATH}"
fi

# 8. 移除安装时新建、现在已为空的目录（原本就存在的目录不动）
CREATED_DIRS_FILE="${XDG_DATA_HOME_DIR}/omnipal/created-dirs"
if [ -f "${CREATED_DIRS_FILE}" ]; then
    DIRS_LIST="$(tac "${CREATED_DIRS_FILE}")"
    rm -f "${CREATED_DIRS_FILE}"
    while IFS= read -r d; do
        if [ -n "${d}" ] && [ -d "${d}" ] && [ -z "$(ls -A "${d}" 2>/dev/null)" ]; then
            rmdir "${d}" && echo "🧹 已移除空目录: ${d}"
        fi
    done <<< "${DIRS_LIST}"
fi

echo "✅ 卸载完毕！系统快捷键与 OmniPal 所有受管文件已清理；用户自定义 Profile 会按设计保留。"
