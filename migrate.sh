#!/usr/bin/env bash
# Migrate backed-up Typeless data to the currently logged-in account
#
# Prerequisites:
#   1. Run backup.sh on the old account
#   2. Log out of old account, log into new account in Typeless
#
# Usage: ./migrate.sh <backup_directory>

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TYPELESS_DIR="$HOME/Library/Application Support/Typeless"
DEVICE_CACHE="$HOME/Library/Application Support/now.typeless.desktop/device.cache"

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <backup_directory>"
    echo "  e.g. $0 ~/Backups/typeless/2026-03-15_10-00-00"
    exit 1
fi

BACKUP_DIR="${1%/}"

if [[ ! -d "$BACKUP_DIR" ]]; then
    echo "[ERROR] Backup directory not found: $BACKUP_DIR"
    exit 1
fi

if [[ ! -f "$BACKUP_DIR/backup-meta.json" ]]; then
    echo "[ERROR] Not a valid Typeless backup (missing backup-meta.json)"
    exit 1
fi

# Read backup metadata
OLD_USER_ID=$(python3 -c "import json; print(json.load(open('$BACKUP_DIR/backup-meta.json'))['source_user_id'])")
OLD_EMAIL=$(python3 -c "import json; print(json.load(open('$BACKUP_DIR/backup-meta.json'))['source_email'])")
RECORD_COUNT=$(python3 -c "import json; print(json.load(open('$BACKUP_DIR/backup-meta.json'))['record_count'])")

# Read new account info
if [[ ! -f "$TYPELESS_DIR/app-storage.json" ]]; then
    echo "[ERROR] app-storage.json not found. Log into the new account in Typeless first."
    exit 1
fi

NEW_USER_ID=$(python3 -c "
import json
data = json.load(open('$TYPELESS_DIR/app-storage.json'))
print(data.get('userData', {}).get('user_id', ''))
")

NEW_EMAIL=$(python3 -c "
import json
data = json.load(open('$TYPELESS_DIR/app-storage.json'))
print(data.get('userData', {}).get('email', 'unknown'))
")

if [[ -z "$NEW_USER_ID" ]]; then
    echo "[ERROR] Cannot read new account user_id. Log into Typeless first."
    exit 1
fi

if [[ "$OLD_USER_ID" == "$NEW_USER_ID" ]]; then
    echo "[ERROR] Old and new accounts have the same user_id ($OLD_USER_ID). Nothing to migrate."
    exit 1
fi

echo "================================================"
echo "  Typeless Account Migration"
echo "================================================"
echo "  From:     $OLD_EMAIL ($OLD_USER_ID)"
echo "  To:       $NEW_EMAIL ($NEW_USER_ID)"
echo "  Records:  $RECORD_COUNT"
echo "================================================"
echo ""
echo "[WARNING] This will overwrite the local database with backup data."
echo ""
read -r -p "Continue? (type 'yes'): " CONFIRM
if [[ "$CONFIRM" != "yes" ]]; then
    echo "Cancelled."
    exit 0
fi

# 1. Quit Typeless
echo ""
echo "[1/6] Quitting Typeless..."
if pgrep -x "Typeless" > /dev/null 2>&1; then
    osascript -e 'quit app "Typeless"' 2>/dev/null || true
    sleep 2
    if pgrep -x "Typeless" > /dev/null 2>&1; then
        pkill -x "Typeless" 2>/dev/null || true
        sleep 1
    fi
    echo "      done"
else
    echo "      not running, skipped"
fi

# 2. Safety backup of current state
SAFETY_BACKUP="$HOME/Backups/typeless/pre-migration_$(date +%Y-%m-%d_%H-%M-%S)"
echo "[2/6] Safety backup to: $SAFETY_BACKUP"
mkdir -p "$SAFETY_BACKUP"
[[ -f "$TYPELESS_DIR/typeless.db" ]] && \
    sqlite3 "$TYPELESS_DIR/typeless.db" ".backup '$SAFETY_BACKUP/typeless.db'" 2>/dev/null || true
[[ -d "$TYPELESS_DIR/Recordings" ]] && \
    cp -r "$TYPELESS_DIR/Recordings" "$SAFETY_BACKUP/Recordings" 2>/dev/null || true
[[ -f "$TYPELESS_DIR/app-storage.json" ]] && \
    cp "$TYPELESS_DIR/app-storage.json" "$SAFETY_BACKUP/app-storage.json" 2>/dev/null || true
[[ -f "$DEVICE_CACHE" ]] && \
    cp "$DEVICE_CACHE" "$SAFETY_BACKUP/device.cache" 2>/dev/null || true
echo "      done"

# 3. Restore database and update user_id
echo "[3/6] Restoring database and updating user_id..."
cp "$BACKUP_DIR/typeless.db" "$TYPELESS_DIR/typeless.db"

UPDATED=$(sqlite3 "$TYPELESS_DIR/typeless.db" \
    "UPDATE history SET user_id = '$NEW_USER_ID' WHERE user_id = '$OLD_USER_ID'; SELECT changes();")

echo "      updated $UPDATED records"

VERIFY=$(sqlite3 "$TYPELESS_DIR/typeless.db" \
    "SELECT COUNT(*) FROM history WHERE user_id = '$NEW_USER_ID';")
echo "      verified: $VERIFY records belong to new account"

# 4. Restore recordings
echo "[4/6] Restoring recordings..."
if [[ -d "$BACKUP_DIR/Recordings" ]]; then
    mkdir -p "$TYPELESS_DIR/Recordings"
    OGG_COUNT=0
    while IFS= read -r -d '' f; do
        FNAME=$(basename "$f")
        if [[ ! -f "$TYPELESS_DIR/Recordings/$FNAME" ]]; then
            cp "$f" "$TYPELESS_DIR/Recordings/$FNAME"
            ((OGG_COUNT++)) || true
        fi
    done < <(find "$BACKUP_DIR/Recordings" -name "*.ogg" -print0)
    echo "      copied $OGG_COUNT new audio files"
else
    echo "      [WARN] No Recordings in backup, skipped"
fi

# 5. Restore settings
echo "[5/6] Restoring settings..."
if [[ -f "$BACKUP_DIR/app-settings.json" ]]; then
    cp "$BACKUP_DIR/app-settings.json" "$TYPELESS_DIR/app-settings.json"
    echo "      restored app-settings.json"
else
    echo "      [WARN] No app-settings.json in backup, skipped"
fi

# 6. Reset device ID
echo "[6/6] Resetting device ID..."
PYTHONPATH="$SCRIPT_DIR" python3 - <<'PY'
from crypto_utils import reset_device_id

result = reset_device_id()
if result["removed"]:
    print(f"      reset {len(result['removed'])} device identifier item(s)")
else:
    print("      no existing device identifier found")
for err in result["errors"]:
    print(f"      [WARN] {err}")
PY

# Restart
echo ""
echo "================================================"
echo "  Migration complete!"
echo ""
echo "  Records migrated: $UPDATED"
echo "  Safety backup:    $SAFETY_BACKUP"
echo ""
echo "  Restarting Typeless..."
echo "================================================"

if [[ "${TYPELESS_SKIP_APP_RESTART:-}" == "1" ]]; then
    echo "  Restart skipped"
else
    open -a Typeless
fi

echo ""
echo "  To migrate dictionary words, run:"
echo "  python3 dictionary.py import <path/to/dictionary_backup.json>"
