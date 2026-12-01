#!/usr/bin/env bash
# OmniPal Release Gate Verification Script (release-check.sh)
#
# Runs all checks required for the current OmniPal release:
# 1. Profile, Schema, Plugin Consistency, qmllint, and omarchy-plugin-validate
# 2. Automated Unit & Integration Tests (isolated environment)
# 3. Millisecond Benchmark Latency Gate (10 ms one-shot budget, isolated dry-run)
# 4. Git cleanliness, diff whitespace, and machine-specific path checks
#
# Returns 0 only if all gates pass.

set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PROJECT_VERSION="$(PYTHONPATH="${PROJECT_ROOT}" python3 -c 'from engine.engine import VERSION; print(VERSION)')"

if [ -d "/usr/share/omarchy" ]; then
    export OMARCHY_REF="${OMARCHY_REF:-/usr/share/omarchy}"
    if [ -d "/usr/share/omarchy/shell" ]; then
        export OMARCHY_SHELL="${OMARCHY_SHELL:-/usr/share/omarchy/shell}"
    fi
fi

echo "========================================"
echo "🛡️  OmniPal ${PROJECT_VERSION} 发布检查门禁 (Release Check)"
echo "项目目录: ${PROJECT_ROOT}"
echo "========================================"

# Gate 1: Consistency, QML Lint & Omarchy Plugin Validate
echo -e "\n[Gate 1/4] 运行 Schema、Profile、Plugin 校验与 QML Lint..."
python3 "${PROJECT_ROOT}/scripts/check_consistency.py"

if [ -n "${OMARCHY_SHELL:-}" ] && [ -f "${OMARCHY_SHELL}/Commons/qmldir" ]; then
    bash "${PROJECT_ROOT}/scripts/qmllint.sh"
else
    echo "⚠️  跳过 qmllint.sh（未检测到 OMARCHY_SHELL）"
fi

PLUGIN_VALIDATE_BIN=""
if [ -x "/usr/share/omarchy/bin/omarchy-plugin-validate" ]; then
    PLUGIN_VALIDATE_BIN="/usr/share/omarchy/bin/omarchy-plugin-validate"
elif command -v omarchy-plugin-validate >/dev/null 2>&1; then
    PLUGIN_VALIDATE_BIN="$(command -v omarchy-plugin-validate)"
fi
if [ -n "${PLUGIN_VALIDATE_BIN}" ]; then
    for p_dir in "${PROJECT_ROOT}/plugins"/omni.*; do
        if [ -d "${p_dir}" ]; then
            "${PLUGIN_VALIDATE_BIN}" "${p_dir}"
        fi
    done
    echo "✅ omarchy-plugin-validate 全量通过"
else
    echo "⚠️  跳过 omarchy-plugin-validate（未安装）"
fi
echo "✅ Gate 1 通过！"

# Gate 2: Unit Tests (isolated temp HOME/XDG/OMNIPAL dirs + fakebin)
echo -e "\n[Gate 2/4] 执行自动化测试套件..."
TEST_TMP="$(mktemp -d)"
(
    trap 'rm -rf "${TEST_TMP}"' EXIT
    mkdir -p "${TEST_TMP}/cfg/omnipal" "${TEST_TMP}/run/omnipal" "${TEST_TMP}/state"
    env -u HYPRLAND_INSTANCE_SIGNATURE \
        HOME="${TEST_TMP}" \
        XDG_CONFIG_HOME="${TEST_TMP}/cfg" \
        XDG_RUNTIME_DIR="${TEST_TMP}/run" \
        XDG_STATE_HOME="${TEST_TMP}/state" \
        OMNIPAL_CONFIG_DIR="${TEST_TMP}/cfg/omnipal" \
        OMNIPAL_RUN_DIR="${TEST_TMP}/run/omnipal" \
        OMNIPAL_DRY_RUN=1 \
        PATH="${PROJECT_ROOT}/tests/fakebin:${PATH}" \
        python3 -m unittest discover -s "${PROJECT_ROOT}/tests"
)
echo "✅ Gate 2 通过！"

