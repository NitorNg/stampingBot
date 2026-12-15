import { useCallback, useEffect, useRef, useState } from "react";
import { CardBindSheet } from "../components/CardBindSheet";
import { QuestCard } from "../components/QuestCard";
import { RedemptionModal } from "../components/RedemptionModal";
import { StampCard } from "../components/StampCard";
import {
  ApiClientError,
  authWithTelegram,
  fetchShopCard,
  fetchWallet,
  getStoredSessionToken,
  isStartParamProcessed,
  previewTap,
  redeemShopReward,
  submitTap,
  updateWriteAccess,
} from "../lib/api";
import { resolveCardDesign } from "../lib/cardDesigns";
import {
  closeMiniApp,
  getClientStartParam,
  getRawInitData,
  hapticLight,
  hapticSuccess,
  hapticWarning,
  initTelegramWebApp,
  requestBotWriteAccess,
} from "../lib/telegram";
import type {
  ActiveRedemption,
  BindContext,
  CardBalance,
  QuestItem,
  ShopSummary,
  TapStatus,
  UserProfile,
  WalletCardItem,
} from "../lib/types";

interface CustomerWalletProps {
  onNavigate: (path: string) => void;
}

function isUnexpired(redemption: ActiveRedemption | null): boolean {
  if (!redemption) return false;
  return new Date(redemption.expires_at).getTime() > Date.now();
}

