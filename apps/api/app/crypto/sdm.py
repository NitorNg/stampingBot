from __future__ import annotations

import hmac
from dataclasses import dataclass

from Crypto.Cipher import AES
from Crypto.Hash import CMAC

PICC_DATA_TAG_UID_CTR = 0xC7
SV2_PREFIX = bytes.fromhex("3CC300010080")
ZERO_IV = b"\x00" * 16


class SdmCryptoError(ValueError):
    """Raised on malformed or invalid NTAG 424 DNA SDM payloads."""


@dataclass(frozen=True, slots=True)
class DecryptedPiccData:
    uid: bytes
    uid_hex: str
    ctr_lsb: bytes
    counter: int
    padding: bytes
    plaintext: bytes


@dataclass(frozen=True, slots=True)
class MockTapPayload:
    uid_hex: str
    counter: int
    enc_picc_hex: str
    cmac_hex: str
    start_param: str
    plaintext_hex: str
    sv2_hex: str
    k_ses_hex: str
    full_mac_hex: str


def parse_nfc_start_param(start_param: str) -> tuple[bytes, bytes]:
    """Parse '<32-hex-picc>_<16-hex-cmac>' into raw (16B enc_picc, 8B cmac)."""
    if len(start_param) != 49 or start_param[32] != "_":
        raise SdmCryptoError("Invalid NFC start_param format")
    picc_hex = start_param[:32]
    cmac_hex = start_param[33:]
    try:
        enc_picc = bytes.fromhex(picc_hex)
        provided_cmac = bytes.fromhex(cmac_hex)
    except ValueError as exc:
        raise SdmCryptoError("Non-hex characters in NFC start_param") from exc
    if len(enc_picc) != 16 or len(provided_cmac) != 8:
        raise SdmCryptoError("Unexpected decoded NFC payload lengths")
    return enc_picc, provided_cmac


def decrypt_picc_data(enc_picc: bytes, meta_key: bytes) -> DecryptedPiccData:
    """Decrypt 16-byte AES-128-CBC PICCData with zero IV and validate 0xC7 header."""
    if len(enc_picc) != 16:
        raise SdmCryptoError("enc_picc must be 16 bytes")
    if len(meta_key) != 16:
        raise SdmCryptoError("SDMMetaReadKey must be 16 bytes")

    cipher = AES.new(meta_key, AES.MODE_CBC, iv=ZERO_IV)
    plain = cipher.decrypt(enc_picc)
    if plain[0] != PICC_DATA_TAG_UID_CTR:
        raise SdmCryptoError(f"Invalid PICCDataTag: 0x{plain[0]:02X} != 0xC7")

    uid = plain[1:8]
    ctr_lsb = plain[8:11]
    padding = plain[11:16]
    return DecryptedPiccData(
        uid=uid,
        uid_hex=uid.hex().upper(),
        ctr_lsb=ctr_lsb,
        counter=int.from_bytes(ctr_lsb, "little"),
        padding=padding,
        plaintext=plain,
    )


def decrypt_picc_with_keyring(
    enc_picc: bytes, meta_keys: dict[str, bytes]
) -> list[tuple[str, DecryptedPiccData]]:
    """Try all versioned Key 1 entries (newest first) and return 0xC7-valid candidates."""
    candidates: list[tuple[str, DecryptedPiccData]] = []
    for version, key in reversed(list(meta_keys.items())):
        try:
            decrypted = decrypt_picc_data(enc_picc, key)
        except SdmCryptoError:
            continue
        candidates.append((version, decrypted))
    return candidates


def build_sv2(uid: bytes, ctr_lsb: bytes) -> bytes:
    """Construct 16-byte NXP AN12196 SV2 = 3CC300010080 || UID(7) || ReadCtr_LE(3)."""
    if len(uid) != 7 or len(ctr_lsb) != 3:
        raise SdmCryptoError("UID must be 7 bytes and ctr_lsb must be 3 bytes")
    return SV2_PREFIX + uid + ctr_lsb


