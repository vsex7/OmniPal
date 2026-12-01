#!/usr/bin/env bash
# Lint OmniPal plugin QML against the real Omarchy Shell Commons/Ui modules.
#   OMARCHY_SHELL  path to omarchy's shell/ dir (default: $OMARCHY_REF/shell,
#                  then /usr/share/omarchy/shell, then $OMARCHY_PATH/shell,
#                  then /workspace/ref/omarchy/shell)
#   OMARCHY_REF    path to an Omarchy repo checkout (CI sets this)
#   QMLLINT        qmllint binary (default /usr/lib/qt6/bin/qmllint)
# qs.* resolves through a generated import farm: <tmp>/qs/{Commons,Ui} -> $OMARCHY_SHELL/*.
# Quickshell itself is not installed on CI boxes, so tools/qmlstubs carries hand-written
# qmltypes stubs for the Quickshell types we (and Omarchy's Ui) use.
# Exit 1 on any finding in a "hard" category (see HARD below); other warnings are printed
# with --verbose only.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
QMLLINT="${QMLLINT:-/usr/lib/qt6/bin/qmllint}"
VERBOSE=0; [[ "${1:-}" == "--verbose" ]] && { VERBOSE=1; shift; }
if [[ -z "${OMARCHY_SHELL:-}" ]]; then
  for c in "${OMARCHY_REF:-/nonexistent}/shell" /usr/share/omarchy/shell "${OMARCHY_PATH:-/nonexistent}/shell" /workspace/ref/omarchy/shell; do
    [[ -f "$c/Commons/qmldir" ]] && { OMARCHY_SHELL="$c"; break; }
  done
fi
[[ -n "${OMARCHY_SHELL:-}" && -f "$OMARCHY_SHELL/Commons/qmldir" ]] || { echo "omarchy shell source not found (set OMARCHY_SHELL)" >&2; exit 2; }
[[ -x "$QMLLINT" ]] || { echo "qmllint not found at $QMLLINT" >&2; exit 2; }

FARM="$(mktemp -d)"; trap 'rm -rf "$FARM"' EXIT
mkdir -p "$FARM/qs"
ln -s "$OMARCHY_SHELL/Commons" "$FARM/qs/Commons"
ln -s "$OMARCHY_SHELL/Ui" "$FARM/qs/Ui"

