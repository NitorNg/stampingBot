import { useCallback, useEffect, useState } from "react";
import { StampCard } from "../components/StampCard";
import {
  ApiClientError,
  authWithTelegram,
  bindShopCard,
  createKioskToken,
  exchangeMagicLink,
  fetchKioskTokens,
  fetchMerchantShops,
  fetchShopAnalytics,
  fetchShopCards,
  getStoredSessionToken,
  patchMerchantShop,
  revokeKioskToken,
  revokeShopCard,
  unassignShopCard,
} from "../lib/api";
import { getRawInitData, initTelegramWebApp } from "../lib/telegram";
import type {
  AnalyticsResponse,
  KioskTokenCreatedResponse,
  KioskTokenRecord,
  NfcCardRecord,
  QuestConfig,
  ShopDetail,
  ShopTheme,
} from "../lib/types";

interface MerchantAdminProps {
  onNavigate: (path: string) => void;
}

type AdminTab = "analytics" | "theme" | "quests" | "cards" | "kiosk";

const DEFAULT_QUEST: QuestConfig = {
  id: "google_maps_review",
  type: "google_maps_review",
  title: "Leave a Google Maps Review",
  description: "Rate us on Google Maps for +1 free stamp.",
  url: "https://g.page/r/example/review",
  reward_stamps: 1,
  min_visits: 2,
  delay_seconds: 25,
  enabled: false,
};

