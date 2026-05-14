#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────
#  Typeless Migrator — Interactive Guide
#  One script to walk you through the entire migration process.
#  Usage: ./run.sh
# ─────────────────────────────────────────────────────────────

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TYPELESS_DIR="$HOME/Library/Application Support/Typeless"
PREF_FILE="$HOME/Library/Preferences/now.typeless.desktop.plist"
BACKUP_ROOT="$HOME/Backups/typeless"
DEVICE_CACHE="$HOME/Library/Application Support/now.typeless.desktop/device.cache"

# ── Colors & helpers ─────────────────────────────────────────

BOLD='\033[1m'
DIM='\033[2m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
RESET='\033[0m'

banner() {
    echo ""
    echo -e "${CYAN}${BOLD}$1${RESET}"
    echo -e "${CYAN}$(printf '%.0s─' $(seq 1 ${#1}))${RESET}"
    echo ""
}

step() {
    echo -e "  ${GREEN}${BOLD}[$1]${RESET} $2"
}

info() {
    echo -e "  ${DIM}$1${RESET}"
}

warn() {
    echo -e "  ${YELLOW}! $1${RESET}"
}

error() {
    echo -e "  ${RED}x $1${RESET}"
}

ok() {
    echo -e "  ${GREEN}✓${RESET} $1"
}

wait_for_enter() {
    echo ""
    echo -e "  ${BOLD}$1${RESET}"
    read -r -p "  按回车继续... "
    echo ""
}

wait_for_yes() {
    echo ""
    echo -e "  ${BOLD}$1${RESET}"
    while true; do
        read -r -p "  确认？(y/n): " yn
        case "$yn" in
            [Yy]* ) echo ""; return 0;;
            [Nn]* ) echo ""; return 1;;
            * ) echo -e "  ${DIM}请输入 y 或 n${RESET}";;
        esac
    done
}

get_email() {
    python3 -c "
import json
try:
    data = json.load(open('$TYPELESS_DIR/app-storage.json'))
    print(data.get('userData', {}).get('email', ''))
except:
    print('')
" 2>/dev/null || echo ""
}

get_user_id() {
    python3 -c "
import json
try:
    data = json.load(open('$TYPELESS_DIR/app-storage.json'))
    print(data.get('userData', {}).get('user_id', ''))
except:
    print('')
" 2>/dev/null || echo ""
}

# ── Welcome ──────────────────────────────────────────────────

clear
echo ""
echo -e "${CYAN}${BOLD}"
echo "  ╔══════════════════════════════════════════════╗"
echo "  ║         Typeless Migrator v1.0.0             ║"
echo "  ║                                              ║"
echo "  ║   把你的 Typeless 数据从一个账号搬到另一个   ║"
echo "  ║   历史记录 · 录音 · 设置 · 词典              ║"
echo "  ╚══════════════════════════════════════════════╝"
echo -e "${RESET}"
echo -e "  ${DIM}整个过程大约需要 2-3 分钟，我会一步步引导你。${RESET}"
echo ""

# ── Step 0: Check prerequisites ──────────────────────────────

banner "Step 0/6 — 环境检查"

MISSING=0

# Python
if command -v python3 &>/dev/null; then
    ok "Python3 $(python3 --version 2>&1 | awk '{print $2}')"
else
    error "Python3 未安装"
    MISSING=1
fi

# pip packages
for pkg in requests; do
    if python3 -c "import $pkg" 2>/dev/null; then
        ok "Python 包: $pkg"
    else
        warn "Python 包 $pkg 缺失，正在安装..."
        pip3 install "$pkg" -q 2>/dev/null && \
            ok "已安装 $pkg" || { error "安装 $pkg 失败"; MISSING=1; }
    fi
done

# openssl
if command -v openssl &>/dev/null; then
    ok "openssl"
else
    error "openssl 未安装"
    MISSING=1
fi

# sqlite3
if command -v sqlite3 &>/dev/null; then
    ok "sqlite3"
else
    error "sqlite3 未安装"
    MISSING=1
fi

