# System Architecture

## 1. High-Level Topology

```mermaid
flowchart TD
    NFC["NTAG 424 DNA Card"] -->|t.me/BOT?startapp=picc_cmac| Phone["Customer Phone (Telegram)"]
    Tablet["Shared Barista Tablet (Browser)"] -->|X-Kiosk-Token Poll| API["FastAPI Backend (apps/api)"]
    Desktop["Merchant / Platform Desktop (Browser)"] -->|/admin Magic Link JWT| API
    Phone -->|Mini App WebView (apps/miniapp)| API
    API -->|Async psycopg v3 (prepare_threshold=None)| PG["PostgreSQL (Supabase)"]
    API -->|Async Post-Commit Receipt / Webhook| TG["Telegram Bot API"]
    Prov["Offline Provisioner CLI (tools/provisioner)"] -->|APDU via ACR1252U| NFC
    Prov -->|Direct SQL Insert (UNASSIGNED)| PG
```

---

## 2. Core Runtime Flows

### 2.1 NFC Tap Claim Flow
1. Customer taps NTAG 424 DNA card → OS opens `https://t.me/<BOT_USERNAME>?startapp=<32-hex-picc>_<16-hex-cmac>` directly in Telegram (zero browser hop).
2. `apps/miniapp` checks `sessionStorage` to see if this exact `start_param` was already processed in the current WebView session (preventing pull-to-refresh or iOS tab-restore duplicates). If already processed, it loads `GET /api/v1/wallet` with the stored 2h JWT.
3. Otherwise, frontend calls `POST /api/v1/tap/preview` with raw `Telegram.WebApp.initData`. Backend verifies `initData`, decrypts `picc`, validates `SDMMAC`, handles `UNASSIGNED`/`REVOKED`/`ALREADY_CLAIMED`/`EXPIRED_TAP`, burns `last_counter` immediately if cooldown/burst is active (Invariant 4), and for fresh eligible taps returns `status = "READY_TO_CLAIM"` without claiming yet.
4. Customer taps the **"Claim Stamp"** button in the Mini App. If `bot_write_access` is not yet granted, the Mini App prompts `Telegram.WebApp.requestWriteAccess()`, then posts `rawInitData` to `POST /api/v1/tap`.
5. `apps/api` runs the atomic DB transaction (`nfc_cards FOR UPDATE` → `loyalty_balances FOR UPDATE`), burns `last_counter = ctr`, increments stamp + atomic rollover, inserts `stamp_events`, and commits.
6. Response returns fresh 2h `session_token` JWT + updated shop/card state; a FastAPI background task renders the shop's ready-made flat stamp card as a 2x retina PNG (`Pillow`) and dispatches it via Telegram Bot `sendPhoto` asynchronously after commit (best-effort, swallowing `403`). The Mini App plays a brief (~700ms) confirmation animation and calls `Telegram.WebApp.close()` so the customer lands immediately on the new stamped card image in the Telegram bot chat.

### 2.2 Barista Backup TOTP QR Claim Flow
1. Shared counter tablet opens `/barista?kiosk=<token>` (no Telegram login required).
2. Tablet polls `GET /api/v1/barista/kiosk-state` every 30s using `X-Kiosk-Token`, receiving 3 pre-computed QR URLs (`T`, `T+1`, `T+2` → ~60s offline resilience) plus `recent_redemptions`. Raw `totp_secret` never leaves `apps/api`.
3. Non-NFC customer scans QR (`https://t.me/<BOT_USERNAME>?startapp=qr_<shop_slug>_<6-digit-totp>`).
4. `POST /api/v1/tap` routes `qr_` prefix → verifies TOTP against `T` or `T-1` (never `T+1`) → inserts `totp_claims` (`UNIQUE(shop_id, telegram_id, totp_time_step)`) → locks `loyalty_balances FOR UPDATE` → runs the exact same burst/cooldown/rollover ledger.

### 2.3 Resumable 60s Reward Redemption + Barista Strip Flow
1. Customer taps **"Claim Free Drink"**, confirms warning modal ("Only tap in front of your barista — expires in 60s"), and calls `POST /api/v1/shops/{slug}/redeem` with 2h JWT.
2. Backend locks `loyalty_balances FOR UPDATE`, verifies `rewards_available >= 1` and no active redemption (`expires_at > NOW()`), decrements `rewards_available`, inserts `redemptions` (`verification_code`, `expires_at = NOW() + 60s`), and commits.
3. Mini App renders the 60s live countdown screen. If refreshed or reopened within 60s, `GET /api/v1/wallet` and `GET /api/v1/shops/{slug}/card` return `active_redemption` so the countdown resumes automatically.
4. Barista Kiosk poll displays active/recent redemptions (last 5 minutes) with the matching 4-char `verification_code` and `reward_title`.

