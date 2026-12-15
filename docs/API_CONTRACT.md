# API Contract

Base prefix: `/api/v1` (except `GET /health`). All timestamps are ISO-8601 UTC.

---

## 1. Auth Headers & Common Error Envelope

| Role | Header / Body Auth |
|---|---|
| Customer (`/tap/preview`, `/tap`, `/auth/telegram`) | Raw `initData` string in JSON body (`auth_date <= 300s`). Returns 2h `session_token` JWT. |
| Customer (wallet, quests, redeem) | `Authorization: Bearer <session_token>` |
| Barista Kiosk | `X-Kiosk-Token: <opaque_token>` |
| Merchant Admin / Platform Admin | `Authorization: Bearer <session_token>` (from Mini App or `/admin` magic link exchange) |
| Telegram Webhook | `X-Telegram-Bot-Api-Secret-Token: <TELEGRAM_WEBHOOK_SECRET>` |

Standard error response (`4xx` / `5xx`):
```json
{
  "error": {
    "code": "QUEST_TOO_EARLY",
    "message": "Please wait before claiming this quest.",
    "details": { "wait_seconds": 14 }
  }
}
```

---

## 2. Machine-Readable Status & Error Code Catalog

### Tap Outcome Codes (`200 OK` on `POST /api/v1/tap/preview` & `POST /api/v1/tap`)
| Code | Meaning | Frontend Action |
|---|---|---|
| `READY_TO_CLAIM` | Valid fresh NFC/QR tap previewed (no stamp committed yet) | Render card + primary **"Claim Stamp (+1)"** button |
| `STAMPED` | +1 stamp added (+ async Telegram Bot PNG sent) | Play stamp animation + haptic success + auto-close Mini App (~700ms) |
| `REWARD_EARNED` | Stamp triggered rollover (`rewards_available += 1`, + async Telegram Bot PNG sent) | Play reward celebration + auto-close Mini App (~700ms) |
| `ALREADY_CLAIMED` | Caller re-submitted their own already-claimed NFC counter or TOTP step | Render card cleanly without error banner |
| `EXPIRED_TAP` | Another user's already-claimed NFC link was opened | Render caller's own card for that shop + neutral "Tap card again" hint |
| `BURST_LIMIT_REACHED` | Caller hit `burst_max_stamps` in active burst window (counter burned) | Render card + show `retry_after_seconds` notice |
| `COOLDOWN_ACTIVE` | Caller tapped during shop cooldown (counter burned) | Render card + show `retry_after_seconds` notice |
| `CARD_UNASSIGNED` | Valid NFC card is `UNASSIGNED` | If `bind_context.can_bind`, show 1-tap Bind sheet; else "Card not activated yet" |

### Error Codes (`4xx`)
| HTTP | Code | Trigger |
|---|---|---|
| `400` | `INVALID_START_PARAM` | Unrecognized `start_param` format |
| `400` | `INVALID_NFC_PAYLOAD` | Bad hex length, `plain[0] != 0xC7`, or `SDMMAC` mismatch |
| `400` | `INVALID_TOTP_CODE` | TOTP does not match `T` or `T-1` |
| `400` | `CARD_REVOKED` | Card `status == 'REVOKED'` |
| `400` | `SHOP_INACTIVE` | Shop `is_active == false` |
| `400` | `NO_REWARDS_AVAILABLE` | `rewards_available < 1` on redeem |
| `400` | `ACTIVE_REDEMPTION_EXISTS` | Unexpired redemption already active for `(shop, user)` |
| `400` | `QUEST_NOT_STARTED` | Claim called before `/start` |
| `400` | `QUEST_TOO_EARLY` | `< 25s` elapsed since `started_at` (`details.wait_seconds`) |
| `400` | `QUEST_ALREADY_COMPLETED` | Quest already claimed |
| `400` | `QUEST_INSUFFICIENT_VISITS` | `verified_visits_count < min_visits` (`details.required_visits`, `details.current_visits`) |
| `401` | `INVALID_INIT_DATA` | Telegram HMAC-SHA256 verification failed |
| `401` | `INIT_DATA_EXPIRED` | `auth_date` older than 300s |
| `401` | `INVALID_SESSION_TOKEN` | Missing, expired, or invalid Bearer JWT |
| `401` | `INVALID_KIOSK_TOKEN` | Unknown or revoked `X-Kiosk-Token` |
| `401` | `MAGIC_LINK_EXPIRED` | `/admin` magic link invalid, expired, or already used |
| `403` | `FORBIDDEN_ROLE` | Caller lacks `shop_admin` or `platform_admin` permission |
| `404` | `SHOP_NOT_FOUND` | Unknown `shop_id` or `slug` |
| `404` | `CARD_NOT_FOUND` | Unknown `uid_hex` |
| `404` | `QUEST_NOT_FOUND` | Unknown `quest_id` in `shops.quests_json` |