# Typeless installed
if [[ -d "/Applications/Typeless.app" ]]; then
    ok "Typeless 已安装"
else
    error "Typeless 未安装 (/Applications/Typeless.app 不存在)"
    MISSING=1
fi

# Typeless data dir
if [[ -d "$TYPELESS_DIR" ]]; then
    ok "Typeless 数据目录存在"
else
    error "Typeless 数据目录不存在，请至少运行过一次 Typeless"
    MISSING=1
fi

if [[ $MISSING -ne 0 ]]; then
    echo ""
    error "环境检查未通过，请解决上面的问题后重试。"
    exit 1
fi

echo ""
ok "环境检查全部通过"

# ── Step 1: Confirm old account ──────────────────────────────

banner "Step 1/6 — 确认旧账号"

echo "  首先，请确保 Typeless 当前登录的是你的${BOLD}旧账号${RESET}（要搬走数据的那个）。"
echo ""

CURRENT_EMAIL=$(get_email)
if [[ -n "$CURRENT_EMAIL" ]]; then
    echo -e "  当前登录的账号是: ${BOLD}${GREEN}$CURRENT_EMAIL${RESET}"
else
    warn "无法读取当前账号信息"
    echo "  请确认 Typeless 已登录并至少使用过一次。"
fi

if ! wait_for_yes "这是你要迁移数据的旧账号吗？"; then
    echo "  请先在 Typeless 中登录旧账号，然后重新运行此脚本。"
    exit 0
fi

# ── Step 2: Backup local data ────────────────────────────────

banner "Step 2/6 — 备份本地数据"

echo "  正在备份数据库、录音文件和设置..."
echo ""

TIMESTAMP=$(date +"%Y-%m-%d_%H-%M-%S")
DEST="$BACKUP_ROOT/$TIMESTAMP"
mkdir -p "$DEST"

# Database
if [[ -f "$TYPELESS_DIR/typeless.db" ]]; then
    sqlite3 "$TYPELESS_DIR/typeless.db" ".backup '$DEST/typeless.db'"
    RECORD_COUNT=$(sqlite3 "$DEST/typeless.db" "SELECT COUNT(*) FROM history;")
    ok "数据库: $RECORD_COUNT 条记录"
else
    RECORD_COUNT=0
    warn "没有找到数据库"
fi

# Recordings
if [[ -d "$TYPELESS_DIR/Recordings" ]]; then
    cp -r "$TYPELESS_DIR/Recordings" "$DEST/Recordings"
    OGG_COUNT=$(find "$DEST/Recordings" -name "*.ogg" 2>/dev/null | wc -l | tr -d ' ')
    ok "录音: $OGG_COUNT 个音频文件"
else
    OGG_COUNT=0
    mkdir -p "$DEST/Recordings"
    info "没有录音文件"
fi

# Configs
for f in app-settings.json app-storage.json app-onboarding.json user-data.json; do
    [[ -f "$TYPELESS_DIR/$f" ]] && cp "$TYPELESS_DIR/$f" "$DEST/$f"
done
[[ -f "$PREF_FILE" ]] && cp "$PREF_FILE" "$DEST/now.typeless.desktop.plist"
ok "配置文件已备份"

# Metadata
OLD_USER_ID=$(get_user_id)
cat > "$DEST/backup-meta.json" <<METAEOF
{
  "backup_time": "$TIMESTAMP",
  "source_email": "$CURRENT_EMAIL",
  "source_user_id": "$OLD_USER_ID",
  "record_count": $RECORD_COUNT
}
METAEOF

echo ""
info "备份位置: $DEST"

# ── Step 3: Backup dictionary ────────────────────────────────

banner "Step 3/6 — 备份云端词典"

echo "  词典数据存在 Typeless 的云端服务器上，需要通过 API 获取。"
echo ""

