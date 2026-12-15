import type {
  AnalyticsResponse,
  ApiErrorBody,
  AuthResponse,
  KioskStateResponse,
  KioskTokenCreatedResponse,
  KioskTokenRecord,
  NfcCardRecord,
  PlatformShopCreatePayload,
  QuestClaimResponse,
  QuestStartResponse,
  RedeemResponse,
  ShopCardResponse,
  ShopDetail,
  ShopPatchPayload,
  TapResponse,
  WalletResponse,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "/api/v1";
const SESSION_TOKEN_KEY = "stampingbot_session_jwt";
const PROCESSED_TAPS_KEY = "stampingbot_processed_start_params";

const inFlightPreviews = new Map<string, Promise<TapResponse>>();
const inFlightTaps = new Map<string, Promise<TapResponse>>();

export class ApiClientError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getStoredSessionToken(): string | null {
  try {
    return sessionStorage.getItem(SESSION_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredSessionToken(token: string): void {
  try {
    sessionStorage.setItem(SESSION_TOKEN_KEY, token);
  } catch {
    // Ignore storage quota errors in restricted WebViews
  }
}

export function clearStoredSessionToken(): void {
  try {
    sessionStorage.removeItem(SESSION_TOKEN_KEY);
  } catch {
    // Ignore
  }
}

export function isStartParamProcessed(startParam: string): boolean {
  try {
    const raw = sessionStorage.getItem(PROCESSED_TAPS_KEY);
    if (!raw) return false;
    const list = JSON.parse(raw) as string[];
    return Array.isArray(list) && list.includes(startParam);
  } catch {
    return false;
  }
}

export function markStartParamProcessed(startParam: string): void {
  try {
    const raw = sessionStorage.getItem(PROCESSED_TAPS_KEY);
    const list: string[] = raw ? (JSON.parse(raw) as string[]) : [];
    if (!list.includes(startParam)) {
      list.push(startParam);
      sessionStorage.setItem(PROCESSED_TAPS_KEY, JSON.stringify(list.slice(-30)));
    }
  } catch {
    // Ignore
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  { auth = false }: { auth?: boolean } = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (auth) {
    const token = getStoredSessionToken();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!resp.ok) {
    let code = "HTTP_ERROR";
    let message = `Request failed (${resp.status})`;
    let details: Record<string, unknown> = {};
    try {
      const errBody = (await resp.json()) as Partial<ApiErrorBody>;
      if (errBody.error) {
        code = errBody.error.code || code;
        message = errBody.error.message || message;
        details = errBody.error.details || {};
      }
    } catch {
      // Non-JSON error body
    }
    throw new ApiClientError(resp.status, code, message, details);
  }

  return (await resp.json()) as T;
}

// ---------------------------------------------------------------------------
// Customer
// ---------------------------------------------------------------------------

export async function authWithTelegram(initData: string): Promise<AuthResponse> {
  const data = await requestJson<AuthResponse>("/auth/telegram", {
    method: "POST",
    body: JSON.stringify({ init_data: initData }),
  });
  setStoredSessionToken(data.session_token);
  return data;
}

export async function previewTap(initData: string, startParamKey: string): Promise<TapResponse> {
  const existing = inFlightPreviews.get(startParamKey);
  if (existing) return existing;

  const promise = requestJson<TapResponse>("/tap/preview", {
    method: "POST",
    body: JSON.stringify({ init_data: initData }),
  })
    .then((res) => {
      setStoredSessionToken(res.session_token);
      if (
        res.status === "ALREADY_CLAIMED" ||
        res.status === "EXPIRED_TAP" ||
        res.status === "BURST_LIMIT_REACHED" ||
        res.status === "COOLDOWN_ACTIVE"
      ) {
        markStartParamProcessed(startParamKey);
      }
      return res;
    })
    .finally(() => {
      inFlightPreviews.delete(startParamKey);
    });

  inFlightPreviews.set(startParamKey, promise);
  return promise;
}

export async function submitTap(initData: string, startParamKey: string): Promise<TapResponse> {
  const existing = inFlightTaps.get(startParamKey);
  if (existing) return existing;

  const promise = requestJson<TapResponse>("/tap", {
    method: "POST",
    body: JSON.stringify({ init_data: initData }),
  })
    .then((res) => {
      setStoredSessionToken(res.session_token);
      markStartParamProcessed(startParamKey);
      return res;
    })
    .finally(() => {
      inFlightTaps.delete(startParamKey);
    });

  inFlightTaps.set(startParamKey, promise);
  return promise;
}

export function fetchWallet(): Promise<WalletResponse> {
  return requestJson<WalletResponse>("/wallet", { method: "GET" }, { auth: true });
}

export function fetchShopCard(slug: string): Promise<ShopCardResponse> {
  return requestJson<ShopCardResponse>(
    `/shops/${encodeURIComponent(slug)}/card`,
    { method: "GET" },
    { auth: true },
  );
}

export function updateWriteAccess(granted: boolean): Promise<{ bot_write_access: boolean }> {
  return requestJson<{ bot_write_access: boolean }>(
    "/users/me/write-access",
    { method: "POST", body: JSON.stringify({ granted }) },
    { auth: true },
  );
}

export function startShopQuest(slug: string, questId: string): Promise<QuestStartResponse> {
  return requestJson<QuestStartResponse>(
    `/shops/${encodeURIComponent(slug)}/quests/${encodeURIComponent(questId)}/start`,
    { method: "POST" },
    { auth: true },
  );
}

export function claimShopQuest(slug: string, questId: string): Promise<QuestClaimResponse> {
  return requestJson<QuestClaimResponse>(
    `/shops/${encodeURIComponent(slug)}/quests/${encodeURIComponent(questId)}/claim`,
    { method: "POST" },
    { auth: true },
  );
}

export function redeemShopReward(slug: string): Promise<RedeemResponse> {
  return requestJson<RedeemResponse>(
    `/shops/${encodeURIComponent(slug)}/redeem`,
    { method: "POST" },
    { auth: true },
  );
}

// ---------------------------------------------------------------------------
// Barista Kiosk (X-Kiosk-Token)
// ---------------------------------------------------------------------------

export function fetchBaristaKioskState(kioskToken: string): Promise<KioskStateResponse> {
  return requestJson<KioskStateResponse>("/barista/kiosk-state", {
    method: "GET",
    headers: { "X-Kiosk-Token": kioskToken },
  });
}

// ---------------------------------------------------------------------------
// Merchant Admin
// ---------------------------------------------------------------------------

export async function exchangeMagicLink(token: string): Promise<AuthResponse> {
  const data = await requestJson<AuthResponse>("/auth/magic-link/exchange", {
    method: "POST",
    body: JSON.stringify({ token }),
  });
  setStoredSessionToken(data.session_token);
  return data;
}

export function fetchMerchantShops(): Promise<{ shops: ShopDetail[] }> {
  return requestJson<{ shops: ShopDetail[] }>("/merchant/shops", { method: "GET" }, { auth: true });
}

export function patchMerchantShop(
  shopId: string,
  payload: ShopPatchPayload,
): Promise<{ shop: ShopDetail }> {
  return requestJson<{ shop: ShopDetail }>(
    `/merchant/shops/${encodeURIComponent(shopId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
    { auth: true },
  );
}

export function fetchShopAnalytics(shopId: string): Promise<AnalyticsResponse> {
  return requestJson<AnalyticsResponse>(
    `/merchant/shops/${encodeURIComponent(shopId)}/analytics`,
    { method: "GET" },
    { auth: true },
  );
}

export function fetchShopCards(shopId: string): Promise<{ cards: NfcCardRecord[] }> {
  return requestJson<{ cards: NfcCardRecord[] }>(
    `/merchant/shops/${encodeURIComponent(shopId)}/cards`,
    { method: "GET" },
    { auth: true },
  );
}

export function bindShopCard(
  shopId: string,
  uidHex: string,
): Promise<{ card: NfcCardRecord }> {
  return requestJson<{ card: NfcCardRecord }>(
    `/merchant/shops/${encodeURIComponent(shopId)}/cards/bind`,
    { method: "POST", body: JSON.stringify({ uid_hex: uidHex }) },
    { auth: true },
  );
}

export function unassignShopCard(
  shopId: string,
  uidHex: string,
): Promise<{ card: NfcCardRecord }> {
  return requestJson<{ card: NfcCardRecord }>(
    `/merchant/shops/${encodeURIComponent(shopId)}/cards/${encodeURIComponent(uidHex)}/unassign`,
    { method: "POST" },
    { auth: true },
  );
}

export function revokeShopCard(
  shopId: string,
  uidHex: string,
): Promise<{ card: NfcCardRecord }> {
  return requestJson<{ card: NfcCardRecord }>(
    `/merchant/shops/${encodeURIComponent(shopId)}/cards/${encodeURIComponent(uidHex)}/revoke`,
    { method: "POST" },
    { auth: true },
  );
}

export function fetchKioskTokens(shopId: string): Promise<{ tokens: KioskTokenRecord[] }> {
  return requestJson<{ tokens: KioskTokenRecord[] }>(
    `/merchant/shops/${encodeURIComponent(shopId)}/kiosk-tokens`,
    { method: "GET" },
    { auth: true },
  );
}

export function createKioskToken(
  shopId: string,
  label: string,
): Promise<KioskTokenCreatedResponse> {
  return requestJson<KioskTokenCreatedResponse>(
    `/merchant/shops/${encodeURIComponent(shopId)}/kiosk-tokens`,
    { method: "POST", body: JSON.stringify({ label }) },
    { auth: true },
  );
}

export function revokeKioskToken(
  shopId: string,
  tokenId: string,
): Promise<{ revoked: boolean }> {
  return requestJson<{ revoked: boolean }>(
    `/merchant/shops/${encodeURIComponent(shopId)}/kiosk-tokens/${encodeURIComponent(tokenId)}`,
    { method: "DELETE" },
    { auth: true },
  );
}

// ---------------------------------------------------------------------------
// Platform Admin
// ---------------------------------------------------------------------------

export function createPlatformShop(
  payload: PlatformShopCreatePayload,
): Promise<{ shop: ShopDetail }> {
  return requestJson<{ shop: ShopDetail }>(
    "/platform/shops",
    { method: "POST", body: JSON.stringify(payload) },
    { auth: true },
  );
}

export function fetchPlatformShops(): Promise<{ shops: ShopDetail[] }> {
  return requestJson<{ shops: ShopDetail[] }>(
    "/platform/shops",
    { method: "GET" },
    { auth: true },
  );
}

export function fetchPlatformCards(
  status?: "UNASSIGNED" | "ACTIVE" | "REVOKED",
): Promise<{ cards: NfcCardRecord[] }> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return requestJson<{ cards: NfcCardRecord[] }>(
    `/platform/cards${query}`,
    { method: "GET" },
    { auth: true },
  );
}
