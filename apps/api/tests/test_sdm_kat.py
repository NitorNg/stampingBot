from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.crypto.envelope import EnvelopeDecryptionError, decrypt_secret, encrypt_secret
from app.crypto.sdm import (
    SdmCryptoError,
    compute_sdmmac_full_and_truncated,
    decrypt_picc_data,
    decrypt_picc_with_keyring,
    generate_mock_sdm_payload,
    parse_nfc_start_param,
    verify_sdmmac,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_nxp_an12196_kat_vector_1_default_keys() -> None:
    """Official NXP AN12196 default-key zero-length SDMMAC Known-Answer Test vector."""
    meta_key = bytes.fromhex("00000000000000000000000000000000")
    file_key = bytes.fromhex("00000000000000000000000000000000")
    enc_picc_hex = "EF963FF7828658A599F3041510671E88"
    expected_cmac_hex = "94EED9EE65337086"

    enc_picc, provided_cmac = parse_nfc_start_param(f"{enc_picc_hex}_{expected_cmac_hex}")
    picc = decrypt_picc_data(enc_picc, meta_key)

    assert picc.plaintext.hex().upper() == "C704DE5F1EACC0403D0000DA5CF60941"
    assert picc.uid_hex == "04DE5F1EACC040"
    assert picc.ctr_lsb.hex().upper() == "3D0000"
    assert picc.counter == 61

    sv2, k_ses, full_mac, trunc_mac = compute_sdmmac_full_and_truncated(
        file_key, picc.uid, picc.ctr_lsb
    )
    assert sv2.hex().upper() == "3CC30001008004DE5F1EACC0403D0000"
    assert k_ses.hex().upper() == "3FB5F6E3A807A03D5E3570ACE393776F"
    assert full_mac.hex().upper() == "E194C7EE12D9F7EE8A65C8331B704386"
    assert trunc_mac.hex().upper() == expected_cmac_hex
    assert verify_sdmmac(file_key, picc.uid, picc.ctr_lsb, provided_cmac) is True

    # Verify our deterministic mock generator reproduces Vector 1 byte-for-byte
    generated = generate_mock_sdm_payload(
        uid_hex="04DE5F1EACC040",
        counter=61,
        meta_key=meta_key,
        file_read_key=file_key,
        padding=bytes.fromhex("DA5CF60941"),
    )
    assert generated.enc_picc_hex == enc_picc_hex
    assert generated.cmac_hex == expected_cmac_hex
    assert generated.start_param == f"{enc_picc_hex}_{expected_cmac_hex}"


def test_nxp_an12196_kat_vector_2_distinct_nonzero_keys() -> None:
    """Secondary KAT vector with distinct non-zero Key 1 and Key 2."""
    meta_key = bytes.fromhex("00112233445566778899AABBCCDDEEFF")
    file_key = bytes.fromhex("FFEEDDCCBBAA99887766554433221100")

    generated = generate_mock_sdm_payload(
        uid_hex="04123456789ABC",
        counter=1,
        meta_key=meta_key,
        file_read_key=file_key,
        padding=bytes.fromhex("0102030405"),
    )
    assert generated.plaintext_hex == "C704123456789ABC0100000102030405"
    assert generated.enc_picc_hex == "F6C7EC2B2134DDBC52CAE0C0AC9C3062"
    assert generated.sv2_hex == "3CC30001008004123456789ABC010000"
    assert generated.k_ses_hex == "C93EFD0FA29D9110B83F05AFB38FD4C6"
    assert generated.full_mac_hex == "22C5F749AF9268BA2E78F42A99769E0D"
    assert generated.cmac_hex == "C54992BA782A760D"

    enc_picc, provided_cmac = parse_nfc_start_param(generated.start_param.lower())
    picc = decrypt_picc_data(enc_picc, meta_key)
    assert picc.uid_hex == "04123456789ABC"
    assert picc.counter == 1
    assert verify_sdmmac(file_key, picc.uid, picc.ctr_lsb, provided_cmac) is True


def test_sdm_rejects_tampered_mac_and_bad_header() -> None:
    meta_key = bytes.fromhex("00112233445566778899AABBCCDDEEFF")
    file_key = bytes.fromhex("FFEEDDCCBBAA99887766554433221100")
    payload = generate_mock_sdm_payload("04123456789ABC", 42, meta_key, file_key)

    enc_picc, cmac = parse_nfc_start_param(payload.start_param)
    picc = decrypt_picc_data(enc_picc, meta_key)

    tampered_cmac = bytes([cmac[0] ^ 0xFF]) + cmac[1:]
    assert verify_sdmmac(file_key, picc.uid, picc.ctr_lsb, tampered_cmac) is False

    # Wrong meta key yields non-0xC7 header (or mismatch)
    wrong_key = bytes.fromhex("11111111111111111111111111111111")
    with pytest.raises(SdmCryptoError):
        decrypt_picc_data(enc_picc, wrong_key)

    with pytest.raises(SdmCryptoError):
        parse_nfc_start_param("too_short")


def test_versioned_meta_keyring_lookup() -> None:
    key_v1 = bytes.fromhex("00112233445566778899AABBCCDDEEFF")
    key_v2 = bytes.fromhex("AABBCCDDEEFF00112233445566778899")
    file_key = bytes.fromhex("FFEEDDCCBBAA99887766554433221100")

    payload_v1 = generate_mock_sdm_payload("04123456789ABC", 7, key_v1, file_key)
    enc_picc, _ = parse_nfc_start_param(payload_v1.start_param)
    candidates = decrypt_picc_with_keyring(enc_picc, {"v1": key_v1, "v2": key_v2})
    assert any(ver == "v1" and d.uid_hex == "04123456789ABC" and d.counter == 7 for ver, d in candidates)


def test_envelope_aes_gcm_with_aad_prevents_row_swap() -> None:
    kek = bytes.fromhex("0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF")
    secret = bytes.fromhex("FFEEDDCCBBAA99887766554433221100")
    ct, nonce = encrypt_secret(secret, aad="04123456789ABC", kek=kek)

    assert decrypt_secret(ct, nonce, aad="04123456789ABC", kek=kek) == secret

    # Swapping row to another UID (different AAD) MUST fail GCM authentication
    with pytest.raises(EnvelopeDecryptionError):
        decrypt_secret(ct, nonce, aad="04DE5F1EACC040", kek=kek)

    # Tampered ciphertext MUST fail
    bad_ct = bytes([ct[0] ^ 0x01]) + ct[1:]
    with pytest.raises(EnvelopeDecryptionError):
        decrypt_secret(bad_ct, nonce, aad="04123456789ABC", kek=kek)


def test_mock_tap_cli_produces_kat_vector_2() -> None:
    script = REPO_ROOT / "tools" / "mock_tap.py"
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--uid",
            "04123456789ABC",
            "--counter",
            "1",
            "--meta-key",
            "00112233445566778899AABBCCDDEEFF",
            "--file-key",
            "FFEEDDCCBBAA99887766554433221100",
            "--padding",
            "0102030405",
            "--bot-username",
            "CafeStampBot",
            "--telegram-id",
            "999001",
            "--json",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    out = json.loads(proc.stdout)
    assert out["enc_picc"] == "F6C7EC2B2134DDBC52CAE0C0AC9C3062"
    assert out["sdmmac"] == "C54992BA782A760D"
    assert out["start_param"] == "F6C7EC2B2134DDBC52CAE0C0AC9C3062_C54992BA782A760D"
    assert (
        out["tme_url"]
        == "https://t.me/CafeStampBot?startapp=F6C7EC2B2134DDBC52CAE0C0AC9C3062_C54992BA782A760D"
    )
    assert "hash=" in out["init_data"]