def derive_sdm_session_mac_key(file_read_key: bytes, uid: bytes, ctr_lsb: bytes) -> bytes:
    """Derive 16-byte KSesSDMFileReadMAC = AES-CMAC(SDMFileReadKey, SV2)."""
    if len(file_read_key) != 16:
        raise SdmCryptoError("SDMFileReadKey must be 16 bytes")
    sv2 = build_sv2(uid, ctr_lsb)
    c = CMAC.new(file_read_key, msg=sv2, ciphermod=AES)
    return c.digest()


def compute_sdmmac_full_and_truncated(
    file_read_key: bytes, uid: bytes, ctr_lsb: bytes
) -> tuple[bytes, bytes, bytes, bytes]:
    """Compute (SV2, K_ses, full_16b_cmac, truncated_8b_sdmmac) for zero-length MAC input."""
    sv2 = build_sv2(uid, ctr_lsb)
    k_ses = CMAC.new(file_read_key, msg=sv2, ciphermod=AES).digest()
    full_mac = CMAC.new(k_ses, msg=b"", ciphermod=AES).digest()
    trunc_mac = full_mac[1::2]
    return sv2, k_ses, full_mac, trunc_mac


def compute_truncated_sdmmac(file_read_key: bytes, uid: bytes, ctr_lsb: bytes) -> bytes:
    """Compute 8-byte truncated SDMMAC (odd-indexed bytes of AES-CMAC(K_ses, b''))."""
    _, _, _, trunc_mac = compute_sdmmac_full_and_truncated(file_read_key, uid, ctr_lsb)
    return trunc_mac


def verify_sdmmac(
    file_read_key: bytes,
    uid: bytes,
    ctr_lsb: bytes,
    provided_cmac: bytes,
) -> bool:
    """Constant-time verification of 8-byte truncated SDMMAC."""
    if len(provided_cmac) != 8:
        return False
    expected = compute_truncated_sdmmac(file_read_key, uid, ctr_lsb)
    return hmac.compare_digest(expected, provided_cmac)


def generate_mock_sdm_payload(
    uid_hex: str,
    counter: int,
    meta_key: bytes,
    file_read_key: bytes,
    padding: bytes = b"\x01\x02\x03\x04\x05",
) -> MockTapPayload:
    """Deterministically generate a real NTAG 424 DNA SDM PICCData + SDMMAC payload."""
    uid = bytes.fromhex(uid_hex)
    if len(uid) != 7:
        raise SdmCryptoError("uid_hex must represent exactly 7 bytes (14 hex chars)")
    if not (0 <= counter <= 0xFFFFFF):
        raise SdmCryptoError("counter must be in range 0..16777215 (24-bit unsigned)")
    if len(meta_key) != 16 or len(file_read_key) != 16:
        raise SdmCryptoError("meta_key and file_read_key must each be 16 bytes")
    if len(padding) != 5:
        raise SdmCryptoError("padding must be exactly 5 bytes")

    ctr_lsb = counter.to_bytes(3, "little")
    plain = bytes([PICC_DATA_TAG_UID_CTR]) + uid + ctr_lsb + padding
    enc_picc = AES.new(meta_key, AES.MODE_CBC, iv=ZERO_IV).encrypt(plain)
    sv2, k_ses, full_mac, trunc_mac = compute_sdmmac_full_and_truncated(
        file_read_key, uid, ctr_lsb
    )

    enc_picc_hex = enc_picc.hex().upper()
    cmac_hex = trunc_mac.hex().upper()
    return MockTapPayload(
        uid_hex=uid.hex().upper(),
        counter=counter,
        enc_picc_hex=enc_picc_hex,
        cmac_hex=cmac_hex,
        start_param=f"{enc_picc_hex}_{cmac_hex}",
        plaintext_hex=plain.hex().upper(),
        sv2_hex=sv2.hex().upper(),
        k_ses_hex=k_ses.hex().upper(),
        full_mac_hex=full_mac.hex().upper(),
    )
