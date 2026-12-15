import { resolveCardDesign } from "../lib/cardDesigns";
import type { CardBalance, ShopSummary, TapStatus } from "../lib/types";

interface StampCardProps {
  shop: ShopSummary;
  card: CardBalance;
  tapStatus: TapStatus | null;
  retryAfterSeconds: number | null;
  animateNewestStamp: boolean;
  onRequestRedeem: () => void;
  onClaimStamp?: () => void;
  claimingStamp?: boolean;
  claimError?: string | null;
}

function formatRetryTime(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const mins = Math.ceil(seconds / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem > 0 ? `${hrs}h ${rem}m` : `${hrs}h`;
}

function StampIcon({ icon, color }: { icon: string; color: string }) {
  switch (icon) {
    case "star":
      return (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill={color} aria-hidden="true">
          <path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.3l-5.9 3.2 1.2-6.5L2.5 9.4l6.6-.9L12 2.5z" />
        </svg>
      );
    case "heart":
      return (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill={color} aria-hidden="true">
          <path d="M12 21s-7.2-4.6-9.4-8.8C.9 8.9 2.7 5 6.4 5c2.2 0 3.7 1.2 4.6 2.5C11.9 6.2 13.4 5 15.6 5c3.7 0 5.5 3.9 3.8 7.2C19.2 16.4 12 21 12 21z" />
        </svg>
      );
    case "leaf":
      return (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill={color} aria-hidden="true">
          <path d="M19.5 4.5C12 4.5 6 8.8 6 16.2V20h2.2v-2.8c1.5.5 3.1.8 4.8.8 5.2 0 7.5-4.3 7.5-11.5v-2h-1z" />
        </svg>
      );
    default:
      // Default: flat minimalist coffee cup
      return (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill={color} aria-hidden="true">
          <path d="M4 6h12v7a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V6zm12 2h2a2.5 2.5 0 0 1 0 5h-2V8zm-12 12h14v2H4v-2z" />
        </svg>
      );
  }
}

function getStatusBanner(
  status: TapStatus | null,
  retryAfterSeconds: number | null,
  rewardTitle: string,
): { tone: "accent" | "neutral" | "warn"; text: string } | null {
  if (!status) return null;
  switch (status) {
    case "READY_TO_CLAIM":
      return { tone: "neutral", text: "Card verified. Tap Claim Stamp below to add your stamp." };
    case "STAMPED":
      return { tone: "accent", text: "+1 stamp added! Sent your stamped card to Telegram." };
    case "REWARD_EARNED":
      return { tone: "accent", text: `Card complete! You unlocked: ${rewardTitle}.` };
    case "ALREADY_CLAIMED":
      return { tone: "neutral", text: "You already claimed this tap. Your balance is up to date." };
    case "EXPIRED_TAP":
      return {
        tone: "neutral",
        text: "This tap link has already been used. Tap the counter card again to collect a stamp.",
      };
    case "BURST_LIMIT_REACHED":
      return {
        tone: "warn",
        text: `Group order limit reached. Next stamp available in ${formatRetryTime(retryAfterSeconds ?? 3600)}.`,
      };
    case "COOLDOWN_ACTIVE":
      return {
        tone: "warn",
        text: `Cooldown active. Next stamp available in ${formatRetryTime(retryAfterSeconds ?? 3600)}.`,
      };
    default:
      return null;
  }
}

export function StampCard({
  shop,
  card,
  tapStatus,
  retryAfterSeconds,
  animateNewestStamp,
  onRequestRedeem,
  onClaimStamp,
  claimingStamp = false,
  claimError = null,
}: StampCardProps) {
  const design = resolveCardDesign(shop.theme_json);
  const totalSlots = Math.max(1, shop.stamps_required);
  const showFullCompletedCard = tapStatus === "REWARD_EARNED" && card.stamps === 0;
  const filledCount = showFullCompletedCard ? totalSlots : Math.min(card.stamps, totalSlots);
  const remaining = Math.max(0, totalSlots - Math.min(card.stamps, totalSlots));
  const banner = getStatusBanner(tapStatus, retryAfterSeconds, shop.reward_title);
  const isReadyToClaim = tapStatus === "READY_TO_CLAIM" && Boolean(onClaimStamp);
  const willCompleteCard = isReadyToClaim && filledCount + 1 >= totalSlots;

  const gridColsClass =
    totalSlots <= 5
      ? "grid-cols-5"
      : totalSlots <= 8
        ? "grid-cols-4"
        : "grid-cols-5";

  return (
    <section className="space-y-3">
      {banner && (
        <div
          role="status"
          className="rounded-lg border px-3.5 py-2.5 text-sm font-medium"
          style={{
            backgroundColor:
              banner.tone === "accent"
                ? design.accentColor
                : banner.tone === "warn"
                  ? "#FEF3C7"
                  : "#FFFFFF",
            borderColor:
              banner.tone === "accent"
                ? design.accentColor
                : banner.tone === "warn"
                  ? "#F59E0B"
                  : "#D4D4D8",
            color:
              banner.tone === "accent"
                ? design.accentTextColor
                : banner.tone === "warn"
                  ? "#92400E"
                  : "#27272A",
          }}
        >
          {banner.text}
        </div>
      )}

      {/* Strictly flat ready-made loyalty card (zero gradients, zero heavy shadows) */}
      <div
        className="rounded-2xl border-2 p-5"
        style={{
          backgroundColor: design.cardColor,
          color: design.textColor,
          borderColor: design.cardBorderColor,
        }}
      >
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <div
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-sm font-bold uppercase"
              style={{
                backgroundColor: design.accentColor,
                color: design.accentTextColor,
              }}
            >
              {(shop.name.trim().slice(0, 2) || "CF").toUpperCase()}
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-lg font-semibold leading-tight">{shop.name}</h1>
              <p className="truncate text-xs" style={{ color: design.mutedTextColor }}>
                {shop.reward_title}
              </p>
            </div>
          </div>

          <div className="shrink-0 text-right">
            <div className="font-mono text-lg font-bold leading-none">
              {filledCount}/{totalSlots}
            </div>
            <div
              className="mt-1 text-[11px] uppercase tracking-wider"
              style={{ color: showFullCompletedCard ? design.accentColor : design.mutedTextColor }}
            >
              {showFullCompletedCard ? "complete" : "stamps"}
            </div>
          </div>
        </div>

        {/* Flat stamp slot grid */}
        <div className={`mt-5 grid ${gridColsClass} gap-2.5`}>
          {Array.from({ length: totalSlots }).map((_, idx) => {
            const isFilled = idx < filledCount;
            const isNewest = animateNewestStamp && idx === filledCount - 1;
            const isNextPending = isReadyToClaim && idx === filledCount;
            return (
              <div
                key={idx}
                className={`flex aspect-square items-center justify-center rounded-xl border-2 ${
                  isNewest ? "animate-stamp-pop" : ""
                } ${isNextPending ? "border-dashed" : ""}`}
                style={{
                  backgroundColor: isFilled ? design.accentColor : "transparent",
                  borderColor: isFilled
                    ? design.accentColor
                    : isNextPending
                      ? design.accentColor
                      : design.slotBorderColor,
                }}
              >
                {isFilled ? (
                  <StampIcon icon={design.stampIcon} color={design.accentTextColor} />
                ) : isNextPending ? (
                  <span
                    className="font-mono text-xs font-bold"
                    style={{ color: design.accentColor }}
                  >
                    +1
                  </span>
                ) : (
                  <span
                    className="font-mono text-xs"
                    style={{ color: design.mutedTextColor }}
                  >
                    {idx + 1}
                  </span>
                )}
              </div>
            );
          })}
        </div>

        <div
          className="mt-5 flex items-center justify-between border-t pt-3.5 text-xs"
          style={{ borderColor: design.dividerColor }}
        >
          <span style={{ color: card.rewards_available > 0 ? design.textColor : design.mutedTextColor }}>
            {card.rewards_available > 0
              ? `${card.rewards_available} free reward${card.rewards_available > 1 ? "s" : ""} ready`
              : `${remaining} more stamp${remaining === 1 ? "" : "s"} for ${shop.reward_title}`}
          </span>
          <span className="font-mono" style={{ color: design.mutedTextColor }}>
            Total: {card.total_stamps_earned}
          </span>
        </div>

        {isReadyToClaim && onClaimStamp && (
          <div className="mt-4 space-y-2">
            {claimError && (
              <div className="rounded-lg border border-[#EF4444] bg-[#FEF2F2] px-3 py-2 text-xs font-medium text-[#B91C1C]">
                {claimError}
              </div>
            )}
            <button
              type="button"
              disabled={claimingStamp}
              onClick={onClaimStamp}
              className="w-full rounded-xl px-4 py-3.5 text-sm font-bold transition-opacity active:opacity-80 disabled:opacity-60"
              style={{
                backgroundColor: design.accentColor,
                color: design.accentTextColor,
              }}
            >
              {claimingStamp
                ? "Claiming Stamp..."
                : willCompleteCard
                  ? `Claim Final Stamp & Unlock ${shop.reward_title}`
                  : "Claim Stamp (+1)"}
            </button>
            <p className="text-center text-[11px]" style={{ color: design.mutedTextColor }}>
              Your updated stamped card image will be sent directly to Telegram.
            </p>
          </div>
        )}

        {!isReadyToClaim && card.rewards_available > 0 && (
          <button
            type="button"
            onClick={onRequestRedeem}
            className="mt-4 w-full rounded-xl px-4 py-3 text-sm font-semibold transition-opacity active:opacity-80"
            style={{
              backgroundColor: design.accentColor,
              color: design.accentTextColor,
            }}
          >
            Claim {shop.reward_title} ({card.rewards_available})
          </button>
        )}
      </div>
    </section>
  );
}
