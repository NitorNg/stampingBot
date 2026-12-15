from __future__ import annotations

import os
import zlib
from dataclasses import dataclass
from typing import Protocol

from Crypto.Cipher import AES
from Crypto.Hash import CMAC

from provisioner.ndef import NdefLayout, build_change_file_settings_payload

NTAG424_DF_NAME = bytes.fromhex("D2760000850101")
FACTORY_AES_KEY = b"\x00" * 16
ZERO_IV = b"\x00" * 16


class ApduError(RuntimeError):
    """Raised when an NTAG 424 DNA card returns an unexpected status word."""


class ApduTransport(Protocol):
    def transmit(self, apdu: bytes) -> tuple[bytes, int, int]: ...


# ---------------------------------------------------------------------------
# EV2 Secure Messaging Primitives (NXP AN12196 / NT4H2421Gx)
# ---------------------------------------------------------------------------


def iso7816_pad(data: bytes, block_size: int = 16) -> bytes:
    padded = data + b"\x80"
    rem = len(padded) % block_size
    if rem != 0:
        padded += b"\x00" * (block_size - rem)
    return padded


def iso7816_unpad(data: bytes) -> bytes:
    idx = data.rfind(b"\x80")
    if idx == -1 or any(b != 0 for b in data[idx + 1 :]):
        raise ApduError("Invalid ISO 7816-4 padding in card response")
    return data[:idx]


def jamcrc32(data: bytes) -> bytes:
    """NTAG 424 DNA ChangeKey uses JAMCRC (bitwise-inverted standard CRC32, 4B LE)."""
    crc = zlib.crc32(data) ^ 0xFFFFFFFF
    return crc.to_bytes(4, "little")


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b, strict=True))


def derive_ev2_session_keys(key: bytes, rnd_a: bytes, rnd_b: bytes) -> tuple[bytes, bytes]:
    """Derive (SesAuthEncKey, SesAuthMacKey) for EV2 Secure Messaging."""
    tail = rnd_a[0:2] + _xor_bytes(rnd_a[2:8], rnd_b[0:6]) + rnd_b[6:16] + rnd_a[8:16]
    sv1 = bytes.fromhex("A55A00010080") + tail
    sv2 = bytes.fromhex("5AA500010080") + tail
    assert len(sv1) == 32 and len(sv2) == 32
    ses_enc = CMAC.new(key, msg=sv1, ciphermod=AES).digest()
    ses_mac = CMAC.new(key, msg=sv2, ciphermod=AES).digest()
    return ses_enc, ses_mac


def compute_ev2_iv(
    ses_enc_key: bytes,
    ti: bytes,
    cmd_ctr: int,
    *,
    is_response: bool = False,
) -> bytes:
    prefix = bytes.fromhex("5AA5") if is_response else bytes.fromhex("A55A")
    iv_input = prefix + ti + cmd_ctr.to_bytes(2, "little") + (b"\x00" * 8)
    return AES.new(ses_enc_key, AES.MODE_ECB).encrypt(iv_input)


def compute_ev2_mac(
    ses_mac_key: bytes,
    cmd_or_rc: int,
    cmd_ctr: int,
    ti: bytes,
    payload: bytes,
) -> bytes:
    mac_input = bytes([cmd_or_rc]) + cmd_ctr.to_bytes(2, "little") + ti + payload
    full_mac = CMAC.new(ses_mac_key, msg=mac_input, ciphermod=AES).digest()
    return full_mac[1::2]  # Truncated 8 odd-indexed bytes


def wrap_native_apdu(ins: int, data: bytes = b"") -> bytes:
    if data:
        return bytes([0x90, ins, 0x00, 0x00, len(data)]) + data + b"\x00"
    return bytes([0x90, ins, 0x00, 0x00, 0x00])


# ---------------------------------------------------------------------------
# Hardware PC/SC Transport (ACS ACR1252U via pyscard)
# ---------------------------------------------------------------------------


class PyscardTransport:
    """Lazy-imported pyscard transport for physical ACS ACR1252U readers."""

    def __init__(self, reader_index: int = 0) -> None:
        try:
            from smartcard.System import readers  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "pyscard is not installed. Run `uv sync --extra hardware` on a machine with PC/SC."
            ) from exc

        available = readers()
        if not available or reader_index >= len(available):
            raise RuntimeError(f"No PC/SC reader available at index {reader_index}")
        self._reader = available[reader_index]
        self._connection = self._reader.createConnection()
        self._connection.connect()

    def transmit(self, apdu: bytes) -> tuple[bytes, int, int]:
        resp, sw1, sw2 = self._connection.transmit(list(apdu))
        return bytes(resp), int(sw1), int(sw2)


