#!/usr/bin/env bash
# Backup current Typeless account's local data
# Usage: ./backup.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TYPELESS_DIR="$HOME/Library/Application Support/Typeless"
PREF_FILE="$HOME/Library/Preferences/now.typeless.desktop.plist"
BACKUP_ROOT="$HOME/Backups/typeless"
TIMESTAMP=$(date +"%Y-%m-%d_%H-%M-%S")
DEST="$BACKUP_ROOT/$TIMESTAMP"

if [[ ! -f "$TYPELESS_DIR/typeless.db" ]]; then
    echo "[ERROR] typeless.db not found. Is Typeless installed?"
    exit 1
fi

# Read current account info
CURRENT_USER_ID=$(python3 "$SCRIPT_DIR/db_utils.py" first-user-id "$TYPELESS_DIR/typeless.db" 2>/dev/null || echo "unknown")

CURRENT_EMAIL=$(python3 -c "
import json
try:
    data = json.load(open('$TYPELESS_DIR/app-storage.json'))
    print(data.get('userData', {}).get('email', 'unknown'))
except:
    print('unknown')
" 2>/dev/null || echo "unknown")

echo "================================================"
echo "  Typeless Backup"
echo "================================================"
echo "  Account:  $CURRENT_EMAIL"
echo "  User ID:  $CURRENT_USER_ID"
echo "  Target:   $DEST"
echo "================================================"
echo ""

if pgrep -x "Typeless" > /dev/null 2>&1; then
    echo "[INFO] Typeless is running. Using SQLite .backup for consistency."
fi

mkdir -p "$DEST"

# 1. Database
echo "[1/4] Backing up database..."
sqlite3 "$TYPELESS_DIR/typeless.db" ".backup '$DEST/typeless.db'"
RECORD_COUNT=$(python3 "$SCRIPT_DIR/db_utils.py" count "$DEST/typeless.db")
echo "      done ($RECORD_COUNT records)"

# 2. Audio files
echo "[2/4] Backing up recordings..."
if [[ -d "$TYPELESS_DIR/Recordings" ]]; then
    cp -r "$TYPELESS_DIR/Recordings" "$DEST/Recordings"
    OGG_COUNT=$(find "$DEST/Recordings" -name "*.ogg" | wc -l | tr -d ' ')
    echo "      done ($OGG_COUNT audio files)"
else
    mkdir -p "$DEST/Recordings"
    echo "      [WARN] No Recordings directory, skipped"
fi

# 3. Config files
echo "[3/4] Backing up config files..."
for f in app-settings.json app-storage.json app-onboarding.json user-data.json; do
    [[ -f "$TYPELESS_DIR/$f" ]] && cp "$TYPELESS_DIR/$f" "$DEST/$f"
done
[[ -f "$PREF_FILE" ]] && cp "$PREF_FILE" "$DEST/now.typeless.desktop.plist"
echo "      done"

# 4. Metadata
echo "[4/4] Writing backup metadata..."
cat > "$DEST/backup-meta.json" <<EOF
{
  "backup_time": "$TIMESTAMP",
  "source_email": "$CURRENT_EMAIL",
  "source_user_id": "$CURRENT_USER_ID",
  "record_count": $RECORD_COUNT
}
EOF
echo "      done"

echo ""
echo "================================================"
echo "  Backup complete: $DEST"
echo ""
echo "  Next steps:"
echo "  1. python3 dictionary.py backup"
echo "  2. Log out, log into new account in Typeless"
echo "  3. ./migrate.sh \"$DEST\""
echo "  4. python3 dictionary.py import \"$DEST/dictionary_backup.json\""
echo "================================================"
