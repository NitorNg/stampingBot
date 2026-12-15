# Phased Implementation Plan

Follow phases strictly in order. At the start of each phase, read **only** the listed Required Reading docs. After passing a phase's Verification Gate, mark completed tasks `[x]` in this file before ending the turn.

---

## Phase 1: Repo, Schema & Crypto Core
**Required Reading:** `AGENTS.md`, `docs/DATABASE.md`, `docs/CRYPTO_SPEC.md`, `docs/ARCHITECTURE.md` (file tree & `.env.example`).

- [x] Initialize monorepo skeleton (`apps/api`, `apps/miniapp`, `tools/provisioner`, `docker-compose.yml` for local PostgreSQL 16, `.env.example`, `.gitignore`).
- [x] Configure `apps/api` (`pyproject.toml` with FastAPI, SQLAlchemy 2.0, `psycopg[binary]`, Alembic, `pycryptodome`, PyJWT, `httpx`, `pytest`, `pytest-asyncio`) and async DB engine (`prepare_threshold=None` for pooler; `DIRECT_DATABASE_URL` for Alembic).
- [x] Implement SQLAlchemy 2.0 ORM models and initial Alembic migrations for all 12 tables (`shops`, `users`, `shop_admins`, `barista_kiosk_tokens`, `merchant_magic_links`, `nfc_cards`, `card_assignments`, `loyalty_balances`, `stamp_events`, `totp_claims`, `redemptions`, `quest_claims`), constraints, partial unique indexes, `CHECK` constraints, and default-deny Supabase RLS.
- [x] Implement NTAG 424 DNA SDM crypto module (`apps/api/app/crypto/sdm.py`): versioned Key 1 keyring decrypt, `0xC7` header validation, UID & little-endian counter extraction, `SV2` derivation, zero-length `SDMMAC` constant-time verification, and AES-256-GCM envelope encryption/decryption (`uid_hex` / `shop_id` AAD, `kek_version`).
- [x] Implement Telegram `initData` HMAC-SHA256 validator (`auth_date <= 300s`, verified `start_param` extraction) and 2h session JWT signer/verifier (`apps/api/app/crypto/telegram.py`).
- [x] Implement deterministic mock NFC tap generator (`tools/mock_tap.py` + reusable helper) producing valid AES-128-CBC `PICCData` + truncated `SDMMAC` payloads and valid test `initData`.
- [x] Implement core atomic tap ledger service (canonical lock order `nfc_cards FOR UPDATE` → `loyalty_balances FOR UPDATE`, counter burn on `BURST_LIMIT_REACHED`/`COOLDOWN_ACTIVE`, atomic rollover) and full `pytest` suite: NXP AN12196 KAT Vector 1 & Vector 2, replay tests, and real Postgres `asyncio.gather()` concurrency tests.

**Verification Gate:**
```bash
docker compose up -d postgres && cd apps/api && uv run alembic upgrade head && uv run pytest -v
```
- **Expected outcome:** 100% pass across AN12196 KATs (Vector 1 & Vector 2), `initData` tests, replay tests, and concurrent Postgres `FOR UPDATE` race tests:
  - 20 parallel identical taps → exactly 1 `STAMPED`, 19 `ALREADY_CLAIMED`, `stamps == 1`.
  - 10 parallel distinct valid taps in burst window → capped at `burst_max_stamps` (4), remaining 6 return `BURST_LIMIT_REACHED` with `last_counter` burned.
  - Concurrent NFC tap + TOTP QR scan for same `(shop, customer)` → serialized with zero deadlocks or double rollover.
  - Concurrent redemptions when `rewards_available == 1` → exactly 1 succeeds, `rewards_available == 0` (`CHECK >= 0`).

---

## Phase 2: Tap Ledger, Quests, Redemptions & Auth API
**Required Reading:** `AGENTS.md`, `docs/API_CONTRACT.md`, `docs/DATABASE.md`, `docs/CRYPTO_SPEC.md`, `docs/ARCHITECTURE.md`.