# ---------------------------------------------------------------------------
# Stateful Mock NTAG 424 DNA Card Transport (for --dry-run & pytest)
# ---------------------------------------------------------------------------


class MockNtag424CardTransport:
    """Full stateful simulator of a blank NTAG 424 DNA card on an ACR1252U reader.

    Implements SelectApp, AuthEV2First, GetCardUID, WriteData (File 0x02),
    ChangeFileSettings (File 0x02), ChangeKey (Keys 0..4), and simulate_tap().
    """

    def __init__(self, uid: bytes) -> None:
        if len(uid) != 7:
            raise ValueError("Mock NTAG 424 DNA UID must be 7 bytes")
        self.uid = uid
        self.keys: dict[int, bytes] = {i: FACTORY_AES_KEY for i in range(5)}
        self.app_selected = False
        self.file_02 = bytearray(256)
        self.file_02_len = 0
        self.file_02_settings: bytes | None = None

        # EV2 session state
        self._pending_rnd_b: bytes | None = None
        self._auth_key_no: int | None = None
        self._ti: bytes | None = None
        self._ses_enc: bytes | None = None
        self._ses_mac: bytes | None = None
        self._cmd_ctr: int = 0

    def transmit(self, apdu: bytes) -> tuple[bytes, int, int]:
        cla, ins = apdu[0], apdu[1]
        data = apdu[5 : 5 + apdu[4]] if len(apdu) > 5 else b""

        # ISO SELECT by DF name
        if cla == 0x00 and ins == 0xA4:
            if data == NTAG424_DF_NAME:
                self.app_selected = True
                return b"", 0x90, 0x00
            return b"", 0x6A, 0x82

        if not self.app_selected:
            return b"", 0x91, 0xAE

        # AuthEV2First Part 1 (0x71)
        if cla == 0x90 and ins == 0x71:
            key_no = data[0]
            self._auth_key_no = key_no
            self._pending_rnd_b = os.urandom(16)
            enc_b = AES.new(self.keys[key_no], AES.MODE_CBC, iv=ZERO_IV).encrypt(
                self._pending_rnd_b
            )
            return enc_b, 0x91, 0xAF

        # AuthEV2First Part 2 (0xAF)
        if cla == 0x90 and ins == 0xAF:
            assert self._pending_rnd_b is not None and self._auth_key_no is not None
            key = self.keys[self._auth_key_no]
            dec = AES.new(key, AES.MODE_CBC, iv=ZERO_IV).decrypt(data)
            rnd_a, rnd_b_rot = dec[:16], dec[16:32]
            expected_rot = self._pending_rnd_b[1:] + self._pending_rnd_b[:1]
            if rnd_b_rot != expected_rot:
                return b"", 0x91, 0xAE
            self._ti = os.urandom(4)
            self._ses_enc, self._ses_mac = derive_ev2_session_keys(
                key, rnd_a, self._pending_rnd_b
            )
            self._cmd_ctr = 0
            rnd_a_rot = rnd_a[1:] + rnd_a[:1]
            resp_plain = self._ti + rnd_a_rot + (b"\x00" * 12)
            resp_enc = AES.new(key, AES.MODE_CBC, iv=ZERO_IV).encrypt(resp_plain)
            return resp_enc, 0x91, 0x00

        # Require authenticated session for remaining commands
        if self._ti is None or self._ses_enc is None or self._ses_mac is None:
            return b"", 0x91, 0xAE

        # GetCardUID (0x51)
        if cla == 0x90 and ins == 0x51:
            provided_mac = data[-8:]
            expected_mac = compute_ev2_mac(self._ses_mac, 0x51, self._cmd_ctr, self._ti, b"")
            if provided_mac != expected_mac:
                return b"", 0x91, 0x1E
            self._cmd_ctr += 1
            iv_resp = compute_ev2_iv(self._ses_enc, self._ti, self._cmd_ctr, is_response=True)
            enc_uid = AES.new(self._ses_enc, AES.MODE_CBC, iv=iv_resp).encrypt(
                iso7816_pad(self.uid)
            )
            mac_resp = compute_ev2_mac(self._ses_mac, 0x00, self._cmd_ctr, self._ti, enc_uid)
            return enc_uid + mac_resp, 0x91, 0x00

        # WriteData (0x8D) on File 0x02 (CommMode.Plain before locking)
        if cla == 0x90 and ins == 0x8D:
            file_no = data[0]
            offset = int.from_bytes(data[1:4], "little")
            length = int.from_bytes(data[4:7], "little")
            chunk = data[7 : 7 + length]
            if file_no != 0x02 or len(chunk) != length:
                return b"", 0x91, 0x7E
            self.file_02[offset : offset + length] = chunk
            self.file_02_len = max(self.file_02_len, offset + length)
            return b"", 0x91, 0x00

        # ChangeFileSettings (0x5F, CommMode.Full)
        if cla == 0x90 and ins == 0x5F:
            file_no = data[0]
            enc_settings = data[1:-8]
            provided_mac = data[-8:]
            expected_mac = compute_ev2_mac(
                self._ses_mac, 0x5F, self._cmd_ctr, self._ti, bytes([file_no]) + enc_settings
            )
            if provided_mac != expected_mac:
                return b"", 0x91, 0x1E
            iv_cmd = compute_ev2_iv(self._ses_enc, self._ti, self._cmd_ctr, is_response=False)
            plain_settings = iso7816_unpad(
                AES.new(self._ses_enc, AES.MODE_CBC, iv=iv_cmd).decrypt(enc_settings)
            )
            self.file_02_settings = plain_settings
            self._cmd_ctr += 1
            mac_resp = compute_ev2_mac(self._ses_mac, 0x00, self._cmd_ctr, self._ti, b"")
            return mac_resp, 0x91, 0x00

        # ChangeKey (0xC4, CommMode.Full)
        if cla == 0x90 and ins == 0xC4:
            key_no = data[0]
            enc_key_data = data[1:-8]
            provided_mac = data[-8:]
            expected_mac = compute_ev2_mac(
                self._ses_mac, 0xC4, self._cmd_ctr, self._ti, bytes([key_no]) + enc_key_data
            )
            if provided_mac != expected_mac:
                return b"", 0x91, 0x1E
            iv_cmd = compute_ev2_iv(self._ses_enc, self._ti, self._cmd_ctr, is_response=False)
            plain_kd = iso7816_unpad(
                AES.new(self._ses_enc, AES.MODE_CBC, iv=iv_cmd).decrypt(enc_key_data)
            )
            if key_no == self._auth_key_no:
                new_key = plain_kd[:16]
                self.keys[key_no] = new_key
                # Changing currently authenticated key invalidates session (no response MAC)
                self._ti = None
                self._ses_enc = None
                self._ses_mac = None
                return b"", 0x91, 0x00
            xored = plain_kd[:16]
            crc_received = plain_kd[17:21]
            new_key = _xor_bytes(xored, self.keys[key_no])
            if crc_received != jamcrc32(new_key):
                return b"", 0x91, 0x1E
            self.keys[key_no] = new_key
            self._cmd_ctr += 1
            mac_resp = compute_ev2_mac(self._ses_mac, 0x00, self._cmd_ctr, self._ti, b"")
            return mac_resp, 0x91, 0x00

        return b"", 0x91, 0x1C

    def simulate_tap(self, counter: int, padding: bytes = b"\x01\x02\x03\x04\x05") -> str:
        """Simulate a physical phone tap using the card's written File 0x02, SDM settings, & Keys."""
        if self.file_02_settings is None:
            raise ApduError("Card SDM settings have not been configured yet")

        picc_offset = int.from_bytes(self.file_02_settings[6:9], "little")
        mac_input_offset = int.from_bytes(self.file_02_settings[9:12], "little")
        mac_offset = int.from_bytes(self.file_02_settings[12:15], "little")
        assert mac_input_offset == mac_offset

        ctr_lsb = counter.to_bytes(3, "little")
        picc_plain = bytes([0xC7]) + self.uid + ctr_lsb + padding
        enc_picc = AES.new(self.keys[1], AES.MODE_CBC, iv=ZERO_IV).encrypt(picc_plain)

        sv2 = bytes.fromhex("3CC300010080") + self.uid + ctr_lsb
        k_ses = CMAC.new(self.keys[2], msg=sv2, ciphermod=AES).digest()
        trunc_mac = CMAC.new(k_ses, msg=b"", ciphermod=AES).digest()[1::2]

        mirrored = bytearray(self.file_02[: self.file_02_len])
        mirrored[picc_offset : picc_offset + 32] = enc_picc.hex().upper().encode("ascii")
        mirrored[mac_offset : mac_offset + 16] = trunc_mac.hex().upper().encode("ascii")

        # Decode NDEF URI record: skip [NLEN(2), D1, 01, PLEN, 55, 04("https://")]
        assert mirrored[6] == 0x04
        uri_suffix = mirrored[7:].decode("ascii")
        return f"https://{uri_suffix}"


