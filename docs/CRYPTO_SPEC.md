# Cryptography & Protocol Specification

## 1. NTAG 424 DNA Key Hierarchy

| Key Slot | Name | Scope | Storage & Lifecycle |
|---|---|---|---|
| **Key 0** | `AppMasterKey` | Per-card | Derived **offline** in `tools/provisioner` via NXP AN10922: `AES-CMAC(PROVISIONER_MASTER_KEY, 0x01 \|\| UID(7B) \|\| b"APP0" \|\| 0x00*4)` (exact 16-byte input). **Never stored in Postgres or `apps/api`.** |
| **Key 1** | `SDMMetaReadKey` | Fleet-wide (versioned) | 16-byte AES key in `SDM_META_KEYS_JSON` (`{"v1": "<32-hex>"}`). Decrypts `PICCData` to reveal UID & counter. |
| **Key 2** | `SDMFileReadKey` | Per-card random | 16 random bytes generated at provisioning. Stored in `nfc_cards.file_read_key_enc` encrypted via **AES-256-GCM** (`nonce` = 12 random bytes, `AAD = uid_hex.encode("ascii")`, `KEK = KEK_KEYS_JSON[kek_version]`). |

---

## 2. NTAG 424 DNA SDM Verification (NXP AN12196)

Incoming `start_param` for NFC taps: `<32-hex-picc>_<16-hex-cmac>` (exact length `49`, hex case-insensitive on input, normalized uppercase).

1. **Decrypt `PICCData`:**
   - Parse `enc_picc = bytes.fromhex(picc_hex)` (16 bytes) and `provided_cmac = bytes.fromhex(cmac_hex)` (8 bytes).
   - Try keys in `SDM_META_KEYS_JSON` (starting with latest version):
     - `plain = AES-128-CBC-Decrypt(key=K_meta, iv=b"\x00" * 16, ciphertext=enc_picc)`
   - Validate `plain[0] == 0xC7` (`Bit7=1` UID mirrored, `Bit6=1` SDMReadCtr mirrored, `Bit3..0=7` 7-byte UID).
   - Extract:
     - `uid = plain[1:8]` (7 bytes → `uid_hex = uid.hex().upper()`, 14 chars)
     - `ctr_lsb = plain[8:11]` (3 bytes little-endian → `counter = int.from_bytes(ctr_lsb, "little")`, range `0..16777215`)
     - `padding = plain[11:16]` (5 random bytes, ignored)
2. **Lookup & Decrypt Per-Card Key 2:**
   - Lock `nfc_cards` row by `uid_hex` (`FOR UPDATE`), confirm `meta_key_version` matches the Key 1 that decrypted `picc`.
   - Decrypt `file_read_key = AES-256-GCM-Decrypt(KEK[kek_version], nonce, file_read_key_enc, aad=uid_hex.encode("ascii"))`.
3. **Derive Session MAC Key (`SV2`) & Verify Truncated `SDMMAC`:**
   - `SV2 = bytes.fromhex("3CC300010080") + uid + ctr_lsb` (exact **16 bytes**).
   - `K_ses = AES-CMAC(key=file_read_key, msg=SV2)` (16 bytes).
   - Because `SDMMACInputOffset == SDMMACOffset`, the MAC input is zero-length (`b""`):
     - `full_mac = AES-CMAC(key=K_ses, msg=b"")` (16 bytes)
     - `expected_sdmmac = full_mac[1::2]` (8 odd-indexed bytes: indices `1, 3, 5, 7, 9, 11, 13, 15`)
   - Verify with `hmac.compare_digest(expected_sdmmac, provided_cmac)`.

---

## 3. Exact File `0x02` NDEF Byte Layout & Offsets

URI written to NTAG 424 DNA StandardDataFile `0x02`:
`https://t.me/<BOT_USERNAME>?startapp=<32-hex-picc>_<16-hex-cmac>`

Let `L = len(BOT_USERNAME)` (ASCII):

| Byte Offset | Length | Value / Meaning |
|---|---|---|
| `0 .. 1` | 2 | `NLEN` (2-byte big-endian) = `69 + L` |
| `2` | 1 | `0xD1` (`MB=1, ME=1, CF=0, SR=1, IL=0, TNF=0x01`) |
| `3` | 1 | `0x01` (Type Length = 1) |
| `4` | 1 | `PLEN` = `65 + L` (Short Record, valid for `< 256`) |
| `5` | 1 | `0x55` (`'U'` URI Record Type) |
| `6` | 1 | `0x04` (URI Identifier Code = `"https://"`) |
| `7 .. 21+L` | `15 + L` | ASCII `t.me/<BOT_USERNAME>?startapp=` |
| `22+L .. 53+L` | 32 | ASCII uppercase hex `PICCData` → **`PICCDataOffset = 22 + L`** |
| `54+L` | 1 | `0x5F` (`'_'`) |
| `55+L .. 70+L` | 16 | ASCII uppercase hex `SDMMAC` → **`SDMMACInputOffset = SDMMACOffset = 55 + L`** |

- **Total File `0x02` size:** `71 + L` bytes (well under 256-byte file limit).
- **Verified example (`BOT_USERNAME = "CafeStampBot"`, `L = 12`):**
  - `NLEN = 81` (`0x0051` BE), `PLEN = 77` (`0x4D`), total = `83` bytes
  - `PICCDataOffset = 34` (`0x220000` 3-byte LE in `ChangeFileSettings`)
  - `SDMMACInputOffset = SDMMACOffset = 67` (`0x430000` 3-byte LE in `ChangeFileSettings`)

