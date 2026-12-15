import type { CardBalance, ShopSummary, TapStatus } from "../lib/types";

interface StampCardProps {
  shop: ShopSummary;
  card: CardBalance;
  tapStatus: TapStatus | null;
  retryAfterSeconds: number | null;
  animateNewestStamp: boolean;
  onRequestRedeem: () => void;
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
    case "STAMPED":
      return { tone: "accent", text: "+1 stamp added to your card." };
    case "REWARD_EARNED":
      return { tone: "accent", text: `Card complete! You unlocked: ${rewardTitle}.` };
    case "ALREADY_CLAIMED":
      return { tone: "neutral", text: "You already claimed this tap. Your balance is up to date." };
    case "EXPIRED_TAP":
      return { tone: "neutral", text: "This tap link has already been used. Tap the counter card again to collect a stamp." };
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
}: StampCardProps) {
  const cardColor = shop.theme_json.card_color || "#111111";
  const accentColor = shop.theme_json.accent_color || "#E05A2B";
  const textColor = shop.theme_json.text_color || "#FFFFFF";
  const stampIcon = shop.theme_json.stamp_icon || "coffee";
  const totalSlots = Math.max(1, shop.stamps_required);
  const filledCount = Math.min(card.stamps, totalSlots);
  const remaining = Math.max(0, totalSlots - filledCount);
  const banner = getStatusBanner(tapStatus, retryAfterSeconds, shop.reward_title);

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
                ? accentColor
                : banner.tone === "warn"
                  ? "#FEF3C7"
                  : "#F4F4F5",
            borderColor:
              banner.tone === "accent"
                ? accentColor
                : banner.tone === "warn"
                  ? "#F59E0B"
                  : "#D4D4D8",
            color:
              banner.tone === "accent"
                ? "#FFFFFF"
                : banner.tone === "warn"
                  ? "#92400E"
                  : "#27272A",
          }}
        >
          {banner.text}
        </div>
      )}

      {/* Strictly flat loyalty card (zero gradients, zero heavy shadows) */}
      <div
        className="rounded-2xl border p-5"
        style={{
          backgroundColor: cardColor,
          color: textColor,
          borderColor: cardColor,
        }}
      >
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            {shop.theme_json.logo_url ? (
              <img
                src={shop.theme_json.logo_url}
                alt={shop.name}
                className="h-10 w-10 rounded-lg border border-white/20 object-cover bg-white"
              />
            ) : (
              <div
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-sm font-bold uppercase"
                style={{ backgroundColor: accentColor, color: "#FFFFFF" }}
              >
                {shop.name.slice(0, 2)}
              </div>
            )}
            <div className="min-w-0">
              <h1 className="truncate text-lg font-semibold leading-tight">{shop.name}</h1>
              <p className="truncate text-xs opacity-75">{shop.reward_title}</p>
            </div>
          </div>

          <div className="shrink-0 text-right">
            <div className="font-mono text-lg font-bold leading-none">
              {filledCount}/{totalSlots}
            </div>
            <div className="mt-1 text-[11px] uppercase tracking-wider opacity-70">stamps</div>
          </div>
        </div>

        {/* Flat stamp slot grid */}
        <div className={`mt-5 grid ${gridColsClass} gap-2.5`}>
          {Array.from({ length: totalSlots }).map((_, idx) => {
            const isFilled = idx < filledCount;
            const isNewest = animateNewestStamp && idx === filledCount - 1;
            return (
              <div
                key={idx}
                className={`flex aspect-square items-center justify-center rounded-xl border ${
                  isNewest ? "animate-stamp-pop" : ""
                }`}
                style={{
                  backgroundColor: isFilled ? accentColor : "transparent",
                  borderColor: isFilled ? accentColor : `${textColor}33`,
                }}
              >
                {isFilled ? (
                  <StampIcon icon={stampIcon} color="#FFFFFF" />
                ) : (
                  <span className="font-mono text-xs opacity-45">{idx + 1}</span>
                )}
              </div>
            );
          })}
        </div>

        <div className="mt-5 flex items-center justify-between border-t border-white/15 pt-3.5 text-xs">
          <span className="opacity-80">
            {card.rewards_available > 0
              ? `${card.rewards_available} free reward${card.rewards_available > 1 ? "s" : ""} ready`
              : `${remaining} more stamp${remaining === 1 ? "" : "s"} for ${shop.reward_title}`}
          </span>
          <span className="font-mono opacity-65">Total: {card.total_stamps_earned}</span>
        </div>

        {card.rewards_available > 0 && (
          <button
            type="button"
            onClick={onRequestRedeem}
            className="mt-4 w-full rounded-xl px-4 py-3 text-sm font-semibold transition-opacity active:opacity-80"
            style={{ backgroundColor: accentColor, color: "#FFFFFF" }}
          >
            Claim {shop.reward_title} ({card.rewards_available})
          </button>
        )}
      </div>
    </section>
  );
}