DICT_OUTPUT="$DEST/dictionary_backup.json"
if python3 "$SCRIPT_DIR/dictionary.py" backup -o "$DICT_OUTPUT" 2>/dev/null; then
    if [[ -f "$DICT_OUTPUT" ]]; then
        DICT_COUNT=$(python3 -c "import json; print(len(json.load(open('$DICT_OUTPUT')).get('data',{}).get('words',[])))" 2>/dev/null || echo "0")
        ok "词典: $DICT_COUNT 个自定义词"
    else
        info "词典为空，跳过"
        DICT_COUNT=0
    fi
else
    warn "词典备份失败（可能需要网络连接或代理）"
    info "如果你用了代理，试试: HTTPS_PROXY=http://127.0.0.1:7897 ./run.sh"
    DICT_COUNT=0
fi

# ── Step 4: Switch account ───────────────────────────────────

banner "Step 4/6 — 切换账号"

echo -e "  ${BOLD}现在需要你手动操作：${RESET}"
echo ""
echo "  1. 打开 Typeless"
echo "  2. 进入设置 → 登出当前账号"
echo "  3. 用新账号登录"
echo "  4. 等 Typeless 加载完成"
echo ""
echo -e "  ${DIM}提示: 新账号可以用另一个邮箱注册，或者用邮箱别名${RESET}"
echo -e "  ${DIM}     （比如 yourname+2@gmail.com）${RESET}"

wait_for_enter "切换完成后，按回车继续"

# Verify new account
NEW_EMAIL=$(get_email)
NEW_USER_ID=$(get_user_id)

if [[ -z "$NEW_USER_ID" ]]; then
    error "无法读取新账号信息。请确认已登录新账号。"
    echo ""
    echo "  登录后再按回车..."
    read -r
    NEW_EMAIL=$(get_email)
    NEW_USER_ID=$(get_user_id)

    if [[ -z "$NEW_USER_ID" ]]; then
        error "仍然无法读取账号信息，请检查 Typeless 是否正常运行。"
        exit 1
    fi
fi

if [[ "$OLD_USER_ID" == "$NEW_USER_ID" ]]; then
    error "新旧账号相同 ($CURRENT_EMAIL)，你还没有切换账号。"
    echo "  请先切换到新账号，然后重新运行此脚本。"
    exit 1
fi

echo -e "  旧账号: ${DIM}$CURRENT_EMAIL${RESET}"
echo -e "  新账号: ${BOLD}${GREEN}$NEW_EMAIL${RESET}"
echo ""
ok "账号已切换"

# ── Step 5: Migrate local data ───────────────────────────────

banner "Step 5/6 — 迁移本地数据"

echo "  正在把历史记录、录音和设置迁移到新账号..."
echo ""

# Quit Typeless
if pgrep -x "Typeless" > /dev/null 2>&1; then
    info "正在关闭 Typeless..."
    osascript -e 'quit app "Typeless"' 2>/dev/null || true
    sleep 2
    if pgrep -x "Typeless" > /dev/null 2>&1; then
        pkill -x "Typeless" 2>/dev/null || true
        sleep 1
    fi
    ok "Typeless 已关闭"
fi

# Safety backup
SAFETY_BACKUP="$BACKUP_ROOT/pre-migration_$(date +%Y-%m-%d_%H-%M-%S)"
mkdir -p "$SAFETY_BACKUP"
[[ -f "$TYPELESS_DIR/typeless.db" ]] && \
    sqlite3 "$TYPELESS_DIR/typeless.db" ".backup '$SAFETY_BACKUP/typeless.db'" 2>/dev/null || true
[[ -f "$TYPELESS_DIR/app-storage.json" ]] && \
    cp "$TYPELESS_DIR/app-storage.json" "$SAFETY_BACKUP/app-storage.json" 2>/dev/null || true
[[ -f "$DEVICE_CACHE" ]] && \
    cp "$DEVICE_CACHE" "$SAFETY_BACKUP/device.cache" 2>/dev/null || true
ok "安全备份已创建"

# Restore database
cp "$DEST/typeless.db" "$TYPELESS_DIR/typeless.db"
UPDATED=$(sqlite3 "$TYPELESS_DIR/typeless.db" \
    "UPDATE history SET user_id = '$NEW_USER_ID' WHERE user_id = '$OLD_USER_ID'; SELECT changes();")