### 2.4 Google Maps Review Quest Trust-Gate Flow
1. Customer taps quest CTA → `POST /api/v1/shops/{slug}/quests/{quest_id}/start` inserts `quest_claims (started_at = NOW())` (`ON CONFLICT DO NOTHING` so re-clicks never reset the timer).
2. Mini App opens the café's Google Maps URL via `Telegram.WebApp.openLink(url)` and displays a 25s return timer.
3. After returning (`>= 25s`), customer taps **"Claim +1 Stamp"** → `POST /api/v1/shops/{slug}/quests/{quest_id}/claim` verifies `verified_visits_count >= min_visits`, `NOW() - started_at >= 25s`, and `completed_at IS NULL`, then locks `loyalty_balances FOR UPDATE`, sets `completed_at = NOW()`, and grants +1 stamp with atomic rollover (**bypassing** the NFC shop cooldown).

### 2.5 Operator Shop Provisioning & 1-Tap Card Binding Flow
1. `platform_admin` creates a shop via `POST /api/v1/platform/shops` (generates encrypted `totp_secret` and assigns owner's `telegram_id` in `shop_admins`).
2. Pre-encoded cards exist in `nfc_cards` with `status = 'UNASSIGNED'`.
3. Café owner taps an unassigned card on their phone → `POST /api/v1/tap` detects `CARD_UNASSIGNED` and returns `bind_context: { can_bind: true, uid_hex, shops: [...] }`.
4. Owner taps **"Bind to Café"** → `POST /api/v1/merchant/shops/{shop_id}/cards/bind` atomically sets `status = 'ACTIVE'`, `shop_id`, and inserts `card_assignments`.

---

## 3. Role & Auth Boundary Matrix

| Role | Identity Source | Credential & Transport | TTL / Revocation | Allowed Surface |
|---|---|---|---|---|
| `customer` | `users.telegram_id` | Raw `initData` on `/tap` & `/auth/telegram` → `Authorization: Bearer <jwt>` | `initData <= 300s`; JWT `2h` | Customer Mini App (`/`), wallet, quests, redemptions |
| `barista_kiosk` | `barista_kiosk_tokens.shop_id` | `X-Kiosk-Token: <opaque>` (SHA-256 hashed in DB) | Valid until `revoked_at` set by Merchant | Barista Kiosk (`/barista?kiosk=...`), `GET /api/v1/barista/kiosk-state` only |
| `merchant_owner` | `shop_admins` (`owner`/`manager`) | Mini App JWT OR `/admin` Bot 1-time magic link (`POST /api/v1/auth/magic-link/exchange`) → `Bearer <jwt>` | Magic link `5m` single-use; JWT `2h` | Merchant Dashboard (`/admin`), shop config, analytics, card bind/revoke, kiosk tokens |
| `platform_admin` | `users.is_platform_admin = true` | Same `telegram_id` JWT (Mini App or `/admin` magic link) | JWT `2h` | Platform Admin (`/platform`), create shops, inspect global card inventory + all merchant routes |

---

## 4. Target Monorepo File Tree

```text
stampingBot/
├── AGENTS.md
├── docker-compose.yml
├── .env.example
├── .gitignore
├── docs/
│   ├── PLAN.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE.md
│   ├── API_CONTRACT.md
│   └── CRYPTO_SPEC.md
├── apps/
│   ├── api/
│   │   ├── pyproject.toml
│   │   ├── alembic.ini
│   │   ├── alembic/
│   │   │   ├── env.py
│   │   │   └── versions/
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── config.py
│   │   │   ├── db.py
│   │   │   ├── models.py
│   │   │   ├── schemas.py
│   │   │   ├── crypto/
│   │   │   │   ├── sdm.py
│   │   │   │   ├── envelope.py
│   │   │   │   ├── telegram.py
│   │   │   │   └── totp.py
│   │   │   ├── services/
│   │   │   │   ├── ledger.py
│   │   │   │   ├── quests.py
│   │   │   │   ├── redemptions.py
│   │   │   │   ├── bot.py
│   │   │   │   └── cards.py
│   │   │   ├── api/
│   │   │   │   ├── deps.py
│   │   │   │   ├── customer.py
│   │   │   │   ├── barista.py
│   │   │   │   ├── merchant.py
│   │   │   │   ├── platform.py
│   │   │   │   ├── webhook.py
│   │   │   │   └── dev.py
│   │   └── tests/
│   │       ├── conftest.py
│   │       ├── test_sdm_kat.py
│   │       ├── test_telegram_auth.py
│   │       ├── test_ledger_concurrency.py
│   │       └── test_api_integration.py
│   └── miniapp/
│       ├── package.json
│       ├── tsconfig.json
│       ├── vite.config.ts
│       ├── tailwind.config.ts
│       ├── index.html
│       └── src/
│           ├── main.tsx
│           ├── App.tsx
│           ├── lib/
│           │   ├── api.ts
│           │   ├── telegram.ts
│           │   └── types.ts
│           ├── pages/
│           │   ├── CustomerWallet.tsx
│           │   ├── MerchantAdmin.tsx
│           │   ├── BaristaKiosk.tsx
│           │   └── PlatformAdmin.tsx
│           └── components/
│               ├── StampCard.tsx
│               ├── RedemptionModal.tsx
│               ├── QuestCard.tsx
│               └── CardBindSheet.tsx
└── tools/
    ├── mock_tap.py
    └── provisioner/
        ├── pyproject.toml
        ├── provisioner/
        │   ├── __init__.py
        │   ├── __main__.py
        │   ├── apdu.py
        │   ├── ndef.py
        │   ├── keys.py
        │   └── db.py
        └── tests/
            └── test_provisioner.py
```

---

## 5. Environment Variables (`.env.example` Inventory)

| Group | Variable | Required By | Purpose |
|---|---|---|---|
| **Runtime** | `ENV` | `api` | `development` \| `staging` \| `production` (gates `/api/v1/dev/*`) |
| | `APP_BASE_URL` | `api` | Public Mini App / Web origin (e.g. `https://app.example.com`) for `/admin` & `/barista` links |
| | `CORS_ORIGINS` | `api` | Comma-separated allowed frontend origins |
| | `JWT_SECRET` | `api` | 32+ byte hex secret for 2h HS256 session JWTs |
| | `JWT_TTL_SECONDS` | `api` | Default `7200` (2 hours) |
| **Database** | `DATABASE_URL` | `api` | Async runtime URL (`postgresql+psycopg://...`, Supabase Transaction Pooler port `6543`) |
| | `DIRECT_DATABASE_URL` | `api`, `provisioner` | Direct/Session URL (port `5432`) for Alembic migrations & provisioner inserts |
| **Telegram** | `TELEGRAM_BOT_TOKEN` | `api` | Bot token for `initData` HMAC-SHA256 verification and Bot API calls |
| | `TELEGRAM_BOT_USERNAME` | `api`, `provisioner` | Bot username without `@` (used in `t.me/<BOT>?startapp=...`) |
| | `TELEGRAM_WEBHOOK_SECRET` | `api` | Secret header value for `X-Telegram-Bot-Api-Secret-Token` |
| | `PLATFORM_ADMIN_TELEGRAM_IDS` | `api` | Comma-separated bootstrap `telegram_id`s marked `is_platform_admin=true` |
| **NTAG 424 DNA** | `SDM_META_KEYS_JSON` | `api`, `provisioner` | JSON map of versioned Key 1s, e.g. `{"v1":"<32-hex>"}` |
| | `ACTIVE_SDM_META_KEY_VERSION` | `provisioner` | Key 1 version written to new card batches (e.g. `v1`) |
| | `KEK_KEYS_JSON` | `api`, `provisioner` | JSON map of 32-byte AES-256-GCM KEKs, e.g. `{"1":"<64-hex>"}` |
| | `ACTIVE_KEK_VERSION` | `api`, `provisioner` | Active integer KEK version for new encryptions (e.g. `1`) |
| **Provisioner Only** | `PROVISIONER_MASTER_KEY` | **`provisioner` ONLY** | 16-byte hex master key for offline AN10922 Key 0 derivation. **NEVER set in `apps/api`.** |
| **Frontend** | `VITE_API_BASE_URL` | `miniapp` | FastAPI base URL (e.g. `https://api.example.com` or `/api` proxy in dev) |