- [x] Implement 4-role auth dependencies (`customer` via `initData` / 2h JWT, `barista_kiosk` via SHA-256 `X-Kiosk-Token`, `merchant_owner` via Mini App JWT or `/admin` magic link JWT, `platform_admin`).
- [x] Implement Customer endpoints: `POST /api/v1/auth/telegram`, `POST /api/v1/tap` (NFC + `qr_` TOTP routing, `ALREADY_CLAIMED` vs `EXPIRED_TAP`, `CARD_UNASSIGNED` + `can_bind`), `GET /api/v1/wallet`, `GET /api/v1/shops/{slug}/card`, `POST /api/v1/users/me/write-access`.
- [x] Implement server-side RFC 6238 TOTP service (`T` and `T-1` grace, `totp_claims` uniqueness) and Barista Kiosk endpoint `GET /api/v1/barista/kiosk-state` (`T`, `T+1`, `T+2` QR payloads + recent 5-min redemptions strip; never exposes secret).
- [x] Implement Growth Quest endpoints (`POST /api/v1/shops/{slug}/quests/{quest_id}/start`, `POST /api/v1/shops/{slug}/quests/{quest_id}/claim` with `>= 25s` server trust-gate, `verified_visits_count` check, cooldown bypass, atomic rollover).
- [x] Implement Resumable 60s Redemption endpoint (`POST /api/v1/shops/{slug}/redeem`, active redemption overlap guard, active redemption returned in card/wallet payloads).
- [x] Implement Merchant Admin endpoints (`POST /api/v1/auth/magic-link/exchange`, shop list/patch, analytics, card list/bind/unassign/revoke, kiosk token create/list/revoke) and Platform Admin endpoints (create/list shops, list cards by status).
- [x] Implement Telegram Bot webhook (`POST /api/v1/telegram/webhook` for `/start` and `/admin` 5-min one-time magic link), async post-commit Bot receipt sender (swallowing `403`), and `ENV=development`-only `POST /api/v1/dev/mock-tap`.
- [x] Write full async API integration test suite (`httpx.AsyncClient`) covering every endpoint, role boundary, and status/error code in `docs/API_CONTRACT.md`.

**Verification Gate:**
```bash
cd apps/api && uv run pytest -v
```
- **Expected outcome:** All unit, concurrency, and async API integration tests pass against PostgreSQL with zero failures or skipped integration cases.

---

## Phase 3: Customer Telegram Mini App
**Required Reading:** `AGENTS.md`, `docs/API_CONTRACT.md`, `docs/ARCHITECTURE.md`.

- [x] Scaffold `apps/miniapp` (React + TypeScript + Vite + Tailwind CSS, strict flat minimalist UI — zero gradients, fast cold-start bundle) and Telegram WebApp SDK bridge (`initData`, `ready()`, `expand()`, `openLink()`, `requestWriteAccess()`, `HapticFeedback`).
- [x] Build typed API client with automatic `initData` → 2h JWT session management and `sessionStorage` `start_param` deduplication for iOS/Android reload & tab restoration.
- [x] Build dynamic `theme_json` Loyalty Stamp Card component (logo, flat colors, stamp icon, progress grid, instant tap animation, clean status banners for `STAMPED`, `REWARD_EARNED`, `ALREADY_CLAIMED`, `EXPIRED_TAP`, `BURST_LIMIT_REACHED`, `COOLDOWN_ACTIVE`).
- [x] Build Multi-Shop Wallet switcher (all tapped cafés, reward badges, opt-in Telegram receipt toggle via `requestWriteAccess()`).
- [x] Build Google Maps Review Quest UI (`start` → `Telegram.WebApp.openLink` → 25s client timer backed by server trust-gate → `claim` stamp animation).
- [x] Build Resumable 60s Redemption flow (confirmation modal → `POST .../redeem` → live 60s animated countdown with shop name, reward title, 4-char code; auto-resumes on reopen/refresh).

**Verification Gate:**
```bash
cd apps/miniapp && npm run typecheck && npm run build
```
- **Expected outcome:** Clean TypeScript check and production Vite build, PLUS manual E2E verification in real Telegram via HTTPS tunnel using `tools/mock_tap.py`-generated `?startapp=<picc>_<cmac>` links confirming instant stamp animation, wallet switching, quest claim, and resumable 60s redemption countdown.