ok "数据库: $UPDATED 条记录已迁移"

# Restore recordings
if [[ -d "$DEST/Recordings" ]]; then
    mkdir -p "$TYPELESS_DIR/Recordings"
    COPY_COUNT=0
    while IFS= read -r -d '' f; do
        FNAME=$(basename "$f")
        if [[ ! -f "$TYPELESS_DIR/Recordings/$FNAME" ]]; then
            cp "$f" "$TYPELESS_DIR/Recordings/$FNAME"
            ((COPY_COUNT++)) || true
        fi
    done < <(find "$DEST/Recordings" -name "*.ogg" -print0)
    ok "录音: $COPY_COUNT 个文件已复制"
fi

# Restore settings
if [[ -f "$DEST/app-settings.json" ]]; then
    cp "$DEST/app-settings.json" "$TYPELESS_DIR/app-settings.json"
    ok "设置已还原"
fi

PYTHONPATH="$SCRIPT_DIR" python3 - <<'PY' | while IFS= read -r line; do
from crypto_utils import reset_device_id

result = reset_device_id()
if result["removed"]:
    print(f"机器码已重置 ({len(result['removed'])} 项)")
else:
    print("未找到旧机器码缓存")
for err in result["errors"]:
    print(f"[WARN] {err}")
PY
    if [[ "$line" == "[WARN]"* ]]; then
        warn "${line#'[WARN] '}"
    else
        ok "$line"
    fi
done

# Restart Typeless
if [[ "${TYPELESS_SKIP_APP_RESTART:-}" == "1" ]]; then
    info "Typeless 重启已跳过"
else
    open -a Typeless
    info "Typeless 已重新启动"
fi

# ── Step 6: Import dictionary ────────────────────────────────

banner "Step 6/6 — 导入词典"

if [[ -f "$DICT_OUTPUT" ]] && [[ "$DICT_COUNT" -gt 0 ]]; then
    echo "  正在导入 $DICT_COUNT 个词到新账号..."
    echo ""

    # Wait a moment for Typeless to finish starting
    sleep 3
    PYTHONPATH="$SCRIPT_DIR" python3 - <<'PY' | while IFS= read -r line; do
import time
from crypto_utils import get_device_id

for _ in range(15):
    if get_device_id() != "UNKNOWN":
        print("机器码已就绪")
        break
    time.sleep(1)
else:
    print("[WARN] 尚未检测到新机器码，词典导入可能需要稍后重试")
PY
        if [[ "$line" == "[WARN]"* ]]; then
            warn "${line#'[WARN] '}"
        else
            ok "$line"
        fi
    done

    if python3 "$SCRIPT_DIR/dictionary.py" import "$DICT_OUTPUT" 2>&1 | while IFS= read -r line; do
        echo "  $line"
    done; then
        ok "词典导入完成"
    else
        warn "词典导入遇到问题"
        info "你可以稍后手动运行: python3 $SCRIPT_DIR/dictionary.py import $DICT_OUTPUT"
    fi
else
    info "没有词典数据需要导入，跳过"
fi

# ── Done! ────────────────────────────────────────────────────

echo ""
echo -e "${GREEN}${BOLD}"
echo "  ╔══════════════════════════════════════════════╗"
echo "  ║              迁移完成！                      ║"
echo "  ╚══════════════════════════════════════════════╝"
echo -e "${RESET}"
echo "  迁移摘要:"
echo -e "    历史记录  ${BOLD}$UPDATED${RESET} 条"
echo -e "    录音文件  ${BOLD}${OGG_COUNT}${RESET} 个"
echo -e "    词典      ${BOLD}${DICT_COUNT}${RESET} 个词"
echo ""
echo -e "  ${DIM}备份位置:   $DEST${RESET}"
echo -e "  ${DIM}安全备份:   $SAFETY_BACKUP${RESET}"
echo ""
echo "  打开 Typeless 检查一下数据是否正常显示吧。"
echo ""