files=()
skipped_dups=0
if [[ $# -gt 0 ]]; then
  files=("$@")
else
  mapfile -t all_files < <(find "$ROOT/plugins" -path '*/omni.*/*.qml' | sort)
  mapfile -t dedup_info < <(python3 -c '
import hashlib, sys
seen = set()
dups = 0
for p in sys.argv[1:]:
    try:
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    except OSError:
        print("FILE:" + p)
        continue
    if h in seen:
        dups += 1
    else:
        seen.add(h)
        print("FILE:" + p)
print(f"DUPS:{dups}")
' "${all_files[@]}")
  for line in "${dedup_info[@]}"; do
    if [[ "$line" == FILE:* ]]; then
      files+=("${line#FILE:}")
    elif [[ "$line" == DUPS:* ]]; then
      skipped_dups="${line#DUPS:}"
    fi
  done
fi

fail=0
for f in "${files[@]}"; do
  out="$("$QMLLINT" -I "$FARM" -I "$ROOT/tools/qmlstubs" -I "$(dirname "$f")" "$f" 2>&1 || true)"
  if ! python3 - "$f" "$VERBOSE" "$out" <<'PY'
import re
import sys

file_path = sys.argv[1]
verbose = sys.argv[2] == "1"
raw = sys.argv[3]

HARD_RE = re.compile(
    r'already been assigned|Duplicate|syntax|\[unqualified\]|\[unresolved-type\]|'
    r'\[import\]|\[missing-property\]|\[required\]|\[signal-handler-parameters\]|\[unused-imports\]'
)
HDR_RE = re.compile(r'^(Warning|Error): [^:]+:\d+:(\d+): (.*)$')
QOBJ_MEMBER_RE = re.compile(r'Member "([A-Za-z0-9_]+)" not found on type "QObject" \[missing-property\]')

STYLE_GROUPS = {
    "Style.font": {
        "family", "resolvedFamily", "menuFamily", "baseSize",
        "caption", "bodySmall", "body", "subtitle", "title",
        "heading", "display", "displayLarge", "iconSmall", "icon", "iconLarge",
    },
    "Style.spacing": {
        "scale", "hairline", "xxs", "xs", "sm", "md", "lg", "xl", "xxl", "xxxl", "huge",
        "controlGap", "controlPaddingX", "controlPaddingY", "inputPaddingY",
        "controlHeight", "popupRowHeight", "dropdownWidth", "searchableDropdownWidth",
        "numberFieldWidth", "searchablePopupMinHeight", "rowGap", "rowPaddingX",
        "labelGap", "panelGap", "panelPadding", "popupPadding",
    },
    "Style.bar": {
        "sizeHorizontal", "sizeVertical", "notchHeight", "iconSlot",
        "iconCanvas", "iconFont", "iconSize", "statusSlot",
    },
    "Color.bar": {"background", "text", "active"},
    "Color.popups": {"background", "text", "border"},
    "Color.tooltip": {"background", "text", "border"},
    "Color.notifications": {"background", "text", "border", "countdown"},
    "Color.menu": {"background", "text", "border", "scrim", "selectedBackground", "selectedText", "selectedBorder"},
    "Color.polkit": {"background", "text", "textError", "border", "borderError", "accent", "scrim"},
    "Color.lock": {"background", "text", "placeholder", "textError", "border", "borderActive", "borderError", "selection"},
    "Color.imagePicker": {"text", "selectedBorder", "unselectedBorder"},
}

def is_known_untyped_group_warning(msg: str, col: int, src_line: str) -> bool:
    m = QOBJ_MEMBER_RE.search(msg)
    if not m:
        return False
    member = m.group(1)
    matches = list(re.finditer(rf'([A-Za-z_][A-Za-z0-9_.]*)\.{re.escape(member)}\b', src_line))
    if not matches:
        return False
    target_idx = max(0, col - 1)
    best = min(matches, key=lambda mm: abs(mm.start(0) + len(mm.group(1)) + 1 - target_idx))
    owner = best.group(1)
    if owner.startswith("Commons."):
        owner = owner[len("Commons."):]
    allowed = STYLE_GROUPS.get(owner)
    return allowed is not None and member in allowed

lines = raw.splitlines()
hard_msgs = []
non_blocking = []
i = 0
while i < len(lines):
    line = lines[i]
    hm = HDR_RE.match(line)
    if hm:
        kind, col_str, msg = hm.group(1), hm.group(2), hm.group(3)
        col = int(col_str)
        src_line = lines[i + 1] if i + 1 < len(lines) else ""
        if kind == "Error" or HARD_RE.search(line):
            if kind == "Warning" and is_known_untyped_group_warning(msg, col, src_line):
                non_blocking.append(line)
            else:
                hard_msgs.append(line if not src_line else f"{line}\n{src_line}")
        else:
            non_blocking.append(line)
    i += 1

if verbose and non_blocking:
    print(f"[{file_path}] {len(non_blocking)} non-blocking warning(s):")
    for nb in non_blocking:
        print(f"  {nb}")

if hard_msgs:
    print(f"qmllint failed: {file_path}", file=sys.stderr)
    for hm in hard_msgs:
        print(hm, file=sys.stderr)
    sys.exit(1)
sys.exit(0)
PY
  then
    fail=1
  fi
done

if [[ $fail -eq 0 ]]; then
  if [[ "$skipped_dups" -gt 0 ]]; then
    echo "qmllint: ${#files[@]} unique files clean (${skipped_dups} duplicate shared copies skipped; omarchy shell: $OMARCHY_SHELL)"
  else
    echo "qmllint: ${#files[@]} files clean (omarchy shell: $OMARCHY_SHELL)"
  fi
fi
exit $fail