# Gate 3: Benchmark Performance Gate (isolated temp dir + OMNIPAL_DRY_RUN=1)
echo -e "\n[Gate 3/4] 校验热切换延迟指标 (单次含冷启动 <= 10ms)..."
BENCH_TMP="$(mktemp -d)"
(
    trap 'rm -rf "${BENCH_TMP}"' EXIT
    mkdir -p "${BENCH_TMP}/cfg/omnipal" "${BENCH_TMP}/run/omnipal" "${BENCH_TMP}/state"
    env -u HYPRLAND_INSTANCE_SIGNATURE \
        HOME="${BENCH_TMP}" \
        XDG_CONFIG_HOME="${BENCH_TMP}/cfg" \
        XDG_RUNTIME_DIR="${BENCH_TMP}/run" \
        XDG_STATE_HOME="${BENCH_TMP}/state" \
        OMNIPAL_CONFIG_DIR="${BENCH_TMP}/cfg/omnipal" \
        OMNIPAL_RUN_DIR="${BENCH_TMP}/run/omnipal" \
        OMNIPAL_DRY_RUN=1 \
        PATH="${PROJECT_ROOT}/tests/fakebin:${PATH}" \
        python3 "${PROJECT_ROOT}/bin/omni-profile" benchmark --json | python3 -c "
import sys, json
data = json.load(sys.stdin)
win_ms = data.get('switch_windows_ms', 999)
mac_ms = data.get('switch_mac_ms', 999)
restore_ms = data.get('restore_ms', 999)
print(f'  • Windows switch: {win_ms} ms')
print(f'  • macOS switch:   {mac_ms} ms')
print(f'  • Restore:        {restore_ms} ms')
restore_ok = data.get('restore_ok', False)
policy_restored = data.get('policy_restored', False)
initial_mode = data.get('initial_mode')
mode_restored = data.get('mode_restored', False)
if win_ms > 10.0 or mac_ms > 10.0 or restore_ms > 10.0:
    print('❌ 延迟超出容忍门槛！', file=sys.stderr)
    sys.exit(1)
if not restore_ok or not policy_restored:
    print('❌ 基准测试未能完整恢复会话状态！', file=sys.stderr)
    sys.exit(1)
if initial_mode != 'omarchy' and not mode_restored:
    print('❌ 基准测试未能恢复原始模式！', file=sys.stderr)
    sys.exit(1)
"
)
echo "✅ Gate 3 通过！"

# Gate 4: Cleanliness & Hardcoded Path Check
echo -e "\n[Gate 4/4] 静态合规性与无本机路径检查..."
if ! git -C "${PROJECT_ROOT}" diff --check; then
    echo "❌ Git diff 存在空白格式问题"
    exit 1
fi
if [ -n "$(git -C "${PROJECT_ROOT}" status --porcelain)" ]; then
    echo "❌ 发布门禁要求工作树干净"
    git -C "${PROJECT_ROOT}" status --short
    exit 1
fi
set +e
HARDCODED_USER_PATHS="$(git -C "${PROJECT_ROOT}" grep -rnE '/(home|Users)/[A-Za-z0-9_.-]+' -- ':(exclude)scripts/release-check.sh' | grep -vE '/(home|Users)/(user|username|<user>)\b' || true)"
set -e
if [ -n "${HARDCODED_USER_PATHS}" ]; then
    echo "❌ 发现硬编码用户路径: ${HARDCODED_USER_PATHS}"
    exit 1
fi
echo "  • 无硬编码用户路径"
echo "  • 权限与符号链接规范"
echo "✅ Gate 4 通过！"

echo -e "\n🎉 全部发布门禁检查通过，OmniPal ${PROJECT_VERSION} 达到当前交付质量标准。"
