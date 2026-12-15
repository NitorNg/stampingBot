from __future__ import annotations

import os

from Crypto.Cipher import AES

GCM_NONCE_BYTES = 12
GCM_TAG_BYTES = 16


class EnvelopeDecryptionError(ValueError):
    """Raised when AES-256-GCM decryption or AAD verification fails."""


def encrypt_secret(plaintext: bytes, aad: str, kek: bytes) -> tuple[bytes, bytes]:
    """Encrypt secret bytes using AES-256-GCM with ASCII AAD.

    Returns (ciphertext_with_tag, nonce_12b).
    """
    if len(kek) != 32:
        raise ValueError("KEK must be exactly 32 bytes for AES-256-GCM")
    nonce = os.urandom(GCM_NONCE_BYTES)
    cipher = AES.new(kek, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad.encode("ascii"))
    ciphertext, tag = cipher.encrypt_and_digest(plaintext)
    return ciphertext + tag, nonce


def decrypt_secret(
    ciphertext_with_tag: bytes,
    nonce: bytes,
    aad: str,
    kek: bytes,
) -> bytes:
    """Decrypt secret bytes using AES-256-GCM and verify tag + AAD."""
    if len(kek) != 32:
        raise ValueError("KEK must be exactly 32 bytes for AES-256-GCM")
    if len(nonce) != GCM_NONCE_BYTES or len(ciphertext_with_tag) <= GCM_TAG_BYTES:
        raise EnvelopeDecryptionError("Malformed ciphertext or nonce")

    ciphertext = ciphertext_with_tag[:-GCM_TAG_BYTES]
    tag = ciphertext_with_tag[-GCM_TAG_BYTES:]
    cipher = AES.new(kek, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad.encode("ascii"))
    try:
        return cipher.decrypt_and_verify(ciphertext, tag)
    except ValueError as exc:
        raise EnvelopeDecryptionError("AES-256-GCM authentication failed") from exc
