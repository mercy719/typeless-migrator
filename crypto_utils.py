"""
Shared encryption and signing utilities for Typeless data migration.

Handles:
- Decrypting electron-store's user-data.json (AES-256-CBC with double PBKDF2)
- Generating API security headers (HMAC-SHA1 + CryptoJS AES)
"""

import base64
import getpass
import hashlib
import hmac as hmaclib
import json
import os
import platform
import random
import shutil
import socket
import subprocess
import time

# ── API signing constants ────────────────────────────────────────────
#
# Validated with Typeless 1.4.1. The official mac_1.4.1 header profile is
# rejected from Python requests by Typeless' TLS/client checks, while this
# compatibility profile remains accepted by the dictionary API.

HMAC_KEY = "9088eaec863c54571b4f28f6535b5f2526be3f5015791e659e4bdb31"
AES_PASSWORD = "46d40fe4218b857cae25f9c01c2664a98833fc69a0fda798c709fd1f"
APP_VERSION = "mac_1.3.0"
ENV = "prod"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Typeless/1.3.0 Chrome/130.0.6723.191 Electron/33.4.11 Safari/537.36"
)
CLIENT_URL = (
    "file:///Applications/Typeless.app/Contents/Resources/"
    "app.asar/dist/renderer/hub.html"
)
API_BASE = "https://api.typeless.com"
TYPELESS_DIR = os.path.expanduser("~/Library/Application Support/Typeless")
DEVICE_CACHE_PATH = os.path.expanduser(
    "~/Library/Application Support/now.typeless.desktop/device.cache"
)
DEVICE_KEYCHAIN_ENTRIES = (
    ("now.typeless.desktop.deviceIdentifier", None),
    ("now.typeless.desktop", ".deviceIdentifier"),
)


# ── electron-store decryption ────────────────────────────────────────


def _pkcs7_pad(data, block_size=16):
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


def _pkcs7_unpad(data, block_size=16):
    if not data:
        raise ValueError("empty decrypted payload")
    pad_len = data[-1]
    if pad_len < 1 or pad_len > block_size:
        raise ValueError("invalid PKCS#7 padding")
    if data[-pad_len:] != bytes([pad_len]) * pad_len:
        raise ValueError("invalid PKCS#7 padding")
    return data[:-pad_len]


def _openssl_aes_256_cbc(data, key, iv, decrypt=False):
    openssl = shutil.which("openssl") or "/usr/bin/openssl"
    if not os.path.exists(openssl):
        raise RuntimeError("openssl is required but was not found")

    cmd = [
        openssl,
        "enc",
        "-aes-256-cbc",
        "-K",
        key.hex(),
        "-iv",
        iv.hex(),
        "-nopad",
    ]
    if decrypt:
        cmd.insert(2, "-d")

    result = subprocess.run(cmd, input=data, capture_output=True)
    if result.returncode != 0:
        err = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"openssl AES failed: {err}")
    return result.stdout


def _current_encryption_key(app_name="Typeless"):
    # Apple Silicon = "darwin-arm64", Intel Mac = "darwin-x64"
    arch = "arm64" if platform.machine() == "arm64" else "x64"
    platform_str = f"darwin-{arch}"
    platform_hash = hashlib.sha256(platform_str.encode()).hexdigest()
    return hashlib.pbkdf2_hmac(
        "sha256",
        (platform_hash + app_name).encode(),
        b"typeless-user-service",
        10000,
        32,
    )


def _legacy_encryption_key(app_name="Typeless"):
    arch = "arm64" if platform.machine() == "arm64" else "x64"
    platform_hash = hashlib.sha256(
        f"{socket.gethostname()}-darwin-{arch}-{getpass.getuser()}".encode()
    ).hexdigest()
    return hashlib.pbkdf2_hmac(
        "sha256",
        (platform_hash + app_name).encode(),
        b"electron-user-service",
        10000,
        32,
    )


def _decrypt_electron_store(raw, encryption_key):
    if len(raw) < 18 or raw[16:17] != b":":
        raise ValueError("unexpected user-data.json format")

    iv = raw[:16]
    # Replicate Node.js Buffer.toString('utf-8') behavior:
    # invalid bytes become U+FFFD (3-byte UTF-8 sequence)
    iv_salt = iv.decode("utf-8", errors="replace").encode("utf-8")
    password = hashlib.pbkdf2_hmac(
        "sha512", encryption_key, iv_salt, 10000, 32
    )
    decrypted = _openssl_aes_256_cbc(raw[17:], password, iv, decrypt=True)
    return json.loads(_pkcs7_unpad(decrypted).decode("utf-8"))


def decrypt_user_data():
    """Decrypt user-data.json and return the parsed userData dict.

    Returns dict with keys: email, access_token, refresh_token, user_id, login_time
    """
    path = os.path.join(TYPELESS_DIR, "user-data.json")
    with open(path, "rb") as f:
        raw = f.read()

    errors = []
    for key in (_current_encryption_key(), _legacy_encryption_key()):
        try:
            decrypted = _decrypt_electron_store(raw, key)
            return json.loads(decrypted["userData"])
        except Exception as exc:
            errors.append(str(exc))

    raise RuntimeError(
        "Could not decrypt Typeless user-data.json. Last error: "
        f"{errors[-1] if errors else 'unknown'}"
    )


# ── CryptoJS-compatible AES encryption ───────────────────────────────


def _evp_bytes_to_key(password_bytes, salt, key_len=32, iv_len=16):
    """OpenSSL EVP_BytesToKey (MD5-based key derivation)."""
    d = b""
    d_i = b""
    while len(d) < key_len + iv_len:
        d_i = hashlib.md5(d_i + password_bytes + salt).digest()
        d += d_i
    return d[:key_len], d[key_len : key_len + iv_len]