export function MerchantAdmin({ onNavigate }: MerchantAdminProps) {
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [isPlatformAdmin, setIsPlatformAdmin] = useState(false);

  const [shops, setShops] = useState<ShopDetail[]>([]);
  const [selectedShopId, setSelectedShopId] = useState<string>("");
  const [tab, setTab] = useState<AdminTab>("analytics");

  const [analytics, setAnalytics] = useState<AnalyticsResponse | null>(null);
  const [cards, setCards] = useState<NfcCardRecord[]>([]);
  const [kioskTokens, setKioskTokens] = useState<KioskTokenRecord[]>([]);

  // Editor state
  const [editName, setEditName] = useState("");
  const [editRewardTitle, setEditRewardTitle] = useState("");
  const [editStampsRequired, setEditStampsRequired] = useState(10);
  const [editBurstMax, setEditBurstMax] = useState(4);
  const [editBurstWindow, setEditBurstWindow] = useState(60);
  const [editCooldown, setEditCooldown] = useState(7200);
  const [editTheme, setEditTheme] = useState<ShopTheme>({
    bg_color: "#FAFAFA",
    card_color: "#111111",
    accent_color: "#E05A2B",
    text_color: "#FFFFFF",
    logo_url: "",
    stamp_icon: "coffee",
  });
  const [editQuest, setEditQuest] = useState<QuestConfig>(DEFAULT_QUEST);

  // Action states
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [bindUidInput, setBindUidInput] = useState("");
  const [newKioskLabel, setNewKioskLabel] = useState("Counter iPad");
  const [createdKiosk, setCreatedKiosk] = useState<KioskTokenCreatedResponse | null>(null);

  const selectedShop = shops.find((s) => s.id === selectedShopId) ?? null;

  const hydrateEditors = useCallback((shop: ShopDetail) => {
    setEditName(shop.name);
    setEditRewardTitle(shop.reward_title);
    setEditStampsRequired(shop.stamps_required);
    setEditBurstMax(shop.burst_max_stamps);
    setEditBurstWindow(shop.burst_window_seconds);
    setEditCooldown(shop.cooldown_seconds);
    setEditTheme({
      bg_color: shop.theme_json.bg_color || "#FAFAFA",
      card_color: shop.theme_json.card_color || "#111111",
      accent_color: shop.theme_json.accent_color || "#E05A2B",
      text_color: shop.theme_json.text_color || "#FFFFFF",
      logo_url: shop.theme_json.logo_url || "",
      stamp_icon: shop.theme_json.stamp_icon || "coffee",
    });
    const existingQuest = shop.quests_json.find((q) => q.id === "google_maps_review");
    setEditQuest(existingQuest ? { ...existingQuest } : { ...DEFAULT_QUEST });
  }, []);

  const loadShopSubdata = useCallback(async (shopId: string) => {
    const [a, c, k] = await Promise.all([
      fetchShopAnalytics(shopId),
      fetchShopCards(shopId),
      fetchKioskTokens(shopId),
    ]);
    setAnalytics(a);
    setCards(c.cards);
    setKioskTokens(k.tokens);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function init() {
      initTelegramWebApp();
      try {
        const params = new URLSearchParams(window.location.search);
        const magic = params.get("magic");
        if (magic) {
          const authRes = await exchangeMagicLink(magic);
          if (cancelled) return;
          setIsPlatformAdmin(authRes.user.is_platform_admin);
          // Strip 1-time magic token from URL bar
          window.history.replaceState({}, "", "/admin");
        } else {
          const rawInitData = getRawInitData();
          if (rawInitData) {
            try {
              const authRes = await authWithTelegram(rawInitData);
              if (cancelled) return;
              setIsPlatformAdmin(authRes.user.is_platform_admin);
            } catch (err) {
              if (!getStoredSessionToken()) throw err;
            }
          } else if (!getStoredSessionToken()) {
            setAuthError(
              "Not authenticated. Send /admin to your Telegram bot for a 1-click desktop login link, or open Merchant Admin from inside Telegram.",
            );
            setLoading(false);
            return;
          }
        }

        const res = await fetchMerchantShops();
        if (cancelled) return;
        setShops(res.shops);
        if (res.shops.length > 0) {
          const first = res.shops[0];
          setSelectedShopId(first.id);
          hydrateEditors(first);
          await loadShopSubdata(first.id);
        }
      } catch (err) {
        if (cancelled) return;
        setAuthError(
          err instanceof ApiClientError
            ? err.message
            : "Unable to load Merchant Admin. Please re-authenticate.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void init();
    return () => {
      cancelled = true;
    };
  }, [hydrateEditors, loadShopSubdata]);

  async function handleSelectShop(shopId: string) {
    setSelectedShopId(shopId);
    setNotice(null);
    setErrorMsg(null);
    setCreatedKiosk(null);
    const shop = shops.find((s) => s.id === shopId);
    if (shop) {
      hydrateEditors(shop);
      await loadShopSubdata(shop.id);
    }
  }

  async function handleSaveThemeAndRules() {
    if (!selectedShop) return;
    setSaving(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await patchMerchantShop(selectedShop.id, {
        name: editName.trim(),
        reward_title: editRewardTitle.trim(),
        stamps_required: editStampsRequired,
        burst_max_stamps: editBurstMax,
        burst_window_seconds: editBurstWindow,
        cooldown_seconds: editCooldown,
        theme_json: {
          ...editTheme,
          logo_url: editTheme.logo_url?.trim() || null,
        },
      });
      setShops((prev) => prev.map((s) => (s.id === res.shop.id ? res.shop : s)));
      hydrateEditors(res.shop);
      setNotice("Saved branding & stamp rules.");
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveQuest() {
    if (!selectedShop) return;
    setSaving(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await patchMerchantShop(selectedShop.id, {
        quests_json: [editQuest],
      });
      setShops((prev) => prev.map((s) => (s.id === res.shop.id ? res.shop : s)));
      setNotice("Saved growth quest configuration.");
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Failed to save quest.");
    } finally {
      setSaving(false);
    }
  }

  async function handleBindManualCard() {
    if (!selectedShop || !bindUidInput.trim()) return;
    setSaving(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      await bindShopCard(selectedShop.id, bindUidInput.trim().toUpperCase());
      setBindUidInput("");
      await loadShopSubdata(selectedShop.id);
      setNotice("Card bound and activated.");
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Failed to bind card.");
    } finally {
      setSaving(false);
    }
  }

  async function handleUnassign(uidHex: string) {
    if (!selectedShop) return;
    setErrorMsg(null);
    try {
      await unassignShopCard(selectedShop.id, uidHex);
      await loadShopSubdata(selectedShop.id);
      setNotice(`Card ${uidHex} unassigned (counter preserved).`);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Failed to unassign card.");
    }
  }

  async function handleRevokeCard(uidHex: string) {
    if (!selectedShop) return;
    setErrorMsg(null);
    try {
      await revokeShopCard(selectedShop.id, uidHex);
      await loadShopSubdata(selectedShop.id);
      setNotice(`Card ${uidHex} permanently revoked.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Failed to revoke card.");
    }
  }

  async function handleCreateKiosk() {
    if (!selectedShop || !newKioskLabel.trim()) return;
    setSaving(true);
    setErrorMsg(null);
    try {
      const created = await createKioskToken(selectedShop.id, newKioskLabel.trim());
      setCreatedKiosk(created);
      await loadShopSubdata(selectedShop.id);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Failed to create kiosk link.");
    } finally {
      setSaving(false);
    }
  }

  async function handleRevokeKiosk(tokenId: string) {
    if (!selectedShop) return;
    await revokeKioskToken(selectedShop.id, tokenId);
    await loadShopSubdata(selectedShop.id);
    setNotice("Barista kiosk link revoked.");
  }

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] p-6">
        <div className="font-mono text-sm text-[#52525B]">Loading Merchant Admin...</div>
      </main>
    );
  }

  if (authError) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] p-6">
        <div className="w-full max-w-md rounded-2xl border border-[#E4E4E7] bg-white p-6">
          <h1 className="text-lg font-bold text-[#111111]">Merchant Admin Login Required</h1>
          <p className="mt-2 text-sm text-[#52525B]">{authError}</p>
          <button
            type="button"
            onClick={() => onNavigate("/")}
            className="mt-4 rounded-xl border border-[#111111] px-4 py-2 text-xs font-semibold text-[#111111]"
          >
            Back to Wallet
          </button>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-[#FAFAFA] p-4 sm:p-6 text-[#111111]">
      <div className="mx-auto max-w-5xl space-y-5">
        {/* Top Bar */}
        <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E4E4E7] bg-white px-5 py-4">
          <div className="flex items-center gap-3">
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#71717A]">
                Merchant Dashboard
              </div>
              <h1 className="text-lg font-bold">{selectedShop?.name || "No Shops Assigned"}</h1>
            </div>
            {shops.length > 1 && (
              <select
                value={selectedShopId}
                onChange={(e) => void handleSelectShop(e.target.value)}
                className="rounded-lg border border-[#D4D4D8] bg-white px-3 py-1.5 text-xs font-semibold"
              >
                {shops.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onNavigate("/")}
              className="rounded-lg border border-[#D4D4D8] bg-white px-3 py-1.5 text-xs font-semibold"
            >
              Wallet
            </button>
            {isPlatformAdmin && (
              <button
                type="button"
                onClick={() => onNavigate("/platform")}
                className="rounded-lg bg-[#111111] px-3 py-1.5 text-xs font-semibold text-white"
              >
                Platform Ops
              </button>
            )}
          </div>
        </header>

        {!selectedShop ? (
          <div className="rounded-2xl border border-[#E4E4E7] bg-white p-8 text-center text-sm text-[#52525B]">
            No cafés are assigned to your Telegram account yet.
          </div>
        ) : (
          <>
            {/* Tabs */}
            <nav className="flex flex-wrap gap-2">
              {(
                [
                  ["analytics", "Analytics"],
                  ["theme", "Theme & Rules"],
                  ["quests", "Growth Quests"],
                  ["cards", `NFC Cards (${cards.length})`],
                  ["kiosk", "Barista Kiosk"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => {
                    setTab(key);
                    setNotice(null);
                    setErrorMsg(null);
                  }}
                  className="rounded-lg border px-3.5 py-2 text-xs font-semibold"
                  style={{
                    backgroundColor: tab === key ? "#111111" : "#FFFFFF",
                    borderColor: tab === key ? "#111111" : "#D4D4D8",
                    color: tab === key ? "#FFFFFF" : "#111111",
                  }}
                >
                  {label}
                </button>
              ))}
            </nav>

            {notice && (
              <div className="rounded-xl border border-[#16A34A] bg-[#DCFCE7] px-4 py-2.5 text-xs font-semibold text-[#166534]">
                {notice}
              </div>
            )}
            {errorMsg && (
              <div className="rounded-xl border border-[#FCA5A5] bg-[#FEF2F2] px-4 py-2.5 text-xs font-semibold text-[#B91C1C]">
                {errorMsg}
              </div>
            )}

            {/* TAB 1: ANALYTICS */}
            {tab === "analytics" && analytics && (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                  {[
                    ["Stamps Today", analytics.taps_today],
                    ["Stamps (7d)", analytics.taps_7d],
                    ["Stamps (30d)", analytics.taps_30d],
                    ["Customers", analytics.unique_customers],
                    ["Redeemed (30d)", analytics.redemptions_30d],
                  ].map(([label, val]) => (
                    <div key={String(label)} className="rounded-xl border border-[#E4E4E7] bg-white p-4">
                      <div className="text-[11px] font-semibold uppercase tracking-wider text-[#71717A]">
                        {label}
                      </div>
                      <div className="mt-1 font-mono text-2xl font-bold">{val}</div>
                    </div>
                  ))}
                </div>

                <div className="rounded-2xl border border-[#E4E4E7] bg-white p-5">
                  <h2 className="text-sm font-bold">Recent Activity</h2>
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#E4E4E7] text-[#71717A]">
                          <th className="py-2 pr-3">Time</th>
                          <th className="py-2 pr-3">User ID</th>
                          <th className="py-2 pr-3">Source</th>
                          <th className="py-2 pr-3">Outcome</th>
                          <th className="py-2">Delta</th>
                        </tr>
                      </thead>
                      <tbody>
                        {analytics.recent_events.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="py-6 text-center text-[#71717A]">
                              No tap events recorded yet.
                            </td>
                          </tr>
                        ) : (
                          analytics.recent_events.map((ev) => (
                            <tr key={ev.id} className="border-b border-[#F4F4F5] font-mono">
                              <td className="py-2 pr-3">
                                {new Date(ev.created_at).toLocaleString()}
                              </td>
                              <td className="py-2 pr-3">{ev.telegram_id}</td>
                              <td className="py-2 pr-3 uppercase">{ev.source}</td>
                              <td className="py-2 pr-3">{ev.outcome}</td>
                              <td className="py-2">+{ev.stamps_delta}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            {/* TAB 2: THEME & RULES WITH LIVE PREVIEW */}
            {tab === "theme" && (
              <div className="grid gap-5 lg:grid-cols-2">
                <div className="space-y-4 rounded-2xl border border-[#E4E4E7] bg-white p-5">
                  <h2 className="text-sm font-bold">Branding &amp; Anti-Fraud Rules</h2>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="text-xs font-semibold">
                      Café Name
                      <input
                        type="text"
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                      />
                    </label>
                    <label className="text-xs font-semibold">
                      Reward Title
                      <input
                        type="text"
                        value={editRewardTitle}
                        onChange={(e) => setEditRewardTitle(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                      />
                    </label>
                    <label className="text-xs font-semibold">
                      Stamps Required
                      <input
                        type="number"
                        min={1}
                        max={50}
                        value={editStampsRequired}
                        onChange={(e) => setEditStampsRequired(Number(e.target.value))}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 font-mono text-sm font-normal"
                      />
                    </label>
                    <label className="text-xs font-semibold">
                      Stamp Icon
                      <select
                        value={editTheme.stamp_icon || "coffee"}
                        onChange={(e) => setEditTheme({ ...editTheme, stamp_icon: e.target.value })}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] bg-white px-3 py-2 text-sm font-normal"
                      >
                        <option value="coffee">Coffee Cup</option>
                        <option value="star">Star</option>
                        <option value="heart">Heart</option>
                        <option value="leaf">Tea Leaf</option>
                      </select>
                    </label>
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    {(
                      [
                        ["bg_color", "Page BG"],
                        ["card_color", "Card BG"],
                        ["accent_color", "Accent"],
                        ["text_color", "Card Text"],
                      ] as const
                    ).map(([field, label]) => (
                      <label key={field} className="text-xs font-semibold">
                        {label}
                        <div className="mt-1 flex items-center gap-1.5 rounded-lg border border-[#D4D4D8] p-1">
                          <input
                            type="color"
                            value={editTheme[field] || "#111111"}
                            onChange={(e) =>
                              setEditTheme({ ...editTheme, [field]: e.target.value.toUpperCase() })
                            }
                            className="h-7 w-7 cursor-pointer border-0 bg-transparent p-0"
                          />
                          <input
                            type="text"
                            value={editTheme[field] || ""}
                            onChange={(e) =>
                              setEditTheme({ ...editTheme, [field]: e.target.value })
                            }
                            className="w-full font-mono text-[11px] focus:outline-none"
                          />
                        </div>
                      </label>
                    ))}
                  </div>

                  <label className="block text-xs font-semibold">
                    Logo URL (optional)
                    <input
                      type="url"
                      placeholder="https://..."
                      value={editTheme.logo_url || ""}
                      onChange={(e) => setEditTheme({ ...editTheme, logo_url: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                    />
                  </label>

                  <div className="grid grid-cols-3 gap-3 border-t border-[#E4E4E7] pt-3">
                    <label className="text-xs font-semibold">
                      Burst Max
                      <input
                        type="number"
                        min={1}
                        max={20}
                        value={editBurstMax}
                        onChange={(e) => setEditBurstMax(Number(e.target.value))}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-2.5 py-2 font-mono text-sm font-normal"
                      />
                    </label>
                    <label className="text-xs font-semibold">
                      Burst Window (s)
                      <input
                        type="number"
                        min={10}
                        max={600}
                        value={editBurstWindow}
                        onChange={(e) => setEditBurstWindow(Number(e.target.value))}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-2.5 py-2 font-mono text-sm font-normal"
                      />
                    </label>
                    <label className="text-xs font-semibold">
                      Cooldown (s)
                      <input
                        type="number"
                        min={0}
                        max={86400}
                        value={editCooldown}
                        onChange={(e) => setEditCooldown(Number(e.target.value))}
                        className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-2.5 py-2 font-mono text-sm font-normal"
                      />
                    </label>
                  </div>

                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleSaveThemeAndRules()}
                    className="w-full rounded-xl bg-[#111111] px-4 py-3 text-sm font-semibold text-white disabled:opacity-50"
                  >
                    {saving ? "Saving..." : "Save Branding & Rules"}
                  </button>
                </div>

                {/* Live StampCard Preview */}
                <div
                  className="rounded-2xl border border-[#E4E4E7] p-5"
                  style={{ backgroundColor: editTheme.bg_color || "#FAFAFA" }}
                >
                  <div className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#71717A]">
                    Live Customer Mini App Preview
                  </div>
                  <StampCard
                    shop={{
                      id: selectedShop.id,
                      slug: selectedShop.slug,
                      name: editName || selectedShop.name,
                      reward_title: editRewardTitle || selectedShop.reward_title,
                      stamps_required: Math.max(1, editStampsRequired),
                      theme_json: editTheme,
                    }}
                    card={{
                      stamps: Math.min(3, Math.max(1, editStampsRequired)),
                      rewards_available: 1,
                      total_stamps_earned: 13,
                      verified_visits_count: 13,
                    }}
                    tapStatus="STAMPED"
                    retryAfterSeconds={null}
                    animateNewestStamp={false}
                    onRequestRedeem={() => undefined}
                  />
                </div>
              </div>
            )}

            {/* TAB 3: GROWTH QUESTS */}
            {tab === "quests" && (
              <div className="max-w-xl space-y-4 rounded-2xl border border-[#E4E4E7] bg-white p-5">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-bold">Google Maps Review Quest</h2>
                  <label className="flex items-center gap-2 text-xs font-semibold">
                    <input
                      type="checkbox"
                      checked={editQuest.enabled}
                      onChange={(e) => setEditQuest({ ...editQuest, enabled: e.target.checked })}
                    />
                    Enabled
                  </label>
                </div>

                <label className="block text-xs font-semibold">
                  Quest Title
                  <input
                    type="text"
                    value={editQuest.title}
                    onChange={(e) => setEditQuest({ ...editQuest, title: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                  />
                </label>

                <label className="block text-xs font-semibold">
                  Description
                  <input
                    type="text"
                    value={editQuest.description}
                    onChange={(e) => setEditQuest({ ...editQuest, description: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                  />
                </label>

                <label className="block text-xs font-semibold">
                  Google Maps Review URL
                  <input
                    type="url"
                    value={editQuest.url}
                    onChange={(e) => setEditQuest({ ...editQuest, url: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                  />
                </label>

                <div className="grid grid-cols-3 gap-3">
                  <label className="text-xs font-semibold">
                    Bonus Stamps
                    <input
                      type="number"
                      min={1}
                      max={5}
                      value={editQuest.reward_stamps}
                      onChange={(e) =>
                        setEditQuest({ ...editQuest, reward_stamps: Number(e.target.value) })
                      }
                      className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-2.5 py-2 font-mono text-sm font-normal"
                    />
                  </label>
                  <label className="text-xs font-semibold">
                    Min Visits Gate
                    <input
                      type="number"
                      min={0}
                      value={editQuest.min_visits}
                      onChange={(e) =>
                        setEditQuest({ ...editQuest, min_visits: Number(e.target.value) })
                      }
                      className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-2.5 py-2 font-mono text-sm font-normal"
                    />
                  </label>
                  <label className="text-xs font-semibold">
                    Trust Delay (s)
                    <input
                      type="number"
                      min={5}
                      max={300}
                      value={editQuest.delay_seconds}
                      onChange={(e) =>
                        setEditQuest({ ...editQuest, delay_seconds: Number(e.target.value) })
                      }
                      className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-2.5 py-2 font-mono text-sm font-normal"
                    />
                  </label>
                </div>

                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSaveQuest()}
                  className="w-full rounded-xl bg-[#111111] px-4 py-3 text-sm font-semibold text-white disabled:opacity-50"
                >
                  {saving ? "Saving..." : "Save Quest"}
                </button>
              </div>
            )}

            {/* TAB 4: NFC CARDS */}
            {tab === "cards" && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-end gap-2 rounded-2xl border border-[#E4E4E7] bg-white p-5">
                  <label className="flex-1 text-xs font-semibold">
                    Bind Unassigned Card by 14-Hex UID (or tap the physical card with your phone)
                    <input
                      type="text"
                      maxLength={14}
                      placeholder="04123456789ABC"
                      value={bindUidInput}
                      onChange={(e) => setBindUidInput(e.target.value.toUpperCase())}
                      className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 font-mono text-sm font-normal"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={saving || bindUidInput.trim().length !== 14}
                    onClick={() => void handleBindManualCard()}
                    className="rounded-lg bg-[#111111] px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50"
                  >
                    Bind Card
                  </button>
                </div>

                <div className="rounded-2xl border border-[#E4E4E7] bg-white p-5">
                  <h2 className="text-sm font-bold">Assigned NFC Cards</h2>
                  <div className="mt-3 space-y-2.5">
                    {cards.length === 0 ? (
                      <p className="text-xs text-[#71717A]">
                        No NFC cards bound yet. Tap an unassigned card on your phone to bind in 5 seconds.
                      </p>
                    ) : (
                      cards.map((card) => (
                        <div
                          key={card.uid_hex}
                          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#E4E4E7] px-4 py-3"
                        >
                          <div>
                            <div className="font-mono text-sm font-bold">{card.uid_hex}</div>
                            <div className="mt-0.5 font-mono text-xs text-[#71717A]">
                              Status: {card.status} · Counter: {card.last_counter}
                            </div>
                          </div>
                          {card.status === "ACTIVE" && (
                            <div className="flex gap-2">
                              <button
                                type="button"
                                onClick={() => void handleUnassign(card.uid_hex)}
                                className="rounded-lg border border-[#D4D4D8] px-3 py-1.5 text-xs font-semibold"
                              >
                                Unassign
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleRevokeCard(card.uid_hex)}
                                className="rounded-lg border border-[#FCA5A5] bg-[#FEF2F2] px-3 py-1.5 text-xs font-semibold text-[#B91C1C]"
                              >
                                Revoke
                              </button>
                            </div>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* TAB 5: BARISTA KIOSK LINKS */}
            {tab === "kiosk" && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-end gap-2 rounded-2xl border border-[#E4E4E7] bg-white p-5">
                  <label className="flex-1 text-xs font-semibold">
                    New Barista Counter Device Label
                    <input
                      type="text"
                      value={newKioskLabel}
                      onChange={(e) => setNewKioskLabel(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={saving || !newKioskLabel.trim()}
                    onClick={() => void handleCreateKiosk()}
                    className="rounded-lg bg-[#111111] px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50"
                  >
                    Generate Kiosk Link
                  </button>
                </div>

                {createdKiosk && (
                  <div className="rounded-2xl border-2 border-[#111111] bg-white p-5">
                    <div className="text-xs font-bold uppercase tracking-wider text-[#E05A2B]">
                      Copy Now — Shown Once
                    </div>
                    <p className="mt-1 text-xs text-[#52525B]">
                      Open this link on your shared counter iPad or tablet browser:
                    </p>
                    <div className="mt-2 break-all rounded-lg border border-[#D4D4D8] bg-[#FAFAFA] p-3 font-mono text-xs">
                      {createdKiosk.kiosk_url}
                    </div>
                    <div className="mt-3 flex gap-2">
                      <button
                        type="button"
                        onClick={() => void navigator.clipboard?.writeText(createdKiosk.kiosk_url)}
                        className="rounded-lg bg-[#111111] px-3.5 py-2 text-xs font-semibold text-white"
                      >
                        Copy Link
                      </button>
                      <a
                        href={`/barista?kiosk=${encodeURIComponent(createdKiosk.raw_token)}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg border border-[#111111] px-3.5 py-2 text-xs font-semibold text-[#111111]"
                      >
                        Open Kiosk View
                      </a>
                    </div>
                  </div>
                )}

                <div className="rounded-2xl border border-[#E4E4E7] bg-white p-5">
                  <h2 className="text-sm font-bold">Active &amp; Revoked Kiosk Devices</h2>
                  <div className="mt-3 space-y-2.5">
                    {kioskTokens.length === 0 ? (
                      <p className="text-xs text-[#71717A]">No Barista Kiosk tokens created yet.</p>
                    ) : (
                      kioskTokens.map((tok) => (
                        <div
                          key={tok.id}
                          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#E4E4E7] px-4 py-3"
                        >
                          <div>
                            <div className="text-sm font-bold">{tok.label}</div>
                            <div className="mt-0.5 font-mono text-xs text-[#71717A]">
                              {tok.revoked_at
                                ? `REVOKED · ${new Date(tok.revoked_at).toLocaleString()}`
                                : tok.last_used_at
                                  ? `ACTIVE · Last seen ${new Date(tok.last_used_at).toLocaleString()}`
                                  : "ACTIVE · Never used"}
                            </div>
                          </div>
                          {!tok.revoked_at && (
                            <button
                              type="button"
                              onClick={() => void handleRevokeKiosk(tok.id)}
                              className="rounded-lg border border-[#FCA5A5] bg-[#FEF2F2] px-3 py-1.5 text-xs font-semibold text-[#B91C1C]"
                            >
                              Revoke
                            </button>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </main>
  );
}
