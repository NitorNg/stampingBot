# Database Schema & Transactional Locking Spec

## 1. Supabase, Pooling & RLS Rules
- **Runtime Async Connection (`DATABASE_URL`):** `postgresql+psycopg://...` targeting Supabase Transaction Pooler (port `6543`) with `connect_args={"prepare_threshold": None}` (disables server-side prepared statements incompatible with PgBouncer transaction mode).
- **Migrations (`DIRECT_DATABASE_URL`):** Alembic runs exclusively against the Direct/Session connection (port `5432`).
- **Default-Deny RLS:** Because `apps/api` is the sole database writer, every table MUST run `ALTER TABLE <name> ENABLE ROW LEVEL SECURITY;` with **zero** `anon` / `authenticated` policies so Supabase PostgREST cannot expose any row via the public `anon` key.

---

## 2. Tables, Constraints & Indexes (12 Tables)

### `shops`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `slug` | `TEXT` | `NOT NULL UNIQUE` (lowercase `[a-z0-9-]`, used in `qr_<slug>_<code>`) |
| `name` | `TEXT` | `NOT NULL` |
| `theme_json` | `JSONB` | `NOT NULL DEFAULT '{}'::jsonb` |
| `quests_json` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` |
| `stamps_required` | `INTEGER` | `NOT NULL DEFAULT 10 CHECK (stamps_required >= 1)` |
| `reward_title` | `TEXT` | `NOT NULL DEFAULT 'Free Coffee'` |
| `burst_max_stamps` | `INTEGER` | `NOT NULL DEFAULT 4 CHECK (burst_max_stamps >= 1)` |
| `burst_window_seconds` | `INTEGER` | `NOT NULL DEFAULT 60 CHECK (burst_window_seconds >= 1)` |
| `cooldown_seconds` | `INTEGER` | `NOT NULL DEFAULT 7200 CHECK (cooldown_seconds >= 0)` |
| `totp_secret_enc` | `BYTEA` | `NOT NULL` (AES-256-GCM ciphertext + tag, AAD = `str(id)`) |
| `totp_secret_nonce` | `BYTEA` | `NOT NULL` (12-byte GCM nonce) |
| `totp_kek_version` | `SMALLINT` | `NOT NULL DEFAULT 1` |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### `users`
| Column | Type | Constraints / Notes |
|---|---|---|
| `telegram_id` | `BIGINT` | `PRIMARY KEY` |
| `username` | `TEXT` | `NULL` |
| `first_name` | `TEXT` | `NULL` |
| `last_name` | `TEXT` | `NULL` |
| `bot_write_access` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` |
| `is_platform_admin` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### `shop_admins`
| Column | Type | Constraints / Notes |
|---|---|---|
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `role` | `TEXT` | `NOT NULL CHECK (role IN ('owner', 'manager'))` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
- **PK:** `PRIMARY KEY (shop_id, telegram_id)`
- **Index:** `idx_shop_admins_telegram_id ON shop_admins (telegram_id)`

