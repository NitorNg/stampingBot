# AGENTS.md — Café Loyalty NFC + Telegram Mini App SaaS

## 1. Project Overview
Multi-tenant B2B café loyalty SaaS powered by **NTAG 424 DNA** NFC cards and a single **Telegram Mini App** (1 bot, infinite shops).
- **Primary flow:** Customer taps NFC card → `https://t.me/<BOT_USERNAME>?startapp=<32-hex-picc>_<16-hex-cmac>` → Mini App posts `initData` to `POST /api/v1/tap` → atomic cryptographic verification + stamp/rollover → instant flat animated stamp + optional async Telegram Bot receipt.
- **v1 Non-Goals:** No Apple Wallet / Google Wallet passes, no native iOS/Android app, no POS webhooks, no public self-serve café signup (shops are operator-provisioned).

## 2. Monorepo Layout
- `apps/api`: Python 3.12 + FastAPI + SQLAlchemy 2.0 (async `psycopg` v3) + Alembic + `pycryptodome` + Telegram Bot webhook/messaging. Managed with `uv`.
- `apps/miniapp`: React + TypeScript + Vite + Tailwind CSS. Serves Customer Mini App (`/`), Merchant Admin (`/admin`), Barista Kiosk (`/barista`), and Platform Admin (`/platform`).
- `tools/provisioner`: Isolated Python CLI (`pyscard`) for batch-encoding blank NTAG 424 DNA cards on an ACS ACR1252U reader and registering `UNASSIGNED` inventory into PostgreSQL.
- `tools/mock_tap.py`: Deterministic Python mock NFC tap generator producing real AES-128-CBC `PICCData` + truncated `SDMMAC` payloads and dev `initData` (zero hardware required).

## 3. Exact Dev & Test Commands
- **Start local Postgres:** `docker compose up -d postgres`
- **Backend deps:** `cd apps/api && uv sync`
- **Run DB migrations:** `cd apps/api && uv run alembic upgrade head`
- **Run API dev server:** `cd apps/api && uv run uvicorn app.main:app --reload --port 8000`
- **Run API test suite (requires Postgres):** `cd apps/api && uv run pytest -v`
- **Frontend deps:** `cd apps/miniapp && npm install`
- **Frontend dev server:** `cd apps/miniapp && npm run dev`
- **Frontend typecheck & build:** `cd apps/miniapp && npm run typecheck && npm run build`
- **Generate mock NFC tap:** `cd apps/api && uv run python ../../tools/mock_tap.py --uid <14-hex> --counter <int>`
- **Provisioner tests & dry-run:** `cd tools/provisioner && uv run pytest -v`

## 4. Hard Engineering Invariants (NEVER VIOLATE)
1. **Never trust `initDataUnsafe` server-side:** Always verify raw `initData` HMAC-SHA256 (`HMAC-SHA256("WebAppData", BOT_TOKEN)`) with `auth_date <= 300s`, and extract `start_param` from the **verified** `initData` payload.
2. **Never expose `totp_secret` to any browser/client:** `shops.totp_secret_enc` stays strictly server-side; Barista Kiosk only receives short-window QR URLs (`T`, `T+1`, `T+2`) via a revocable kiosk token.
3. **Canonical row locking in one atomic transaction:** Always lock in strict order — `nfc_cards FOR UPDATE` (if NFC) → `loyalty_balances FOR UPDATE` — to prevent double-claims, double-redemptions, and deadlocks across NFC, TOTP QR, quests, and redemptions.
4. **Burn `nfc_cards.last_counter` on valid cooldown/burst taps:** Any cryptographically valid NFC tap (`ctr > last_counter` + valid `cmac`) MUST advance `last_counter = ctr`, even when rejected with `COOLDOWN_ACTIVE` or `BURST_LIMIT_REACHED`, so tap URLs cannot be stockpiled and replayed later.
5. **Encrypt secrets at rest & isolate Key 0:** Per-card `SDMFileReadKey` (Key 2) and `shops.totp_secret` MUST be encrypted at rest with AES-256-GCM (`uid_hex` / `shop_id` as AAD, versioned KEK). Key 0 (`AppMasterKey`) is derived offline via AN10922 inside `tools/provisioner` only and NEVER exists in `apps/api`.
6. **Preserve counter & shop history on reassignment:** Never reset `nfc_cards.last_counter` when reassigning a card between shops; always snapshot `shop_id` on `stamp_events`.
7. **Supabase PgBouncer & RLS safety:** Set `prepare_threshold=None` on async `psycopg` connections for Transaction Pooling (port `6543`); run Alembic against `DIRECT_DATABASE_URL` (port `5432`); keep default-deny RLS enabled on every table.
8. **Minimalist flat UI:** Strictly flat design — no gradients, no heavy drop shadows, fast cold-start bundle.
9. **Async best-effort Bot receipts:** Dispatch Telegram Bot `sendMessage` receipts asynchronously *after* DB commit and swallow `403 Forbidden`.

## 5. Documentation Map (Load Only What Your Phase Needs)
- `docs/PLAN.md`: Phased execution checklist (Phases 1–5), required reading per phase, and runnable verification gates.
- `docs/ARCHITECTURE.md`: Runtime flows, 4-role auth boundary matrix, target file tree, and `.env.example` variable inventory.
- `docs/DATABASE.md`: Complete 12-table PostgreSQL/Supabase schema, constraints, indexes, RLS, and transactional locking/burst/rollover rules.
- `docs/API_CONTRACT.md`: FastAPI endpoints by role, auth headers, exact JSON request/response payloads, status/error code catalog, and `theme_json`/`quests_json` schemas.
- `docs/CRYPTO_SPEC.md`: NTAG 424 DNA SDM (NXP AN12196), Key 0/1/2 hierarchy, File `0x02` NDEF byte offsets, verified KAT vectors, mock tap generator, `initData` HMAC, and TOTP math.

## 6. Phase Completion Rule
After passing any phase verification gate, **update the completed `[ ]` checkboxes to `[x]` in `docs/PLAN.md` before finishing your turn.**
