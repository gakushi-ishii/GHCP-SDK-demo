"""トークン暗号化ユーティリティ

GitHub OAuth トークンを AES-256-GCM で暗号化・復号する。
Route Atlas の crypto.ts と同等の実装。
"""

import base64
import hashlib
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

IV_LENGTH = 12  # 96-bit IV (AES-GCM 推奨)
KEY_LENGTH = 32  # 256-bit key

_cached_key: bytes | None = None
_cached_secret: str | None = None


def _get_secret() -> str:
    """暗号化キーの元となるシークレットを取得"""
    secret = os.getenv("SESSION_SECRET_KEY", "")
    if not secret:
        secret = "default-dev-secret-key"
    return secret


def _derive_key(secret: str) -> bytes:
    """シークレットから AES-256 キーを PBKDF2 で導出"""
    global _cached_key, _cached_secret
    if _cached_key is not None and _cached_secret == secret:
        return _cached_key

    key = hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        b"ghcp-sdk-demo-salt",
        iterations=100_000,
        dklen=KEY_LENGTH,
    )
    _cached_key = key
    _cached_secret = secret
    return key


def encrypt_token(plaintext: str) -> str:
    """トークンを AES-256-GCM で暗号化し、base64 エンコードした文字列を返す

    フォーマット: base64(iv):base64(ciphertext+tag)
    """
    key = _derive_key(_get_secret())
    iv = secrets.token_bytes(IV_LENGTH)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(iv, plaintext.encode("utf-8"), None)

    iv_b64 = base64.b64encode(iv).decode("ascii")
    ct_b64 = base64.b64encode(ciphertext).decode("ascii")
    return f"{iv_b64}:{ct_b64}"


def decrypt_token(encrypted: str) -> str:
    """暗号化されたトークンを復号する

    Raises:
        ValueError: フォーマットが不正な場合
        cryptography.exceptions.InvalidTag: 復号に失敗した場合
    """
    parts = encrypted.split(":")
    if len(parts) != 2:
        raise ValueError("Invalid encrypted token format")

    iv = base64.b64decode(parts[0])
    ciphertext = base64.b64decode(parts[1])

    key = _derive_key(_get_secret())
    aesgcm = AESGCM(key)
    plaintext = aesgcm.decrypt(iv, ciphertext, None)
    return plaintext.decode("utf-8")