### `barista_kiosk_tokens`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `label` | `TEXT` | `NOT NULL` (e.g. `"Main Counter iPad"`) |
| `token_hash` | `TEXT` | `NOT NULL UNIQUE` (SHA-256 hex of raw opaque token; raw token never stored) |
| `revoked_at` | `TIMESTAMPTZ` | `NULL` |
| `last_used_at` | `TIMESTAMPTZ` | `NULL` |
| `created_by` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id)` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
- **Index:** `idx_kiosk_tokens_shop ON barista_kiosk_tokens (shop_id) WHERE revoked_at IS NULL`

### `merchant_magic_links`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `token_hash` | `TEXT` | `NOT NULL UNIQUE` (SHA-256 hex of 1-time `/admin` bot login token) |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` (`NOW() + 5 minutes`) |
| `used_at` | `TIMESTAMPTZ` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### `nfc_cards`
| Column | Type | Constraints / Notes |
|---|---|---|
| `uid_hex` | `CHAR(14)` | `PRIMARY KEY` (14 uppercase hex chars = 7-byte NTAG 424 DNA UID) |
| `shop_id` | `UUID` | `NULL REFERENCES shops(id) ON DELETE SET NULL` |
| `status` | `TEXT` | `NOT NULL DEFAULT 'UNASSIGNED' CHECK (status IN ('UNASSIGNED', 'ACTIVE', 'REVOKED'))` |
| `meta_key_version` | `TEXT` | `NOT NULL DEFAULT 'v1'` |
| `file_read_key_enc` | `BYTEA` | `NOT NULL` (AES-256-GCM ciphertext + tag, AAD = `uid_hex`) |
| `file_read_key_nonce` | `BYTEA` | `NOT NULL` (12-byte GCM nonce) |
| `kek_version` | `SMALLINT` | `NOT NULL DEFAULT 1` |
| `last_counter` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (last_counter >= 0)` (NEVER reset on reassignment) |
| `last_claimed_by` | `BIGINT` | `NULL REFERENCES users(telegram_id)` |
| `last_claimed_at` | `TIMESTAMPTZ` | `NULL` |
| `batch_label` | `TEXT` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
- **Indexes:** `idx_nfc_cards_shop_status ON nfc_cards (shop_id, status)`

### `card_assignments`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `uid_hex` | `CHAR(14)` | `NOT NULL REFERENCES nfc_cards(uid_hex) ON DELETE CASCADE` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `assigned_by` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id)` |
| `assigned_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `unassigned_at` | `TIMESTAMPTZ` | `NULL` |
- **Partial Unique Index:** `uq_card_assignments_active ON card_assignments (uid_hex) WHERE unassigned_at IS NULL`

### `loyalty_balances`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `stamps` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (stamps >= 0)` |
| `rewards_available` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (rewards_available >= 0)` |
| `total_stamps_earned` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (total_stamps_earned >= 0)` |
| `verified_visits_count` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (verified_visits_count >= 0)` (increments on `nfc` & `totp_qr` only) |
| `burst_started_at` | `TIMESTAMPTZ` | `NULL` |
| `burst_count` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (burst_count >= 0)` |
| `last_stamped_at` | `TIMESTAMPTZ` | `NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
- **Unique:** `UNIQUE (shop_id, telegram_id)`
- **Index:** `idx_loyalty_balances_telegram_id ON loyalty_balances (telegram_id, updated_at DESC)`

### `stamp_events`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` (snapshotted at event time) |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `source` | `TEXT` | `NOT NULL CHECK (source IN ('nfc', 'totp_qr', 'quest'))` |
| `uid_hex` | `CHAR(14)` | `NULL REFERENCES nfc_cards(uid_hex)` |
| `nfc_counter` | `INTEGER` | `NULL` |
| `totp_time_step` | `BIGINT` | `NULL` |
| `quest_id` | `TEXT` | `NULL` |
| `stamps_delta` | `INTEGER` | `NOT NULL DEFAULT 1 CHECK (stamps_delta >= 0)` |
| `triggered_reward` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` |
| `outcome` | `TEXT` | `NOT NULL CHECK (outcome IN ('STAMPED', 'REWARD_EARNED', 'COOLDOWN_ACTIVE', 'BURST_LIMIT_REACHED'))` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
- **Partial Unique Index (belt-and-suspenders replay guard):** `uq_stamp_events_nfc_counter ON stamp_events (uid_hex, nfc_counter) WHERE uid_hex IS NOT NULL AND nfc_counter IS NOT NULL`
- **Index:** `idx_stamp_events_shop_created ON stamp_events (shop_id, created_at DESC)`

### `totp_claims`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `totp_time_step` | `BIGINT` | `NOT NULL` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
- **Unique:** `UNIQUE (shop_id, telegram_id, totp_time_step)` (allows multiple customers to scan the same 30s QR while blocking duplicate scans by the same customer)

### `redemptions`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `reward_title` | `TEXT` | `NOT NULL` |
| `verification_code` | `CHAR(4)` | `NOT NULL` (uppercase `[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]`, no ambiguous `0/O/1/I`) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` (`created_at + INTERVAL '60 seconds'`) |
- **Indexes:**
  - `idx_redemptions_active_user ON redemptions (shop_id, telegram_id, expires_at DESC)`
  - `idx_redemptions_barista_strip ON redemptions (shop_id, created_at DESC)`

