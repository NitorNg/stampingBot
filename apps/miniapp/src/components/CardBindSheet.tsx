import { useState } from "react";
import { ApiClientError, bindShopCard } from "../lib/api";
import { closeMiniApp, hapticSuccess, hapticWarning } from "../lib/telegram";
import type { BindContext } from "../lib/types";

interface CardBindSheetProps {
  bindContext: BindContext;
  onNavigateAdmin: () => void;
}

export function CardBindSheet({ bindContext, onNavigateAdmin }: CardBindSheetProps) {
  const [selectedShopId, setSelectedShopId] = useState<string>(
    bindContext.shops[0]?.id ?? "",
  );
  const [busy, setBusy] = useState(false);
  const [boundShopName, setBoundShopName] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!bindContext.can_bind || !bindContext.uid_hex) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] px-4 py-8">
        <div className="w-full max-w-sm rounded-2xl border border-[#E4E4E7] bg-white p-6">
          <span className="inline-block rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-[#52525B]">
            Unassigned Card
          </span>
          <h1 className="mt-3 text-lg font-bold text-[#111111]">Card Not Activated Yet</h1>
          <p className="mt-2 text-sm text-[#52525B]">
            This NFC card has not been linked to a café yet. Please ask the barista for assistance.
          </p>
        </div>
      </main>
    );
  }

  async function handleBind() {
    if (!selectedShopId || !bindContext.uid_hex) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await bindShopCard(selectedShopId, bindContext.uid_hex);
      hapticSuccess();
      const target = bindContext.shops.find((s) => s.id === selectedShopId);
      setBoundShopName(target?.name ?? "your café");
    } catch (err) {
      hapticWarning();
      setErrorMsg(err instanceof ApiClientError ? err.message : "Could not bind card.");
    } finally {
      setBusy(false);
    }
  }

  if (boundShopName) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] px-4 py-8">
        <div className="w-full max-w-sm rounded-2xl border border-[#16A34A] bg-white p-6">
          <span className="inline-block rounded-md border border-[#16A34A] bg-[#DCFCE7] px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-[#166534]">
            Active Card
          </span>
          <h1 className="mt-3 text-lg font-bold text-[#111111]">Bound to {boundShopName}</h1>
          <p className="mt-2 text-sm text-[#52525B]">
            Card <span className="font-mono font-semibold">{bindContext.uid_hex}</span> is now live
            and ready for customer taps.
          </p>
          <div className="mt-5 flex flex-col gap-2">
            <button
              type="button"
              onClick={onNavigateAdmin}
              className="w-full rounded-xl bg-[#111111] px-4 py-3 text-sm font-semibold text-white"
            >
              Open Merchant Admin
            </button>
            <button
              type="button"
              onClick={() => closeMiniApp()}
              className="w-full rounded-xl border border-[#D4D4D8] bg-white px-4 py-2.5 text-sm font-semibold text-[#111111]"
            >
              Done
            </button>
          </div>
        </div>
      </main>
    );
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] px-4 py-8">
      <div className="w-full max-w-sm rounded-2xl border border-[#E4E4E7] bg-white p-6">
        <span className="inline-block rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-[#52525B]">
          1-Tap Card Onboarding
        </span>
        <h1 className="mt-3 text-lg font-bold text-[#111111]">Bind NFC Card to Shop</h1>
        <p className="mt-1 text-xs text-[#52525B]">
          Verified NTAG 424 DNA UID:{" "}
          <span className="font-mono font-semibold text-[#111111]">{bindContext.uid_hex}</span>
        </p>

        <div className="mt-4 space-y-2">
          <label className="block text-xs font-semibold text-[#111111]" htmlFor="bind-shop-select">
            Select Café
          </label>
          <select
            id="bind-shop-select"
            value={selectedShopId}
            onChange={(e) => setSelectedShopId(e.target.value)}
            className="w-full rounded-xl border border-[#D4D4D8] bg-white px-3 py-2.5 text-sm text-[#111111]"
          >
            {bindContext.shops.map((shop) => (
              <option key={shop.id} value={shop.id}>
                {shop.name} ({shop.slug})
              </option>
            ))}
          </select>
        </div>

        {errorMsg && (
          <div className="mt-3 rounded-lg border border-[#FCA5A5] bg-[#FEF2F2] px-3 py-2 text-xs font-medium text-[#B91C1C]">
            {errorMsg}
          </div>
        )}

        <button
          type="button"
          disabled={busy || !selectedShopId}
          onClick={() => void handleBind()}
          className="mt-5 w-full rounded-xl bg-[#111111] px-4 py-3 text-sm font-semibold text-white disabled:opacity-50"
        >
          {busy ? "Binding..." : "Bind Card Now"}
        </button>
      </div>
    </main>
  );
}
