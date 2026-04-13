"""
Shared encryption and signing utilities for Typeless data migration.

Handles:
- Decrypting electron-store's user-data.json (AES-256-CBC with double PBKDF2)
- Generating API security headers (HMAC-SHA1 + SM3 + CryptoJS AES)
"""

import base64
import hashlib
import hmac as hmaclib
import json
import os
import platform
import random
import time

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from gmssl import sm3

# ── App constants (extracted from Typeless v1.2.0 renderer bundle) ──

HMAC_KEY = "4c8d67604bb85af820522032c32eca1017c6077c6d878db61245e54d"
AES_PASSWORD = "7b236f6eefcca055922898584f1fc9826855e810611a965392e925ae"
APP_VERSION = "mac_1.2.0"
ENV = "prod"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Typeless/1.2.0 Chrome/130.0.6723.191 Electron/33.4.11 Safari/537.36"
)
CLIENT_URL = (
    "file:///Applications/Typeless.app/Contents/Resources/"
    "app.asar/dist/renderer/hub.html"
)
API_BASE = "https://api.typeless.com"
TYPELESS_DIR = os.path.expanduser("~/Library/Application Support/Typeless")


# ── electron-store decryption ────────────────────────────────────────


def decrypt_user_data():
    """Decrypt user-data.json and return the parsed userData dict.

    Returns dict with keys: email, access_token, refresh_token, user_id, login_time
    """
    # Derive the master encryption key (same for all users on this platform)
    # Apple Silicon = "darwin-arm64", Intel Mac = "darwin-x64"
    arch = "arm64" if platform.machine() == "arm64" else "x64"
    platform_str = f"darwin-{arch}"
    platform_hash = hashlib.sha256(platform_str.encode()).hexdigest()
    encryption_key = hashlib.pbkdf2_hmac(
        "sha256",
        (platform_hash + "Typeless").encode(),
        b"typeless-user-service",
        10000,
        32,
    )

    path = os.path.join(TYPELESS_DIR, "user-data.json")
    with open(path, "rb") as f:
        raw = f.read()

    iv = raw[:16]
    # Replicate Node.js Buffer.toString('utf-8') behavior:
    # invalid bytes become U+FFFD (3-byte UTF-8 sequence)
    iv_salt = iv.decode("utf-8", errors="replace").encode("utf-8")

    password = hashlib.pbkdf2_hmac("sha512", encryption_key, iv_salt, 10000, 32)
    cipher = AES.new(password, AES.MODE_CBC, iv)
    decrypted = json.loads(unpad(cipher.decrypt(raw[17:]), 16).decode("utf-8"))
    return json.loads(decrypted["userData"])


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
    cipher = AES.new(key, AES.MODE_CBC, iv)
    ciphertext = cipher.encrypt(pad(plaintext.encode(), 16))
    return base64.b64encode(b"Salted__" + salt + ciphertext).decode()


# ── API security header generation ───────────────────────────────────


def get_device_id():
    """Read the device ID from app-storage.json or generate a fallback."""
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

    # Try reading from the running app via security keychain
    import subprocess

    try:
        result = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-s",
                "now.typeless.desktop.deviceIdentifier",
                "-w",
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except FileNotFoundError:
        pass

    return "UNKNOWN"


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

    # SM3 hash
    sm3_input = f"{timestamp}:{sha1_hash}:{HMAC_KEY}"
    sm3_sign = sm3.sm3_hash(list(sm3_input.encode()))

    # X-Authorization encrypted payload
    x_auth_data = {
        "X-Env": ENV,
        "X-Client-Domain": CLIENT_URL,
        "X-Client-Path": CLIENT_URL,
        "X-Random": str(random.randint(100000, 999999)),
        "t": timestamp,
        "p": sm3_sign,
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