### `quest_claims`
| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` |
| `shop_id` | `UUID` | `NOT NULL REFERENCES shops(id) ON DELETE CASCADE` |
| `telegram_id` | `BIGINT` | `NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE` |
| `quest_id` | `TEXT` | `NOT NULL` |
| `started_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `completed_at` | `TIMESTAMPTZ` | `NULL` |
- **Unique:** `UNIQUE (shop_id, telegram_id, quest_id)`

---

## 3. Transactional Locking & Ledger State Machine

### 3.1 Canonical Lock Order (Deadlock-Free)
Inside a single PostgreSQL transaction:
1. **Upsert `users`** (`INSERT ... ON CONFLICT (telegram_id) DO UPDATE ...`).
2. **If NFC tap:** `SELECT * FROM nfc_cards WHERE uid_hex = $1 FOR UPDATE`.
3. **Ensure & lock `loyalty_balances`:**
   - `INSERT INTO loyalty_balances (shop_id, telegram_id) VALUES ($1, $2) ON CONFLICT (shop_id, telegram_id) DO NOTHING;`
   - `SELECT * FROM loyalty_balances WHERE shop_id = $1 AND telegram_id = $2 FOR UPDATE;`
4. Never acquire `nfc_cards` after `loyalty_balances`. TOTP QR, quests, and redemptions only lock `loyalty_balances`.

### 3.2 Burst Window, Cooldown & Counter Burn
Given `now`, shop rules (`burst_max_stamps=4`, `burst_window_seconds=60`, `cooldown_seconds=7200`), and locked `loyalty_balances`:
1. If `burst_started_at IS NULL` or `(now - burst_started_at) >= cooldown_seconds`:
   - Set `burst_started_at = now`, `burst_count = 1` → **ALLOW**.
2. Else if `(now - burst_started_at) <= burst_window_seconds`:
   - If `burst_count < burst_max_stamps`: set `burst_count += 1` → **ALLOW**.
   - Else: **REJECT** with `BURST_LIMIT_REACHED` (`retry_after_seconds = ceil(cooldown_seconds - elapsed)`).
3. Else (`burst_window_seconds < elapsed < cooldown_seconds`):
   - **REJECT** with `COOLDOWN_ACTIVE` (`retry_after_seconds = ceil(cooldown_seconds - elapsed)`).
4. **Counter Burn Rule (NFC only):** Whenever `ctr > last_counter` and `SDMMAC` is valid, ALWAYS update `nfc_cards.last_counter = ctr`, `last_claimed_by = telegram_id`, `last_claimed_at = now` and insert a `stamp_events` row (`stamps_delta = 0`) even on `BURST_LIMIT_REACHED` or `COOLDOWN_ACTIVE` so the tap URL cannot be stockpiled and replayed after cooldown expires.

### 3.3 Atomic Stamp Rollover & Quest Cooldown Bypass
- **Rollover:**
  ```python
  new_stamps = balance.stamps + 1
  triggered_reward = False
  if new_stamps >= shop.stamps_required:
      new_stamps -= shop.stamps_required
      balance.rewards_available += 1
      triggered_reward = True
  balance.stamps = new_stamps
  balance.total_stamps_earned += 1
  if source in ("nfc", "totp_qr"):
      balance.verified_visits_count += 1
  ```
- **Quest claim:** Bypasses burst/cooldown completely (does not read or mutate `burst_started_at`/`burst_count`), requires `completed_at IS NULL`, `NOW() - started_at >= 25s`, and `verified_visits_count >= quest.min_visits`, then runs the exact same atomic rollover helper.

### 3.4 Card Reassignment Invariant
- Binding an `UNASSIGNED` card sets `nfc_cards.shop_id = target_shop_id`, `status = 'ACTIVE'`, and inserts an open `card_assignments` row (`unassigned_at = NULL`).
- Unassigning closes `card_assignments.unassigned_at = NOW()`, sets `nfc_cards.shop_id = NULL`, `status = 'UNASSIGNED'`, and **never** resets `nfc_cards.last_counter`. Historical `stamp_events.shop_id` remains untouched.