---

## Phase 4: Merchant, Barista Kiosk & Platform Admin UI
**Required Reading:** `AGENTS.md`, `docs/API_CONTRACT.md`, `docs/ARCHITECTURE.md`.

- [x] Build route/role shell separating Customer Mini App (`/`), Merchant Admin (`/admin` via Mini App admin tab or `/admin` Bot magic link on desktop), Barista Kiosk (`/barista?kiosk=<token>`), and Platform Admin (`/platform`).
- [x] Build Platform Admin UI: create shop + assign owner `telegram_id`, inspect `UNASSIGNED`/`ACTIVE`/`REVOKED` card inventory.
- [x] Build 1-Tap NFC Card Binding UX: when a Merchant/Platform Admin taps an `UNASSIGNED` card (`CARD_UNASSIGNED` + `can_bind: true`), display a 5-second "Bind to Shop" sheet; support card unassign/revoke in Merchant Admin.
- [x] Build Merchant Admin Dashboard: live preview `theme_json` editor, `quests_json` & burst/cooldown config editor, Barista kiosk link generator/revoker, and shop analytics.
- [x] Build standalone Barista Kiosk view (`/barista?kiosk=<token>`): works on shared counter tablets without Telegram login, renders large flat rotating 30s QR using 3-step buffered payloads (~60s Wi-Fi resilience) + live **Recent Redemptions** strip (4-char code, reward title, timer).

**Verification Gate:**
```bash
cd apps/miniapp && npm run typecheck && npm run build
```
- **Expected outcome:** Clean build PLUS full E2E flow: Platform Admin creates shop → Merchant 1-tap binds mock NFC card → Customer taps mock link & earns stamps → Merchant customizes theme → Customer redeems reward → Barista Kiosk shows matching 4-char code in live recent-redemptions strip and rotates backup QR.

---

## Phase 5: `tools/provisioner` Hardware CLI
**Required Reading:** `AGENTS.md`, `docs/CRYPTO_SPEC.md`, `docs/DATABASE.md`.

- [x] Scaffold isolated `tools/provisioner` Python package (`pyscard`, `pycryptodome`, `psycopg`, `typer`) with offline AN10922 Key 0 diversification (`PROVISIONER_MASTER_KEY` isolated from `apps/api`).
- [x] Implement NTAG 424 DNA APDU pipeline for ACS ACR1252U: `SelectApp` → `AuthEV2First` (factory Key 0) → `GetCardUID` → File `0x02` NDEF build with exact offset math (`22 + L`, `55 + L`) → `WriteData` → `ChangeFileSettings` (SDM enabled, `SDMMetaRead`=Key 1, `SDMFileRead`=Key 2, Read=`0xE`, Write=`0x0`) → `ChangeKey` (Key 1, Key 2, Key 0) → DB `INSERT` into `nfc_cards` (`UNASSIGNED`, Key 2 encrypted with AES-256-GCM + `uid_hex` AAD).
- [x] Implement `--dry-run` mode with mock APDU transport simulating ACR1252U + blank NTAG 424 DNA card and cross-verifying generated tap payloads against `apps/api`'s SDM verifier.
- [x] Write unit tests for AN10922 Key 0 derivation, NDEF byte offsets across bot username lengths, `ChangeFileSettings` payload encoding, and batch dry-run provisioning.

**Verification Gate:**
```bash
cd tools/provisioner && uv run pytest -v && uv run python -m provisioner --dry-run --count 3 --bot-username CafeStampBot
```
- **Expected outcome:** All provisioner unit tests pass and dry-run batch output decodes cleanly through `apps/api`'s NTAG 424 DNA SDM verifier.

---

## Pre-Release Security TODOs
- [ ] **Re-enable 5-minute Telegram `initData` expiry (`auth_date <= 300s`):** Remove `DEV_DISABLE_INIT_DATA_EXPIRY=true` from `apps/api/.env` (and optionally remove the `dev_disable_init_data_expiry` dev bypass in `apps/api/app/config.py` and `apps/api/app/api/customer.py`), and ensure `ENV=production` is set on deploy.
