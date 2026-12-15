from __future__ import annotations

import os

from Crypto.Cipher import AES
from Crypto.Hash import CMAC

GCM_NONCE_BYTES = 12
GCM_TAG_BYTES = 16


def derive_app_master_key_0(provisioner_master_key: bytes, uid: bytes) -> bytes:
    """Offline per-card Key 0 (AppMasterKey) derivation per docs/CRYPTO_SPEC.md (AN10922).

    Input = 0x01 || UID(7B) || b"APP0" || 0x00*4 (exact 16 bytes).
    PROVISIONER_MASTER_KEY MUST NEVER exist in apps/api.
    """
    if len(provisioner_master_key) != 16:
        raise ValueError("PROVISIONER_MASTER_KEY must be exactly 16 bytes (32 hex chars)")
    if len(uid) != 7:
        raise ValueError("NTAG 424 DNA UID must be exactly 7 bytes")

    div_input = bytes([0x01]) + uid + b"APP0" + b"\x00\x00\x00\x00"
    assert len(div_input) == 16
    return CMAC.new(provisioner_master_key, msg=div_input, ciphermod=AES).digest()


def generate_random_file_read_key_2() -> bytes:
    """Generate 16 random bytes for per-card SDMFileReadKey (Key 2)."""
    return os.urandom(16)


def encrypt_file_read_key_at_rest(
    file_read_key: bytes,
    uid_hex: str,
    kek: bytes,
) -> tuple[bytes, bytes]:
    """Encrypt per-card Key 2 with AES-256-GCM using uid_hex as ASCII AAD.

    Matches apps/api/app/crypto/envelope.py byte-for-byte.
    Returns (ciphertext_with_tag, nonce_12b).
    """
    if len(file_read_key) != 16:
        raise ValueError("SDMFileReadKey must be 16 bytes")
    if len(kek) != 32:
        raise ValueError("KEK must be 32 bytes for AES-256-GCM")
    uid_norm = uid_hex.strip().upper()
    if len(uid_norm) != 14:
        raise ValueError("uid_hex must be 14 uppercase hex chars")

    nonce = os.urandom(GCM_NONCE_BYTES)
    cipher = AES.new(kek, AES.MODE_GCM, nonce=nonce)
    cipher.update(uid_norm.encode("ascii"))
    ct, tag = cipher.encrypt_and_digest(file_read_key)
    return ct + tag, nonce