# ---------------------------------------------------------------------------
# NTAG 424 DNA Provisioning Client
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProvisionedCardResult:
    uid: bytes
    uid_hex: str
    app_master_key_0: bytes
    meta_read_key_1: bytes
    file_read_key_2: bytes
    layout: NdefLayout


class Ntag424ProvisionerClient:
    def __init__(self, transport: ApduTransport) -> None:
        self._transport = transport
        self._ti: bytes | None = None
        self._ses_enc: bytes | None = None
        self._ses_mac: bytes | None = None
        self._cmd_ctr: int = 0
        self._auth_key_no: int | None = None

    def _send(self, apdu: bytes, expected_sw: tuple[int, int] = (0x91, 0x00)) -> bytes:
        resp, sw1, sw2 = self._transport.transmit(apdu)
        if (sw1, sw2) != expected_sw:
            raise ApduError(
                f"Unexpected SW={sw1:02X}{sw2:02X} (expected {expected_sw[0]:02X}{expected_sw[1]:02X})"
            )
        return resp

    def select_application(self) -> None:
        apdu = bytes([0x00, 0xA4, 0x04, 0x00, len(NTAG424_DF_NAME)]) + NTAG424_DF_NAME + b"\x00"
        self._send(apdu, expected_sw=(0x90, 0x00))

    def auth_ev2_first(self, key_no: int = 0, key: bytes = FACTORY_AES_KEY) -> None:
        enc_rnd_b = self._send(
            wrap_native_apdu(0x71, bytes([key_no, 0x00])), expected_sw=(0x91, 0xAF)
        )
        rnd_b = AES.new(key, AES.MODE_CBC, iv=ZERO_IV).decrypt(enc_rnd_b)
        rnd_b_rot = rnd_b[1:] + rnd_b[:1]
        rnd_a = os.urandom(16)

        token = AES.new(key, AES.MODE_CBC, iv=ZERO_IV).encrypt(rnd_a + rnd_b_rot)
        resp_enc = self._send(wrap_native_apdu(0xAF, token), expected_sw=(0x91, 0x00))
        resp_plain = AES.new(key, AES.MODE_CBC, iv=ZERO_IV).decrypt(resp_enc)

        ti = resp_plain[0:4]
        rnd_a_rot = resp_plain[4:20]
        if rnd_a_rot != rnd_a[1:] + rnd_a[:1]:
            raise ApduError("AuthEV2First mutual authentication RndA verification failed")

        self._ti = ti
        self._ses_enc, self._ses_mac = derive_ev2_session_keys(key, rnd_a, rnd_b)
        self._cmd_ctr = 0
        self._auth_key_no = key_no

    def get_card_uid(self) -> bytes:
        assert self._ti is not None and self._ses_enc is not None and self._ses_mac is not None
        mac = compute_ev2_mac(self._ses_mac, 0x51, self._cmd_ctr, self._ti, b"")
        resp = self._send(wrap_native_apdu(0x51, mac))
        self._cmd_ctr += 1
        enc_uid, resp_mac = resp[:-8], resp[-8:]
        expected_mac = compute_ev2_mac(self._ses_mac, 0x00, self._cmd_ctr, self._ti, enc_uid)
        if resp_mac != expected_mac:
            raise ApduError("GetCardUID response MAC verification failed")
        iv_resp = compute_ev2_iv(self._ses_enc, self._ti, self._cmd_ctr, is_response=True)
        uid = iso7816_unpad(AES.new(self._ses_enc, AES.MODE_CBC, iv=iv_resp).decrypt(enc_uid))
        if len(uid) != 7:
            raise ApduError(f"Expected 7-byte UID, got {len(uid)} bytes")
        return uid

    def write_ndef_file_02(self, ndef_bytes: bytes) -> None:
        # Write in <= 52-byte chunks to stay safely within short-APDU transport frames
        chunk_size = 48
        offset = 0
        while offset < len(ndef_bytes):
            chunk = ndef_bytes[offset : offset + chunk_size]
            header = bytes([0x02]) + offset.to_bytes(3, "little") + len(chunk).to_bytes(3, "little")
            self._send(wrap_native_apdu(0x8D, header + chunk))
            offset += len(chunk)

    def change_file_settings_02(self, settings_payload: bytes) -> None:
        assert self._ti is not None and self._ses_enc is not None and self._ses_mac is not None
        iv_cmd = compute_ev2_iv(self._ses_enc, self._ti, self._cmd_ctr, is_response=False)
        enc_settings = AES.new(self._ses_enc, AES.MODE_CBC, iv=iv_cmd).encrypt(
            iso7816_pad(settings_payload)
        )
        mac = compute_ev2_mac(
            self._ses_mac, 0x5F, self._cmd_ctr, self._ti, bytes([0x02]) + enc_settings
        )
        resp = self._send(wrap_native_apdu(0x5F, bytes([0x02]) + enc_settings + mac))
        self._cmd_ctr += 1
        expected_mac = compute_ev2_mac(self._ses_mac, 0x00, self._cmd_ctr, self._ti, b"")
        if resp != expected_mac:
            raise ApduError("ChangeFileSettings response MAC verification failed")

    def change_key(
        self,
        key_no: int,
        new_key: bytes,
        old_key: bytes = FACTORY_AES_KEY,
        key_version: int = 0x01,
    ) -> None:
        assert self._ti is not None and self._ses_enc is not None and self._ses_mac is not None
        if len(new_key) != 16 or len(old_key) != 16:
            raise ValueError("AES keys must be 16 bytes")

        if key_no == self._auth_key_no:
            plain = new_key + bytes([key_version])
        else:
            plain = _xor_bytes(new_key, old_key) + bytes([key_version]) + jamcrc32(new_key)

        iv_cmd = compute_ev2_iv(self._ses_enc, self._ti, self._cmd_ctr, is_response=False)
        enc_kd = AES.new(self._ses_enc, AES.MODE_CBC, iv=iv_cmd).encrypt(iso7816_pad(plain))
        mac = compute_ev2_mac(
            self._ses_mac, 0xC4, self._cmd_ctr, self._ti, bytes([key_no]) + enc_kd
        )
        resp = self._send(wrap_native_apdu(0xC4, bytes([key_no]) + enc_kd + mac))

        if key_no == self._auth_key_no:
            # Session ends immediately after rotating authenticated Key 0
            self._ti = None
            self._ses_enc = None
            self._ses_mac = None
        else:
            self._cmd_ctr += 1
            expected_mac = compute_ev2_mac(self._ses_mac, 0x00, self._cmd_ctr, self._ti, b"")
            if resp != expected_mac:
                raise ApduError(f"ChangeKey({key_no}) response MAC verification failed")

    def provision_blank_card(
        self,
        *,
        layout: NdefLayout,
        provisioner_master_key: bytes,
        meta_read_key_1: bytes,
        file_read_key_2: bytes,
        derive_key_0_fn,
    ) -> ProvisionedCardResult:
        """Execute full NTAG 424 DNA blank card provisioning sequence."""
        self.select_application()
        self.auth_ev2_first(key_no=0, key=FACTORY_AES_KEY)
        uid = self.get_card_uid()
        app_master_key_0 = derive_key_0_fn(provisioner_master_key, uid)

        self.write_ndef_file_02(layout.ndef_bytes)
        settings_payload = build_change_file_settings_payload(layout)
        self.change_file_settings_02(settings_payload)

        # Rotate Key 1, Key 2, then Key 0 LAST (rotating Key 0 terminates EV2 session)
        self.change_key(1, meta_read_key_1, FACTORY_AES_KEY)
        self.change_key(2, file_read_key_2, FACTORY_AES_KEY)
        self.change_key(0, app_master_key_0, FACTORY_AES_KEY)

        return ProvisionedCardResult(
            uid=uid,
            uid_hex=uid.hex().upper(),
            app_master_key_0=app_master_key_0,
            meta_read_key_1=meta_read_key_1,
            file_read_key_2=file_read_key_2,
            layout=layout,
        )
