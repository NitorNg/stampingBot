import { useEffect, useState } from "react";
import type { ActiveRedemption } from "../lib/types";

interface RedemptionModalProps {
  mode: "confirm" | "countdown";
  shopName: string;
  rewardTitle: string;
  accentColor: string;
  accentTextColor?: string;
  activeRedemption: ActiveRedemption | null;
  submitting: boolean;
  errorMsg: string | null;
  onConfirm: () => void;
  onClose: () => void;
}

function formatClock(date: Date): string {
  return date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function RedemptionModal({
  mode,
  shopName,
  rewardTitle,
  accentColor,
  accentTextColor = "#FFFFFF",
  activeRedemption,
  submitting,
  errorMsg,
  onConfirm,
  onClose,
}: RedemptionModalProps) {
  const [liveTime, setLiveTime] = useState<string>(() => formatClock(new Date()));

  useEffect(() => {
    if (mode !== "countdown") return;
    setLiveTime(formatClock(new Date()));
    const timer = window.setInterval(() => {
      setLiveTime(formatClock(new Date()));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [mode]);

  if (mode === "confirm") {
    return (
      <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-4 sm:items-center">
        <div className="w-full max-w-sm rounded-2xl border border-[#E4E4E7] bg-white p-5">
          <p className="text-xs font-semibold uppercase tracking-wider text-[#71717A]">
            {shopName}
          </p>
          <h2 className="mt-1 text-lg font-bold text-[#111111]">Redeem {rewardTitle}?</h2>
          <p className="mt-2 text-sm text-[#52525B]">
            Tap <span className="font-semibold text-[#111111]">Redeem Now</span> in front of your
            barista. This will use 1 free reward from your card.
          </p>

          {errorMsg && (
            <div className="mt-3 rounded-lg border border-[#FCA5A5] bg-[#FEF2F2] px-3 py-2 text-xs font-medium text-[#B91C1C]">
              {errorMsg}
            </div>
          )}

          <div className="mt-5 flex gap-2.5">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="flex-1 rounded-xl border border-[#D4D4D8] bg-white px-4 py-3 text-sm font-semibold text-[#111111]"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={onConfirm}
              className="flex-1 rounded-xl px-4 py-3 text-sm font-semibold disabled:opacity-50"
              style={{ backgroundColor: accentColor, color: accentTextColor }}
            >
              {submitting ? "Redeeming..." : "Redeem Now"}
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!activeRedemption) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#16A34A] p-5 text-white">
      <div className="w-full max-w-sm rounded-2xl border-2 border-white/30 bg-[#15803D] p-7 text-center">
        <div className="animate-stamp-pop mx-auto flex h-16 w-16 items-center justify-center rounded-full bg-white text-[#15803D]">
          <svg
            viewBox="0 0 24 24"
            className="h-9 w-9"
            fill="none"
            stroke="currentColor"
            strokeWidth={3}
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M5 13l4 4L19 7" />
          </svg>
        </div>

        <div className="mt-4 text-xs font-bold uppercase tracking-widest text-white/80">
          Reward Redeemed
        </div>
        <h2 className="mt-1 text-2xl font-bold">{activeRedemption.reward_title}</h2>
        <p className="mt-1 text-sm text-white/85">{activeRedemption.shop_name}</p>

        <div className="mt-6 inline-flex items-center gap-2 rounded-full border border-white/30 bg-[#166534] px-4 py-1.5 font-mono text-sm font-semibold">
          <span className="animate-pulse-flat h-2 w-2 rounded-full bg-white" />
          <span>{liveTime}</span>
        </div>

        <p className="mt-3 text-xs text-white/75">Show this screen to your barista</p>

        <button
          type="button"
          onClick={onClose}
          className="mt-6 w-full rounded-xl bg-white px-4 py-3 text-sm font-bold text-[#15803D]"
        >
          Done
        </button>
      </div>
    </div>
  );
}
