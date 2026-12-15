from __future__ import annotations

from dataclasses import dataclass

MAX_NDEF_FILE_BYTES = 256
NDEF_URI_PREFIX_HTTPS = 0x04


@dataclass(frozen=True, slots=True)
class NdefLayout:
    bot_username: str
    ndef_bytes: bytes
    nlen: int
    plen: int
    picc_data_offset: int
    sdm_mac_input_offset: int
    sdm_mac_offset: int


def build_ndef_file_02(bot_username: str) -> NdefLayout:
    """Build exact NTAG 424 DNA StandardDataFile 0x02 bytes and SDM offsets.

    URL format: https://t.me/<BOT_USERNAME>?startapp=<32-hex-picc>_<16-hex-cmac>
    Exact offset formulas (where L = len(BOT_USERNAME)):
      - NLEN = 69 + L (2-byte BE at [0..1])
      - PLEN = 65 + L (1-byte Short Record at [4])
      - PICCDataOffset = 22 + L
      - SDMMACInputOffset = SDMMACOffset = 55 + L
      - Total length = 71 + L bytes
    """
    clean_bot = bot_username.strip().lstrip("@")
    if not clean_bot or not clean_bot.isascii():
        raise ValueError("bot_username must be non-empty ASCII")

    prefix = f"t.me/{clean_bot}?startapp="
    uri_body = f"{prefix}{'0' * 32}_{'0' * 16}"
    uri_body_bytes = uri_body.encode("ascii")

    payload = bytes([NDEF_URI_PREFIX_HTTPS]) + uri_body_bytes
    plen = len(payload)
    if plen >= 256:
        raise ValueError("NDEF payload exceeds Short Record limit (255 bytes)")

    record = bytes([0xD1, 0x01, plen, 0x55]) + payload
    nlen = len(record)
    ndef_bytes = nlen.to_bytes(2, "big") + record

    if len(ndef_bytes) > MAX_NDEF_FILE_BYTES:
        raise ValueError(
            f"NDEF file length {len(ndef_bytes)} exceeds NTAG 424 DNA File 0x02 limit (256B)"
        )

    bot_len = len(clean_bot)
    picc_offset = 22 + bot_len
    cmac_offset = 55 + bot_len

    # Self-verify offsets against built bytes
    assert ndef_bytes[picc_offset : picc_offset + 32] == b"0" * 32
    assert ndef_bytes[picc_offset + 32 : picc_offset + 33] == b"_"
    assert ndef_bytes[cmac_offset : cmac_offset + 16] == b"0" * 16
    assert len(ndef_bytes) == 71 + bot_len

    return NdefLayout(
        bot_username=clean_bot,
        ndef_bytes=ndef_bytes,
        nlen=nlen,
        plen=plen,
        picc_data_offset=picc_offset,
        sdm_mac_input_offset=cmac_offset,
        sdm_mac_offset=cmac_offset,
    )


def build_change_file_settings_payload(layout: NdefLayout) -> bytes:
    """Build the 15-byte ChangeFileSettings payload for File 0x02 (NXP NT4H2421Gx).

    - FileOption: 0x40 (SDM enabled, CommMode.Plain for public tap reads)
    - AccessRights: 0x00, 0xE0 (RW=Key0, Change=Key0, Read=Free 0xE, Write=Key0)
    - SDMOptions: 0xC1 (UID mirror + SDMReadCtr mirror + ASCII encoding)
    - SDMAccessRights: 0xFF, 0x12 (SDMMetaRead=Key1, SDMFileRead=Key2)
    - PICCDataOffset (3B LE), SDMMACInputOffset (3B LE), SDMMACOffset (3B LE)
    """
    return (
        bytes([0x40, 0x00, 0xE0, 0xC1, 0xFF, 0x12])
        + layout.picc_data_offset.to_bytes(3, "little")
        + layout.sdm_mac_input_offset.to_bytes(3, "little")
        + layout.sdm_mac_offset.to_bytes(3, "little")
    )
