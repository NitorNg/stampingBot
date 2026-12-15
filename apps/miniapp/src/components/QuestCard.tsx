import { useEffect, useState } from "react";
import { ApiClientError, claimShopQuest, startShopQuest } from "../lib/api";
import { hapticLight, hapticSuccess, hapticWarning, openExternalLink } from "../lib/telegram";
import type { CardBalance, QuestItem } from "../lib/types";

interface QuestCardProps {
  shopSlug: string;
  quest: QuestItem;
  accentColor: string;
  accentTextColor?: string;
  currentVisits: number;
  onBeforeClaim?: () => Promise<void>;
  onQuestUpdated: (questId: string, patch: Partial<QuestItem>) => void;
  onQuestClaimed: (status: "STAMPED" | "REWARD_EARNED", card: CardBalance) => void;
}

function calcRemainingSeconds(startedAt: string | null, delaySeconds: number): number {
  if (!startedAt) return delaySeconds;
  const elapsedMs = Date.now() - new Date(startedAt).getTime();
  return Math.max(0, Math.ceil(delaySeconds - elapsedMs / 1000));
}

export function QuestCard({
  shopSlug,
  quest,
  accentColor,
  accentTextColor = "#FFFFFF",
  currentVisits,
  onBeforeClaim,
  onQuestUpdated,
  onQuestClaimed,
}: QuestCardProps) {
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [remaining, setRemaining] = useState<number>(() =>
    quest.status === "STARTED"
      ? calcRemainingSeconds(quest.started_at, quest.delay_seconds)
      : 0,
  );

  useEffect(() => {
    if (quest.status !== "STARTED") {
      setRemaining(0);
      return;
    }
    setRemaining(calcRemainingSeconds(quest.started_at, quest.delay_seconds));
    const timer = window.setInterval(() => {
      setRemaining(calcRemainingSeconds(quest.started_at, quest.delay_seconds));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [quest.status, quest.started_at, quest.delay_seconds]);

  async function handleStart() {
    setBusy(true);
    setErrorMsg(null);
    hapticLight();
    try {
      const res = await startShopQuest(shopSlug, quest.id);
      onQuestUpdated(quest.id, {
        status: "STARTED",
        started_at: res.started_at,
        delay_seconds: res.delay_seconds,
      });
      setRemaining(res.delay_seconds);
      openExternalLink(quest.url);
    } catch (err) {
      hapticWarning();
      setErrorMsg(err instanceof ApiClientError ? err.message : "Could not start quest.");
    } finally {
      setBusy(false);
    }
  }

  async function handleClaim() {
    setBusy(true);
    setErrorMsg(null);
    try {
      if (onBeforeClaim) {
        await onBeforeClaim();
      }
      const res = await claimShopQuest(shopSlug, quest.id);
      hapticSuccess();
      onQuestUpdated(quest.id, { status: "COMPLETED" });
      onQuestClaimed(res.status, res.card);
    } catch (err) {
      hapticWarning();
      if (err instanceof ApiClientError) {
        if (err.code === "QUEST_TOO_EARLY" && typeof err.details.wait_seconds === "number") {
          setRemaining(err.details.wait_seconds);
        }
        setErrorMsg(err.message);
      } else {
        setErrorMsg("Could not claim quest right now.");
      }
    } finally {
      setBusy(false);
    }
  }

  const visitsNeeded = Math.max(0, quest.min_visits - currentVisits);

  return (
    <div className="rounded-xl border border-[#E4E4E7] bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-[#111111]">{quest.title}</h3>
            <span
              className="rounded-md px-1.5 py-0.5 font-mono text-[11px] font-semibold"
              style={{ backgroundColor: accentColor, color: accentTextColor }}
            >
              +{quest.reward_stamps}
            </span>
          </div>
          {quest.description && (
            <p className="mt-1 text-xs text-[#52525B]">{quest.description}</p>
          )}
        </div>

        {quest.status === "COMPLETED" && (
          <span className="shrink-0 rounded-md border border-[#16A34A] bg-[#DCFCE7] px-2 py-0.5 text-[11px] font-semibold text-[#166534]">
            Done
          </span>
        )}
      </div>

      {errorMsg && <p className="mt-2 text-xs font-medium text-[#B91C1C]">{errorMsg}</p>}

      {quest.status === "LOCKED" && (
        <div className="mt-3 rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] px-3 py-2 text-xs text-[#52525B]">
          Complete {visitsNeeded} more visit{visitsNeeded === 1 ? "" : "s"} to unlock this bonus.
        </div>
      )}

      {quest.status === "AVAILABLE" && (
        <button
          type="button"
          disabled={busy}
          onClick={handleStart}
          className="mt-3 w-full rounded-lg border border-[#111111] bg-[#111111] px-3 py-2.5 text-xs font-semibold text-white disabled:opacity-50"
        >
          {busy ? "Opening..." : `Open Review Link (+${quest.reward_stamps} Stamp)`}
        </button>
      )}

      {quest.status === "STARTED" && (
        <div className="mt-3 flex gap-2">
          <button
            type="button"
            onClick={() => openExternalLink(quest.url)}
            className="rounded-lg border border-[#D4D4D8] bg-white px-3 py-2.5 text-xs font-medium text-[#111111]"
          >
            Reopen Link
          </button>
          <button
            type="button"
            disabled={busy || remaining > 0}
            onClick={handleClaim}
            className="flex-1 rounded-lg px-3 py-2.5 text-xs font-semibold disabled:opacity-50"
            style={{ backgroundColor: accentColor, color: accentTextColor }}
          >
            {busy
              ? "Claiming..."
              : remaining > 0
                ? `Claim in ${remaining}s`
                : `Claim +${quest.reward_stamps} Stamp`}
          </button>
        </div>
      )}
    </div>
  );
}