def cryptojs_aes_encrypt(plaintext, password):
    """Encrypt like CryptoJS.AES.encrypt(plaintext, password).toString().

    Output format: base64("Salted__" + 8-byte salt + ciphertext)
    """
    salt = os.urandom(8)
    key, iv = _evp_bytes_to_key(password.encode(), salt)
    ciphertext = _openssl_aes_256_cbc(_pkcs7_pad(plaintext.encode()), key, iv)
    return base64.b64encode(b"Salted__" + salt + ciphertext).decode()


# ── API security header generation ───────────────────────────────────


def get_device_id():
    """Read the device ID from app-storage.json or generate a fallback."""
    try:
        with open(DEVICE_CACHE_PATH) as f:
            device_id = f.read().strip()
        if device_id:
            return device_id
    except OSError:
        pass

    storage_path = os.path.join(TYPELESS_DIR, "app-storage.json")
    try:
        with open(storage_path) as f:
            data = json.load(f)
        # Device ID may be stored in various locations
        device_id = data.get("TYPELESS_DEVICE_ID", "")
        if device_id:
            return device_id
    except (FileNotFoundError, json.JSONDecodeError):
        pass

    # Try reading older keychain layouts.
    for service, account in DEVICE_KEYCHAIN_ENTRIES:
        cmd = ["security", "find-generic-password", "-s", service]
        if account:
            cmd.extend(["-a", account])
        cmd.append("-w")
        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except FileNotFoundError:
            pass

    return "UNKNOWN"


def reset_device_id(include_keychain=None):
    """Remove Typeless device identifiers so the app regenerates a new one.

    Returns a dict with removed, missing, and errors lists. Set
    TYPELESS_SKIP_KEYCHAIN_RESET=1 to skip Keychain deletion in tests.
    """
    if include_keychain is None:
        include_keychain = os.environ.get("TYPELESS_SKIP_KEYCHAIN_RESET") != "1"

    result = {"removed": [], "missing": [], "errors": []}

    try:
        os.remove(DEVICE_CACHE_PATH)
        result["removed"].append("device.cache")
    except FileNotFoundError:
        result["missing"].append("device.cache")
    except OSError as exc:
        result["errors"].append(f"device.cache: {exc}")

    storage_path = os.path.join(TYPELESS_DIR, "app-storage.json")
    try:
        with open(storage_path) as f:
            data = json.load(f)
        if "TYPELESS_DEVICE_ID" in data:
            del data["TYPELESS_DEVICE_ID"]
            with open(storage_path, "w") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.write("\n")
            result["removed"].append("app-storage TYPELESS_DEVICE_ID")
        else:
            result["missing"].append("app-storage TYPELESS_DEVICE_ID")
    except FileNotFoundError:
        result["missing"].append("app-storage.json")
    except (OSError, json.JSONDecodeError) as exc:
        result["errors"].append(f"app-storage.json: {exc}")

    if not include_keychain:
        result["missing"].append("Keychain skipped")
        return result

    if not shutil.which("security"):
        result["missing"].append("Keychain security CLI")
        return result

    for service, account in DEVICE_KEYCHAIN_ENTRIES:
        label = f"Keychain {service}"
        cmd = ["security", "delete-generic-password", "-s", service]
        if account:
            cmd.extend(["-a", account])
            label += f" ({account})"
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True)
        except OSError as exc:
            result["errors"].append(f"{label}: {exc}")
            continue

        if proc.returncode == 0:
            result["removed"].append(label)
        elif "could not be found" in proc.stderr.lower():
            result["missing"].append(label)
        else:
            err = proc.stderr.strip() or f"exit {proc.returncode}"
            result["errors"].append(f"{label}: {err}")

    return result


def build_security_headers(path, user_id, auth_token, device_id=None):
    """Build the full set of HTTP headers including security signing.

    Args:
        path: API path (e.g., "/user/dictionary/add")
        user_id: The user's UUID
        auth_token: Bearer token (refresh_token)
        device_id: Optional device UUID; auto-detected if not provided

    Returns:
        dict of HTTP headers ready for requests
    """
    if device_id is None:
        device_id = get_device_id()

    timestamp = int(time.time() * 1000)
    version = APP_VERSION.split("-")[0]

    # HMAC-SHA1 signing
    sign_str = f"{timestamp}:{version}:{path}:{user_id}"
    sha1_secret_key = f"{timestamp}:{HMAC_KEY}"
    sha1_hash = hmaclib.new(
        sha1_secret_key.encode(), sign_str.encode(), hashlib.sha1
    ).hexdigest()

    # X-Authorization encrypted payload
    x_auth_data = {
        "X-Env": ENV,
        "X-Client-Domain": CLIENT_URL,
        "X-Client-Path": CLIENT_URL,
        "X-Random": str(random.randint(100000, 999999)),
        "t": timestamp,
        "p": sha1_hash,
        "d": device_id,
        "3c86e26ccbb7274f752e7d868a1541ebfb7f37e7": {"a": ""},
    }
    x_authorization = cryptojs_aes_encrypt(
        json.dumps(x_auth_data, separators=(",", ":")), AES_PASSWORD
    )

    return {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "X-App-Version": APP_VERSION,
        "X-Authorization": x_authorization,
        "X-Browser-Major": "130",
        "X-Browser-Name": "Chrome",
        "X-Browser-Version": "130.0.6723.191",
        "User-Agent": USER_AGENT,
    }