---

## 3. Shared JSON Schemas (`theme_json` & `quests_json`)

```json
// shops.theme_json (ready-made strictly flat preset — resolved server-side from design_id)
// Supported design_id values: espresso_noir, matcha_house, oat_minimal, roastery_cobalt, berry_bakery, nordic_slate
{
  "design_id": "espresso_noir",
  "bg_color": "#F8F7F4",
  "card_color": "#141414",
  "accent_color": "#E05A2B",
  "text_color": "#FFFFFF",
  "logo_url": null,
  "stamp_icon": "coffee"
}
```

```json
// shops.quests_json
[
  {
    "id": "google_maps_review",
    "type": "google_maps_review",
    "title": "Leave a Google Maps Review",
    "description": "Rate us on Google Maps for +1 free stamp.",
    "url": "https://g.page/r/example/review",
    "reward_stamps": 1,
    "min_visits": 2,
    "delay_seconds": 25,
    "enabled": true
  }
]
```

---

## 4. Endpoints by Role

### 4.1 Health & Telegram Webhook
- `GET /health` → `200 OK` `{ "status": "ok" }`
- `POST /api/v1/telegram/webhook` (Header `X-Telegram-Bot-Api-Secret-Token`) → Handles `/start` (sets `bot_write_access=true` + welcome message), `/id`, `/merchant` (if `shop_admin` or `platform_admin`, creates 5-min `merchant_magic_links` row and replies with `${APP_BASE_URL}/admin?magic=<raw_token>`), and `/admin` (hidden from Telegram's `/` command menu; `platform_admin` only, replies with `${APP_BASE_URL}/platform?magic=<raw_token>`). Returns `200 OK`.

### 4.2 Customer Endpoints

#### `POST /api/v1/auth/telegram`
- **Request:** `{ "init_data": "<raw Telegram.WebApp.initData>" }`
- **Response (`200 OK`):**
```json
{
  "session_token": "<jwt>",
  "expires_in": 7200,
  "user": {
    "telegram_id": 123456789,
    "username": "alice",
    "first_name": "Alice",
    "bot_write_access": false,
    "is_platform_admin": false,
    "admin_shop_ids": []
  }
}
```

#### `POST /api/v1/tap`
- **Request:** `{ "init_data": "<raw Telegram.WebApp.initData>" }` (`start_param` is extracted from verified `init_data` server-side).
- **Response (`200 OK`):**
```json
{
  "status": "STAMPED",
  "session_token": "<jwt>",
  "retry_after_seconds": null,
  "shop": {
    "id": "uuid",
    "slug": "roast-lab",
    "name": "Roast Lab",
    "theme_json": {},
    "stamps_required": 10,
    "reward_title": "Free Latte"
  },
  "card": {
    "stamps": 4,
    "rewards_available": 0,
    "total_stamps_earned": 4,
    "verified_visits_count": 4
  },
  "active_redemption": null,
  "bind_context": null
}
```
*(When `status == "CARD_UNASSIGNED"`, `shop` and `card` are `null`, and `bind_context` is `{ "can_bind": true, "uid_hex": "04DE5F1EACC040", "shops": [{"id": "...", "name": "..."}] }` for admins or `{ "can_bind": false }` for customers.)*

#### `GET /api/v1/wallet` (`Bearer`)
- **Response (`200 OK`):** `{ "cards": [ { "shop": {...}, "card": {...}, "active_redemption": {...} | null } ] }`

#### `GET /api/v1/shops/{slug}/card` (`Bearer`)
- **Response (`200 OK`):** `{ "shop": {...}, "card": {...}, "active_redemption": {...} | null, "quests": [ { "id": "...", "title": "...", "url": "...", "min_visits": 2, "delay_seconds": 25, "status": "LOCKED" | "AVAILABLE" | "STARTED" | "COMPLETED", "started_at": null } ] }`

#### `POST /api/v1/users/me/write-access` (`Bearer`)
- **Request:** `{ "granted": true }` → **Response (`200 OK`):** `{ "bot_write_access": true }`

#### `POST /api/v1/shops/{slug}/quests/{quest_id}/start` (`Bearer`)
- **Response (`200 OK`):** `{ "quest_id": "google_maps_review", "started_at": "2026-12-14T15:00:00Z", "delay_seconds": 25 }`

#### `POST /api/v1/shops/{slug}/quests/{quest_id}/claim` (`Bearer`)
- **Response (`200 OK`):** `{ "status": "STAMPED" | "REWARD_EARNED", "card": { "stamps": 5, "rewards_available": 0, "total_stamps_earned": 5, "verified_visits_count": 4 } }`

#### `POST /api/v1/shops/{slug}/redeem` (`Bearer`)
- **Response (`200 OK`):**
```json
{
  "redemption": {
    "id": "uuid",
    "shop_name": "Roast Lab",
    "reward_title": "Free Latte",
    "verification_code": "7K4M",
    "created_at": "2026-12-14T15:10:00Z",
    "expires_at": "2026-12-14T15:11:00Z"
  },
  "card": { "stamps": 4, "rewards_available": 0, "total_stamps_earned": 14, "verified_visits_count": 14 }
}
```

---

### 4.3 Barista Kiosk Endpoints (`X-Kiosk-Token`)

#### `GET /api/v1/barista/kiosk-state`
- **Response (`200 OK`):**
```json
{
  "shop": { "id": "uuid", "slug": "roast-lab", "name": "Roast Lab", "theme_json": {} },
  "server_time": "2026-12-14T15:10:12Z",
  "qr_steps": [
    {
      "valid_from": "2026-12-14T15:10:00Z",
      "valid_until": "2026-12-14T15:10:30Z",
      "startapp_url": "https://t.me/CafeStampBot?startapp=qr_roast-lab_482910"
    }
  ],
  "recent_redemptions": [
    {
      "id": "uuid",
      "verification_code": "7K4M",
      "reward_title": "Free Latte",
      "created_at": "2026-12-14T15:10:00Z",
      "expires_at": "2026-12-14T15:11:00Z"
    }
  ]
}
```
*(`qr_steps` contains exactly 3 steps: `T`, `T+1`, `T+2`. `recent_redemptions` returns redemptions created in the last 5 minutes, newest first.)*

---

### 4.4 Merchant Admin Endpoints (`Bearer` — `shop_admin` or `platform_admin`)

- `POST /api/v1/auth/magic-link/exchange` (Public) — Request: `{ "token": "<raw_token>" }` → Response (`200 OK`): same shape as `/auth/telegram`.
- `GET /api/v1/merchant/shops` → `{ "shops": [...] }`
- `PATCH /api/v1/merchant/shops/{shop_id}` — Request (partial): `{ "name"?, "theme_json"?, "quests_json"?, "stamps_required"?, "reward_title"?, "burst_max_stamps"?, "burst_window_seconds"?, "cooldown_seconds"? }` → `{ "shop": {...} }`
- `GET /api/v1/merchant/shops/{shop_id}/analytics` → `{ "taps_today": 12, "taps_7d": 84, "taps_30d": 310, "unique_customers": 142, "redemptions_30d": 19, "recent_events": [...] }`
- `GET /api/v1/merchant/shops/{shop_id}/cards` → `{ "cards": [ { "uid_hex": "...", "status": "ACTIVE", "last_counter": 42, "last_claimed_at": "..." } ] }`
- `POST /api/v1/merchant/shops/{shop_id}/cards/bind` — Request: `{ "uid_hex": "04DE5F1EACC040" }` → `{ "card": {...} }`
- `POST /api/v1/merchant/shops/{shop_id}/cards/{uid_hex}/unassign` → `{ "card": {...} }`
- `POST /api/v1/merchant/shops/{shop_id}/cards/{uid_hex}/revoke` → `{ "card": {...} }`
- `GET /api/v1/merchant/shops/{shop_id}/kiosk-tokens` → `{ "tokens": [ { "id": "...", "label": "...", "last_used_at": null, "revoked_at": null, "created_at": "..." } ] }`
- `POST /api/v1/merchant/shops/{shop_id}/kiosk-tokens` — Request: `{ "label": "Counter iPad" }` → `201 Created` `{ "id": "...", "label": "Counter iPad", "raw_token": "...", "kiosk_url": "https://app.example.com/barista?kiosk=..." }` *(shown once)*
- `DELETE /api/v1/merchant/shops/{shop_id}/kiosk-tokens/{token_id}` → `200 OK` `{ "revoked": true }`

---

### 4.5 Platform Admin Endpoints (`Bearer` — `is_platform_admin == true`)

- `POST /api/v1/platform/shops` — Request: `{ "slug": "roast-lab", "name": "Roast Lab", "owner_telegram_id": 123456789, "stamps_required": 10, "reward_title": "Free Coffee" }` → `201 Created` `{ "shop": {...} }`
- `GET /api/v1/platform/shops` → `{ "shops": [...] }`
- `GET /api/v1/platform/cards?status=UNASSIGNED` → `{ "cards": [...] }`

---

### 4.6 Dev-Only Endpoint (Mounted ONLY when `ENV=development`)

- `POST /api/v1/dev/mock-tap` — Request: `{ "uid_hex": "04DE5F1EACC040", "counter": 1, "telegram_id": 123456789 }` → `{ "start_param": "<32-hex>_<16-hex>", "tme_url": "https://t.me/...?startapp=...", "init_data": "<signed_init_data>" }`