export function CustomerWallet({ onNavigate }: CustomerWalletProps) {
  const [loading, setLoading] = useState(true);
  const [fatalError, setFatalError] = useState<{ code: string; message: string } | null>(null);

  const [userProfile, setUserProfile] = useState<UserProfile | null>(null);
  const [wallet, setWallet] = useState<WalletCardItem[]>([]);
  const [selectedShop, setSelectedShop] = useState<ShopSummary | null>(null);
  const [selectedCard, setSelectedCard] = useState<CardBalance | null>(null);
  const [quests, setQuests] = useState<QuestItem[]>([]);

  const [tapStatus, setTapStatus] = useState<TapStatus | null>(null);
  const [retryAfterSeconds, setRetryAfterSeconds] = useState<number | null>(null);
  const [animateNewestStamp, setAnimateNewestStamp] = useState(false);
  const [unassignedContext, setUnassignedContext] = useState<BindContext | null>(null);

  const [activeRedemption, setActiveRedemption] = useState<ActiveRedemption | null>(null);
  const [redemptionModalMode, setRedemptionModalMode] = useState<"confirm" | "countdown" | null>(
    null,
  );
  const [redeemBusy, setRedeemBusy] = useState(false);
  const [redeemError, setRedeemError] = useState<string | null>(null);

  const [botWriteAccess, setBotWriteAccess] = useState<boolean>(false);
  const [writeAccessBusy, setWriteAccessBusy] = useState<boolean>(false);
  const [pendingClaim, setPendingClaim] = useState<{
    initData: string;
    startParam: string;
  } | null>(null);
  const [claimingStamp, setClaimingStamp] = useState<boolean>(false);
  const [claimError, setClaimError] = useState<string | null>(null);
  const closeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, []);

  const loadShopDetails = useCallback(async (slug: string, openCountdownIfActive: boolean) => {
    try {
      const detail = await fetchShopCard(slug);
      setSelectedShop(detail.shop);
      setSelectedCard(detail.card);
      setQuests(detail.quests);
      if (isUnexpired(detail.active_redemption)) {
        setActiveRedemption(detail.active_redemption);
        if (openCountdownIfActive) {
          setRedemptionModalMode("countdown");
        }
      } else {
        setActiveRedemption(null);
      }
    } catch {
      // Keep already-rendered tap state if secondary detail fetch fails
    }
  }, []);

  const refreshWalletList = useCallback(async (): Promise<WalletCardItem[]> => {
    const res = await fetchWallet();
    setWallet(res.cards);
    return res.cards;
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function bootstrap() {
      initTelegramWebApp();
      const rawInitData = getRawInitData();
      const startParam = getClientStartParam();

      try {
        // Case 1: Fresh NFC or Barista QR tap launch -> preview before explicit Claim click
        if (
          rawInitData &&
          startParam &&
          startParam !== "wallet" &&
          !isStartParamProcessed(startParam)
        ) {
          try {
            const previewRes = await previewTap(rawInitData, startParam);
            if (cancelled) return;

            setTapStatus(previewRes.status);
            setRetryAfterSeconds(previewRes.retry_after_seconds);
            if (typeof previewRes.bot_write_access === "boolean") {
              setBotWriteAccess(previewRes.bot_write_access);
            }

            if (previewRes.status === "READY_TO_CLAIM") {
              setPendingClaim({ initData: rawInitData, startParam });
            } else if (
              previewRes.status === "BURST_LIMIT_REACHED" ||
              previewRes.status === "COOLDOWN_ACTIVE"
            ) {
              hapticWarning();
            }

            if (previewRes.status === "CARD_UNASSIGNED") {
              setUnassignedContext(
                previewRes.bind_context ?? { can_bind: false, uid_hex: null, shops: [] },
              );
              setLoading(false);
              return;
            }

            if (previewRes.shop && previewRes.card) {
              setSelectedShop(previewRes.shop);
              setSelectedCard(previewRes.card);
              if (isUnexpired(previewRes.active_redemption)) {
                setActiveRedemption(previewRes.active_redemption);
                if (previewRes.status !== "READY_TO_CLAIM") {
                  setRedemptionModalMode("countdown");
                }
              }
              setLoading(false);
              // Populate multi-shop wallet & quests in background
              await Promise.all([
                refreshWalletList().catch(() => []),
                loadShopDetails(previewRes.shop.slug, false),
                authWithTelegram(rawInitData)
                  .then((authRes) => {
                    if (!cancelled) {
                      setUserProfile(authRes.user);
                      setBotWriteAccess(authRes.user.bot_write_access);
                    }
                  })
                  .catch(() => undefined),
              ]);
              return;
            }
          } catch (err) {
            if (
              !(
                err instanceof ApiClientError &&
                err.code === "INIT_DATA_EXPIRED" &&
                getStoredSessionToken()
              )
            ) {
              throw err;
            }
          }
        }

        // Case 2: Wallet open / refresh / already-processed start_param
        if (rawInitData) {
          try {
            const authRes = await authWithTelegram(rawInitData);
            if (cancelled) return;
            setUserProfile(authRes.user);
            setBotWriteAccess(authRes.user.bot_write_access);
          } catch (err) {
            if (
              !(
                err instanceof ApiClientError &&
                err.code === "INIT_DATA_EXPIRED" &&
                getStoredSessionToken()
              )
            ) {
              throw err;
            }
          }
        } else if (!getStoredSessionToken()) {
          setFatalError({
            code: "OPEN_IN_TELEGRAM",
            message: "Open this loyalty pass inside Telegram by tapping a participating café card.",
          });
          setLoading(false);
          return;
        }

        const cards = await refreshWalletList();
        if (cancelled) return;
        if (cards.length > 0) {
          const first = cards[0];
          setSelectedShop(first.shop);
          setSelectedCard(first.card);
          if (isUnexpired(first.active_redemption)) {
            setActiveRedemption(first.active_redemption);
            setRedemptionModalMode("countdown");
          }
          await loadShopDetails(first.shop.slug, true);
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiClientError) {
          setFatalError({ code: err.code, message: err.message });
        } else {
          setFatalError({
            code: "NETWORK_ERROR",
            message: "Could not reach the loyalty server. Please try tapping again.",
          });
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [loadShopDetails, refreshWalletList]);

  async function handleSelectShop(item: WalletCardItem) {
    hapticLight();
    setPendingClaim(null);
    setClaimError(null);
    setTapStatus(null);
    setRetryAfterSeconds(null);
    setAnimateNewestStamp(false);
    setSelectedShop(item.shop);
    setSelectedCard(item.card);
    await loadShopDetails(item.shop.slug, true);
  }

  const ensureBotWriteAccess = useCallback(async () => {
    if (botWriteAccess) return;
    try {
      const granted = await requestBotWriteAccess();
      if (granted) {
        setBotWriteAccess(true);
        await updateWriteAccess(true).catch(() => undefined);
      }
    } catch {
      // Best-effort prompt; never block stamp claiming
    }
  }, [botWriteAccess]);

  async function handleClaimStamp() {
    if (!pendingClaim || claimingStamp) return;
    setClaimingStamp(true);
    setClaimError(null);
    hapticLight();

    try {
      await ensureBotWriteAccess();
      const tapRes = await submitTap(pendingClaim.initData, pendingClaim.startParam);

      setPendingClaim(null);
      setTapStatus(tapRes.status);
      setRetryAfterSeconds(tapRes.retry_after_seconds);
      if (tapRes.shop) setSelectedShop(tapRes.shop);
      if (tapRes.card) {
        setSelectedCard(tapRes.card);
        if (tapRes.shop) {
          const updatedShop = tapRes.shop;
          const updatedCard = tapRes.card;
          setWallet((prev) =>
            prev.map((w) => (w.shop.id === updatedShop.id ? { ...w, card: updatedCard } : w)),
          );
        }
      }

      if (tapRes.status === "STAMPED" || tapRes.status === "REWARD_EARNED") {
        hapticSuccess();
        setAnimateNewestStamp(true);
        closeTimerRef.current = window.setTimeout(() => {
          closeMiniApp();
        }, 700);
      } else if (
        tapRes.status === "BURST_LIMIT_REACHED" ||
        tapRes.status === "COOLDOWN_ACTIVE"
      ) {
        hapticWarning();
      }
    } catch (err) {
      hapticWarning();
      if (err instanceof ApiClientError) {
        if (err.code === "INIT_DATA_EXPIRED") {
          setPendingClaim(null);
          setFatalError({ code: err.code, message: err.message });
          return;
        }
        setClaimError(err.message);
      } else {
        setClaimError("Could not claim stamp right now. Please try again.");
      }
    } finally {
      setClaimingStamp(false);
    }
  }

  async function handleConfirmRedeem() {
    if (!selectedShop) return;
    setRedeemBusy(true);
    setRedeemError(null);
    try {
      const res = await redeemShopReward(selectedShop.slug);
      hapticSuccess();
      setSelectedCard(res.card);
      setActiveRedemption(res.redemption);
      setRedemptionModalMode("countdown");
      setWallet((prev) =>
        prev.map((w) =>
          w.shop.id === selectedShop.id
            ? { ...w, card: res.card, active_redemption: res.redemption }
            : w,
        ),
      );
    } catch (err) {
      hapticWarning();
      setRedeemError(err instanceof ApiClientError ? err.message : "Could not claim reward.");
    } finally {
      setRedeemBusy(false);
    }
  }

  async function handleEnableReceipts() {
    setWriteAccessBusy(true);
    try {
      const granted = await requestBotWriteAccess();
      if (granted) {
        const res = await updateWriteAccess(true);
        setBotWriteAccess(res.bot_write_access);
        hapticSuccess();
      }
    } finally {
      setWriteAccessBusy(false);
    }
  }

  function handleQuestUpdated(questId: string, patch: Partial<QuestItem>) {
    setQuests((prev) => prev.map((q) => (q.id === questId ? { ...q, ...patch } : q)));
  }

  function handleQuestClaimed(status: "STAMPED" | "REWARD_EARNED", card: CardBalance) {
    setSelectedCard(card);
    setTapStatus(status);
    setAnimateNewestStamp(true);
    if (selectedShop) {
      setWallet((prev) =>
        prev.map((w) => (w.shop.id === selectedShop.id ? { ...w, card } : w)),
      );
    }
  }

  const selectedDesign = resolveCardDesign(selectedShop?.theme_json);
  const pageBg = selectedDesign.bgColor;
  const accentColor = selectedDesign.accentColor;
  const accentTextColor = selectedDesign.accentTextColor;
  const canOpenMerchant =
    Boolean(userProfile?.is_platform_admin) || (userProfile?.admin_shop_ids.length ?? 0) > 0;
  const canOpenPlatform = Boolean(userProfile?.is_platform_admin);

  if (loading) {
    return (
      <main className="min-h-screen bg-[#FAFAFA] px-4 py-6">
        <div className="mx-auto max-w-md space-y-4">
          <div className="h-6 w-32 rounded-md bg-[#E4E4E7]" />
          <div className="h-64 w-full rounded-2xl border border-[#E4E4E7] bg-[#F4F4F5]" />
          <div className="h-24 w-full rounded-xl border border-[#E4E4E7] bg-[#F4F4F5]" />
        </div>
      </main>
    );
  }

  if (fatalError) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] px-4 py-8">
        <div className="w-full max-w-sm rounded-2xl border border-[#E4E4E7] bg-white p-6 text-center">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl border border-[#E4E4E7] bg-[#FAFAFA] font-mono text-sm font-bold text-[#111111]">
            !
          </div>
          <h1 className="mt-4 text-base font-bold text-[#111111]">
            {fatalError.code === "INIT_DATA_EXPIRED" ? "Session Expired" : "Unable to Open Card"}
          </h1>
          <p className="mt-2 text-sm text-[#52525B]">{fatalError.message}</p>
          <button
            type="button"
            onClick={() => closeMiniApp()}
            className="mt-5 w-full rounded-xl bg-[#111111] px-4 py-3 text-sm font-semibold text-white"
          >
            Close &amp; Tap Again
          </button>
        </div>
      </main>
    );
  }

  if (unassignedContext) {
    return (
      <CardBindSheet
        bindContext={unassignedContext}
        onNavigateAdmin={() => onNavigate("/admin")}
      />
    );
  }

  return (
    <main className="min-h-screen px-4 py-5" style={{ backgroundColor: pageBg }}>
      <div className="mx-auto max-w-md space-y-5">
        {/* Role switcher bar for Merchant / Platform Admins inside Mini App */}
        {(canOpenMerchant || canOpenPlatform) && (
          <div className="flex items-center justify-end gap-2">
            {canOpenMerchant && (
              <button
                type="button"
                onClick={() => onNavigate("/admin")}
                className="rounded-lg border border-[#D4D4D8] bg-white px-3 py-1.5 text-xs font-semibold text-[#111111]"
              >
                Merchant Admin
              </button>
            )}
            {canOpenPlatform && (
              <button
                type="button"
                onClick={() => onNavigate("/platform")}
                className="rounded-lg border border-[#111111] bg-[#111111] px-3 py-1.5 text-xs font-semibold text-white"
              >
                Platform Ops
              </button>
            )}
          </div>
        )}

        {/* Multi-shop wallet switcher */}
        {wallet.length > 1 && (
          <nav aria-label="Your cafés" className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
            {wallet.map((item) => {
              const isSelected = selectedShop?.id === item.shop.id;
              return (
                <button
                  key={item.shop.id}
                  type="button"
                  onClick={() => void handleSelectShop(item)}
                  className="flex shrink-0 items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-colors"
                  style={{
                    backgroundColor: isSelected ? "#111111" : "#FFFFFF",
                    borderColor: isSelected ? "#111111" : "#D4D4D8",
                    color: isSelected ? "#FFFFFF" : "#111111",
                  }}
                >
                  <span>{item.shop.name}</span>
                  {item.card.rewards_available > 0 && (
                    <span
                      className="rounded-full px-1.5 py-0.5 font-mono text-[10px]"
                      style={{
                        backgroundColor: resolveCardDesign(item.shop.theme_json).accentColor,
                        color: resolveCardDesign(item.shop.theme_json).accentTextColor,
                      }}
                    >
                      {item.card.rewards_available}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        )}

        {/* Active redeemed reward bar when minimized */}
        {activeRedemption && isUnexpired(activeRedemption) && redemptionModalMode !== "countdown" && (
          <button
            type="button"
            onClick={() => setRedemptionModalMode("countdown")}
            className="flex w-full items-center justify-between rounded-xl border border-[#16A34A] bg-[#16A34A] px-4 py-3 text-left text-white"
          >
            <div>
              <div className="text-[11px] uppercase tracking-wider text-white/80">
                Redeemed · Show Barista
              </div>
              <div className="text-sm font-semibold">{activeRedemption.reward_title}</div>
            </div>
            <span className="rounded-lg bg-white px-2.5 py-1 text-xs font-bold text-[#15803D]">
              View ✓
            </span>
          </button>
        )}

        {selectedShop && selectedCard ? (
          <>
            <StampCard
              shop={selectedShop}
              card={selectedCard}
              tapStatus={tapStatus}
              retryAfterSeconds={retryAfterSeconds}
              animateNewestStamp={animateNewestStamp}
              onRequestRedeem={() => {
                setRedeemError(null);
                setRedemptionModalMode("confirm");
              }}
              onClaimStamp={pendingClaim ? () => void handleClaimStamp() : undefined}
              claimingStamp={claimingStamp}
              claimError={claimError}
            />

            {/* Bonus Quests */}
            {quests.length > 0 && (
              <section className="space-y-2.5">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#71717A]">
                  Bonus Stamps
                </h2>
                {quests.map((quest) => (
                  <QuestCard
                    key={quest.id}
                    shopSlug={selectedShop.slug}
                    quest={quest}
                    accentColor={accentColor}
                    accentTextColor={accentTextColor}
                    currentVisits={selectedCard.verified_visits_count}
                    onBeforeClaim={ensureBotWriteAccess}
                    onQuestUpdated={handleQuestUpdated}
                    onQuestClaimed={handleQuestClaimed}
                  />
                ))}
              </section>
            )}

            {/* Opt-in Telegram Bot receipts */}
            {!botWriteAccess && (
              <section className="flex items-center justify-between gap-3 rounded-xl border border-[#E4E4E7] bg-white px-4 py-3">
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-[#111111]">Telegram Stamp Receipts</div>
                  <div className="text-[11px] text-[#71717A]">
                    Receive a quick bot confirmation after each tap.
                  </div>
                </div>
                <button
                  type="button"
                  disabled={writeAccessBusy}
                  onClick={() => void handleEnableReceipts()}
                  className="shrink-0 rounded-lg border border-[#111111] bg-white px-3 py-1.5 text-xs font-semibold text-[#111111] disabled:opacity-50"
                >
                  {writeAccessBusy ? "..." : "Enable"}
                </button>
              </section>
            )}
          </>
        ) : (
          <div className="rounded-2xl border border-[#E4E4E7] bg-white p-8 text-center">
            <h1 className="text-base font-bold text-[#111111]">Your Café Wallet is Empty</h1>
            <p className="mt-2 text-sm text-[#52525B]">
              Tap the NFC card at any participating café counter to collect your first stamp.
            </p>
          </div>
        )}
      </div>

      {redemptionModalMode && selectedShop && (
        <RedemptionModal
          mode={redemptionModalMode}
          shopName={selectedShop.name}
          rewardTitle={selectedShop.reward_title}
          accentColor={accentColor}
          accentTextColor={accentTextColor}
          activeRedemption={activeRedemption}
          submitting={redeemBusy}
          errorMsg={redeemError}
          onConfirm={() => void handleConfirmRedeem()}
          onClose={() => setRedemptionModalMode(null)}
        />
      )}
    </main>
  );
}
