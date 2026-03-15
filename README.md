# Typeless Migrator

Backup and migrate [Typeless](https://typeless.com) account data between accounts on the same machine.

Typeless is an Electron-based voice-to-text dictation app. It does not provide built-in data export or account migration features. This tool fills that gap.

## What it migrates

| Data | Method | Details |
|------|--------|---------|
| History records | SQLite `user_id` update | All transcription records |
| Audio recordings | File copy | `.ogg` files in `Recordings/` |
| App settings | File copy | Keyboard shortcuts, mic config, etc. |
| Dictionary | API with signed requests | Custom words (cloud-only, not stored locally) |

## Prerequisites

- macOS (tested on macOS 15 Sequoia)
- Python 3.9+
- Typeless desktop app installed
- `sqlite3` CLI (pre-installed on macOS)

Install Python dependencies:

```bash
pip install pycryptodome gmssl requests
```

## Quick start (recommended)

Run the interactive guide — it walks you through every step:

```bash
git clone https://github.com/mercy719/typeless-migrator.git
cd typeless-migrator
./run.sh
```

That's it. The script will check dependencies, back up your data, prompt you to switch accounts, and migrate everything automatically.

## Manual usage

If you prefer to run each step yourself:

### 1. Backup current account

While logged into the **old** account:

```bash
./backup.sh
```

This creates a timestamped backup in `~/Backups/typeless/` containing the database, audio files, configs, and metadata.

### 2. Backup dictionary (cloud data)

Still logged into the **old** account:

```bash
python3 dictionary.py backup
```

Saves dictionary words to `dictionary_backup.json` in the backup directory.

### 3. Switch accounts

1. Open Typeless, log out of the old account
2. Log into the new account
3. Wait for the app to finish loading

### 4. Migrate local data

```bash
./migrate.sh ~/Backups/typeless/<timestamp>
```

This restores history records, audio files, and settings to the new account.

### 5. Import dictionary to new account

```bash
python3 dictionary.py import ~/Backups/typeless/<timestamp>/dictionary_backup.json
```

## How it works

### Local data

Typeless stores local data in `~/Library/Application Support/Typeless/`:
- `typeless.db` — SQLite database with a `history` table. Each row has a `user_id` column.
- `Recordings/` — `.ogg` audio files referenced by database records.
- `app-settings.json` — Keyboard shortcuts, microphone settings, etc.
- `user-data.json` — Encrypted (AES-256-CBC) auth tokens via `electron-store`.

Migration works by replacing the `user_id` in all history records with the new account's `user_id`.

### Dictionary (cloud-only)

Dictionary words are stored server-side and not present in any local file. The `dictionary.py` script:

1. Decrypts `user-data.json` to extract auth tokens (double PBKDF2 + AES-256-CBC)
2. Generates API security headers matching the app's signing protocol:
   - HMAC-SHA1 request signing
   - SM3 hash for tamper detection
   - CryptoJS-compatible AES encryption for the `X-Authorization` header
3. Calls the Typeless API (`/user/dictionary/list`, `/user/dictionary/add`)

### Encryption details

`user-data.json` uses Electron's `electron-store` (conf v13) encryption:

```
Encryption key = PBKDF2-SHA256(SHA256("darwin-arm64").hex() + "Typeless", "typeless-user-service", 10000, 32)
Per-value key   = PBKDF2-SHA512(encryption_key, IV.toString('utf-8'), 10000, 32)
Format          = [16-byte IV] + ':' + [AES-256-CBC ciphertext]
```

## File structure

```
typeless-migrator/
├── run.sh             # Interactive guide (start here!)
├── backup.sh          # Backup local data (DB, audio, configs)
├── migrate.sh         # Migrate local data to new account
├── dictionary.py      # Backup & import dictionary (cloud API)
├── crypto_utils.py    # Shared encryption/signing utilities
└── README.md
```

## Limitations

- macOS only (data paths are macOS-specific)
- Tested with Typeless v1.0.4
- API signing keys are extracted from the app bundle and may change with updates
- Requires the Typeless app to be installed (reads keys from `app.asar`)
- If you use a proxy (e.g., Clash), set `HTTPS_PROXY` environment variable

## License

MIT
