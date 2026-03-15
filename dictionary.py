#!/usr/bin/env python3
"""
Backup and import Typeless dictionary words via the cloud API.

Usage:
    python3 dictionary.py backup [--output PATH]
    python3 dictionary.py import <backup_json_path>

Dictionary words are stored server-side only and cannot be migrated
by copying local files. This script reverse-engineers the app's API
signing protocol to make authenticated requests.
"""

import argparse
import json
import os
import sys
import time

import requests

from crypto_utils import (
    API_BASE,
    TYPELESS_DIR,
    build_security_headers,
    decrypt_user_data,
    get_device_id,
)


def get_proxy():
    """Return proxy dict if HTTPS_PROXY is set, else None."""
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        return {"https": proxy}
    return None


def backup_dictionary(output_path=None):
    """Fetch all dictionary words from the current account and save to JSON."""
    user = decrypt_user_data()
    token = user["refresh_token"]
    user_id = user["user_id"]
    device_id = get_device_id()
    proxy = get_proxy()

    print(f"Account: {user['email']}")
    print(f"User ID: {user_id}")

    all_words = []
    offset = 0
    page_size = 200

    while True:
        headers = build_security_headers(
            "/user/dictionary/list", user_id, token, device_id
        )
        resp = requests.get(
            f"{API_BASE}/user/dictionary/list?size={page_size}&offset={offset}",
            headers=headers,
            proxies=proxy,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("status") != "OK":
            print(f"Error: {data}", file=sys.stderr)
            sys.exit(1)

        words = data["data"].get("words", [])
        total = data["data"].get("total_count", 0)
        all_words.extend(words)

        print(f"  Fetched {len(all_words)}/{total} words...")

        if len(all_words) >= total or len(words) == 0:
            break
        offset += page_size

    if not all_words:
        print("Dictionary is empty, nothing to backup.")
        return

    # Determine output path
    if output_path is None:
        # Find latest backup dir or use current dir
        backup_root = os.path.expanduser("~/Backups/typeless")
        if os.path.isdir(backup_root):
            dirs = sorted(os.listdir(backup_root), reverse=True)
            if dirs:
                output_path = os.path.join(
                    backup_root, dirs[0], "dictionary_backup.json"
                )
        if output_path is None:
            output_path = "dictionary_backup.json"

    result = {
        "status": "OK",
        "msg": "success",
        "data": {
            "words": all_words,
            "total_count": len(all_words),
        },
        "backup_email": user["email"],
        "backup_user_id": user_id,
        "backup_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"\nSaved {len(all_words)} words to {output_path}")


def import_dictionary(backup_path):
    """Import dictionary words from a backup JSON into the current account."""
    if not os.path.isfile(backup_path):
        print(f"Error: file not found: {backup_path}", file=sys.stderr)
        sys.exit(1)

    with open(backup_path) as f:
        backup = json.load(f)

    words = backup.get("data", {}).get("words", [])
    if not words:
        print("No words found in backup file.")
        return

    user = decrypt_user_data()
    token = user["refresh_token"]
    user_id = user["user_id"]
    device_id = get_device_id()
    proxy = get_proxy()

    print(f"Account:    {user['email']}")
    print(f"User ID:    {user_id}")
    print(f"Words:      {len(words)}")

    if backup.get("backup_user_id") == user_id:
        print(
            "\nWarning: backup and current account have the same user_id. "
            "Words may already exist."
        )

    print()

    success = 0
    failed = []
    for i, word in enumerate(words, 1):
        headers = build_security_headers(
            "/user/dictionary/add", user_id, token, device_id
        )
        body = {
            "term": word["term"],
            "lang": word["lang"],
            "category": word["category"],
        }
        try:
            resp = requests.post(
                f"{API_BASE}/user/dictionary/add",
                json=body,
                headers=headers,
                proxies=proxy,
                timeout=15,
            )
            resp_data = resp.json()
            if resp_data.get("status") == "OK":
                success += 1
                print(f"  [{i:3d}] + {word['term']}")
            else:
                failed.append(word["term"])
                print(f"  [{i:3d}] x {word['term']}: {resp.text[:100]}")
        except Exception as e:
            failed.append(word["term"])
            print(f"  [{i:3d}] x {word['term']}: {e}")
        time.sleep(0.15)

    print(f"\nResult: {success}/{len(words)} words imported")
    if failed:
        print(f"Failed: {failed}")

    # Verify
    time.sleep(1)
    headers = build_security_headers(
        "/user/dictionary/list", user_id, token, device_id
    )
    resp = requests.get(
        f"{API_BASE}/user/dictionary/list?size=1&offset=0",
        headers=headers,
        proxies=proxy,
        timeout=15,
    )
    count = resp.json().get("data", {}).get("total_count", "?")
    print(f"Verification: {count} words in account dictionary")


def main():
    parser = argparse.ArgumentParser(
        description="Backup and import Typeless dictionary words"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    bp = sub.add_parser("backup", help="Backup dictionary from current account")
    bp.add_argument("--output", "-o", help="Output JSON file path")

    ip = sub.add_parser("import", help="Import dictionary into current account")
    ip.add_argument("backup_file", help="Path to dictionary_backup.json")

    args = parser.parse_args()

    if args.command == "backup":
        backup_dictionary(args.output)
    elif args.command == "import":
        import_dictionary(args.backup_file)


if __name__ == "__main__":
    main()