---

## 4. Verified Known-Answer Test (KAT) Vectors for `pytest`

Both vectors below are mathematically verified and MUST be asserted identically in `apps/api/tests/test_sdm_kat.py` against both the verifier and `tools/mock_tap.py`.

### Vector 1 — Official NXP AN12196 Default-Key Zero-Length MAC Vector
- `SDMMetaReadKey`: `00000000000000000000000000000000`
- `SDMFileReadKey`: `00000000000000000000000000000000`
- `enc_picc`: `EF963FF7828658A599F3041510671E88`
- `plaintext`: `C704DE5F1EACC0403D0000DA5CF60941`
- `uid_hex`: `04DE5F1EACC040` | `ctr_lsb`: `3D0000` | `counter`: `61`
- `SV2`: `3CC30001008004DE5F1EACC0403D0000`
- `K_ses`: `3FB5F6E3A807A03D5E3570ACE393776F`
- `full_mac`: `E194C7EE12D9F7EE8A65C8331B704386`
- `truncated_sdmmac`: `94EED9EE65337086`

### Vector 2 — Non-Zero Distinct Key 1 & Key 2 Vector
- `SDMMetaReadKey`: `00112233445566778899AABBCCDDEEFF`
- `SDMFileReadKey`: `FFEEDDCCBBAA99887766554433221100`
- `uid_hex`: `04123456789ABC` | `ctr_lsb`: `010000` | `counter`: `1` | `padding`: `0102030405`
- `plaintext`: `C704123456789ABC0100000102030405`
- `enc_picc`: `F6C7EC2B2134DDBC52CAE0C0AC9C3062`
- `SV2`: `3CC30001008004123456789ABC010000`
- `K_ses`: `C93EFD0FA29D9110B83F05AFB38FD4C6`
- `full_mac`: `22C5F749AF9268BA2E78F42A99769E0D`
- `truncated_sdmmac`: `C54992BA782A760D`

---

## 5. Deterministic Mock NFC Tap Generator (`tools/mock_tap.py`)
- **Inputs:** `--uid <14-hex>`, `--counter <int>`, `--meta-key <32-hex>`, `--file-key <32-hex>`, optional `--padding <10-hex>` (defaults to deterministic `0102030405`), optional `--bot-username`, optional `--bot-token` + `--telegram-id` to emit signed dev `initData`.
- **Algorithm:** Build `plain = 0xC7 || uid(7) || counter.to_bytes(3, "little") || padding(5)` → `enc_picc = AES-128-CBC-Encrypt(meta_key, iv=0x00*16, plain)` → compute `SV2`, `K_ses`, `trunc_mac = AES-CMAC(K_ses, b"")[1::2]` → emit `start_param = f"{enc_picc.hex().upper()}_{trunc_mac.hex().upper()}"` and `https://t.me/<BOT_USERNAME>?startapp=<start_param>`.

---

## 6. Telegram `initData` HMAC-SHA256 Validation
1. Parse raw query string with `urllib.parse.parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)`.
2. Extract and remove `hash`. Reject (`401 INVALID_INIT_DATA`) if missing.
3. Sort remaining `(key, value)` pairs lexicographically by `key` and join as `"\n".join(f"{k}={v}" for k, v in sorted_pairs)`.
4. Compute `secret_key = HMAC-SHA256(key=b"WebAppData", msg=TELEGRAM_BOT_TOKEN.encode("utf-8"))`.
5. Compute `expected_hash = HMAC-SHA256(key=secret_key, msg=data_check_string.encode("utf-8")).hexdigest()`.
6. Verify `hmac.compare_digest(expected_hash, provided_hash)`.
7. Parse `auth_date = int(params["auth_date"])`; enforce `-30 <= (unix_now - auth_date) <= 300` (allows 30s clock skew, rejects stale payloads with `401 INIT_DATA_EXPIRED`).
8. Parse `user = json.loads(params["user"])` for `telegram_id`, `username`, `first_name`, `last_name`, and read `start_param = params.get("start_param")` from the verified params.

---

## 7. Server-Side RFC 6238 TOTP Window Math
- **Secret:** 20 random bytes per shop, encrypted at rest in `shops.totp_secret_enc` with AES-256-GCM (`AAD = str(shop.id).encode("ascii")`). Never transmitted to any client.
- **Code generation for step `S = floor(unix_ts / 30)`:**
  - `digest = HMAC-SHA1(key=secret_bytes, msg=S.to_bytes(8, "big"))`
  - `offset = digest[-1] & 0x0F`
  - `binary = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF`
  - `code = f"{binary % 1_000_000:06d}"`
- **Verification (`startapp=qr_<shop_slug>_<6-digits>`):**
  - Compute `T = floor(unix_now / 30)`.
  - Check `provided_code` in constant time against `code(T)` and `code(T - 1)` (**never** `T + 1`).
  - Return the matched `totp_time_step` (`T` or `T - 1`) for `totp_claims` uniqueness insertion (`UNIQUE(shop_id, telegram_id, totp_time_step)`).
- **Barista Kiosk Buffer:** Generate `qr_steps` for `S in (T, T + 1, T + 2)` with `valid_from = S * 30` and `valid_until = (S + 1) * 30` (UTC ISO-8601).
