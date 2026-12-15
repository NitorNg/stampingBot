import type { CardDesignId } from "./cardDesigns";

export interface ShopTheme {
  design_id?: CardDesignId;
  bg_color?: string;
  card_color?: string;
  accent_color?: string;
  text_color?: string;
  logo_url?: string | null;
  stamp_icon?: string;
}

export interface QuestConfig {
  id: string;
  type: string;
  title: string;
  description: string;
  url: string;
  reward_stamps: number;
  min_visits: number;
  delay_seconds: number;
  enabled: boolean;
}

export interface ShopSummary {
  id: string;
  slug: string;
  name: string;
  theme_json: ShopTheme;
  stamps_required: number;
  reward_title: string;
}

export interface ShopDetail extends ShopSummary {
  quests_json: QuestConfig[];
  burst_max_stamps: number;
  burst_window_seconds: number;
  cooldown_seconds: number;
  is_active: boolean;
  created_at: string;
}

export interface CardBalance {
  stamps: number;
  rewards_available: number;
  total_stamps_earned: number;
  verified_visits_count: number;
}

export interface ActiveRedemption {
  id: string;
  shop_name: string;
  reward_title: string;
  verification_code: string;
  created_at: string;
  expires_at: string;
}

export interface BindableShop {
  id: string;
  name: string;
  slug: string;
}

export interface BindContext {
  can_bind: boolean;
  uid_hex: string | null;
  shops: BindableShop[];
}

export type TapStatus =
  | "READY_TO_CLAIM"
  | "STAMPED"
  | "REWARD_EARNED"
  | "ALREADY_CLAIMED"
  | "EXPIRED_TAP"
  | "BURST_LIMIT_REACHED"
  | "COOLDOWN_ACTIVE"
  | "CARD_UNASSIGNED";

export interface TapResponse {
  status: TapStatus;
  session_token: string;
  retry_after_seconds: number | null;
  shop: ShopSummary | null;
  card: CardBalance | null;
  active_redemption: ActiveRedemption | null;
  bind_context: BindContext | null;
  bot_write_access?: boolean | null;
}

export interface UserProfile {
  telegram_id: number;
  username: string | null;
  first_name: string | null;
  bot_write_access: boolean;
  is_platform_admin: boolean;
  admin_shop_ids: string[];
}

export interface AuthResponse {
  session_token: string;
  expires_in: number;
  user: UserProfile;
}

export interface WalletCardItem {
  shop: ShopSummary;
  card: CardBalance;
  active_redemption: ActiveRedemption | null;
}

export interface WalletResponse {
  cards: WalletCardItem[];
}

export type QuestStatus = "LOCKED" | "AVAILABLE" | "STARTED" | "COMPLETED";

export interface QuestItem {
  id: string;
  type: string;
  title: string;
  description: string;
  url: string;
  reward_stamps: number;
  min_visits: number;
  delay_seconds: number;
  status: QuestStatus;
  started_at: string | null;
}

export interface ShopCardResponse {
  shop: ShopSummary;
  card: CardBalance;
  active_redemption: ActiveRedemption | null;
  quests: QuestItem[];
}

export interface QuestStartResponse {
  quest_id: string;
  started_at: string;
  delay_seconds: number;
}

export interface QuestClaimResponse {
  status: "STAMPED" | "REWARD_EARNED";
  card: CardBalance;
}

export interface RedeemResponse {
  redemption: ActiveRedemption;
  card: CardBalance;
}

// ---------------------------------------------------------------------------
// Barista Kiosk
// ---------------------------------------------------------------------------

export interface KioskQrStep {
  valid_from: string;
  valid_until: string;
  startapp_url: string;
}

export interface KioskRecentRedemption {
  id: string;
  verification_code: string;
  reward_title: string;
  created_at: string;
  expires_at: string;
}

export interface KioskStateResponse {
  shop: {
    id: string;
    slug: string;
    name: string;
    theme_json: ShopTheme;
  };
  server_time: string;
  qr_steps: KioskQrStep[];
  recent_redemptions: KioskRecentRedemption[];
}

// ---------------------------------------------------------------------------
// Merchant & Platform Admin
// ---------------------------------------------------------------------------

export interface ShopPatchPayload {
  name?: string;
  theme_json?: ShopTheme;
  quests_json?: QuestConfig[];
  stamps_required?: number;
  reward_title?: string;
  burst_max_stamps?: number;
  burst_window_seconds?: number;
  cooldown_seconds?: number;
}

export interface RecentStampEvent {
  id: string;
  telegram_id: number;
  source: string;
  outcome: string;
  stamps_delta: number;
  triggered_reward: boolean;
  created_at: string;
}

export interface AnalyticsResponse {
  taps_today: number;
  taps_7d: number;
  taps_30d: number;
  unique_customers: number;
  redemptions_30d: number;
  recent_events: RecentStampEvent[];
}

export interface NfcCardRecord {
  uid_hex: string;
  shop_id: string | null;
  status: "UNASSIGNED" | "ACTIVE" | "REVOKED";
  last_counter: number;
  last_claimed_at: string | null;
  batch_label: string | null;
  created_at: string;
}

export interface KioskTokenRecord {
  id: string;
  label: string;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface KioskTokenCreatedResponse {
  id: string;
  label: string;
  raw_token: string;
  kiosk_url: string;
}

export interface PlatformShopCreatePayload {
  slug: string;
  name: string;
  owner_telegram_id: number;
  stamps_required: number;
  reward_title: string;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
  };
}
