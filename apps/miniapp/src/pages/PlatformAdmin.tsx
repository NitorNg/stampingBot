import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  authWithTelegram,
  createPlatformShop,
  exchangeMagicLink,
  fetchPlatformCards,
  fetchPlatformShops,
  getStoredSessionToken,
} from "../lib/api";
import { getRawInitData, initTelegramWebApp } from "../lib/telegram";
import type { NfcCardRecord, ShopDetail } from "../lib/types";

interface PlatformAdminProps {
  onNavigate: (path: string) => void;
}

export function PlatformAdmin({ onNavigate }: PlatformAdminProps) {
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [shops, setShops] = useState<ShopDetail[]>([]);
  const [cards, setCards] = useState<NfcCardRecord[]>([]);
  const [cardFilter, setCardFilter] = useState<"ALL" | "UNASSIGNED" | "ACTIVE" | "REVOKED">("ALL");

  // Create shop form
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [ownerTelegramId, setOwnerTelegramId] = useState("");
  const [stampsRequired, setStampsRequired] = useState(10);
  const [rewardTitle, setRewardTitle] = useState("Free Coffee");
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(
    async (filter: "ALL" | "UNASSIGNED" | "ACTIVE" | "REVOKED") => {
      const [sRes, cRes] = await Promise.all([
        fetchPlatformShops(),
        fetchPlatformCards(filter === "ALL" ? undefined : filter),
      ]);
      setShops(sRes.shops);
      setCards(cRes.cards);
    },
    [],
  );

  useEffect(() => {
    let cancelled = false;
    async function init() {
      initTelegramWebApp();
      const params = new URLSearchParams(window.location.search);
      const magic = params.get("magic");
      try {
        if (magic) {
          await exchangeMagicLink(magic);
          if (cancelled) return;
          window.history.replaceState({}, "", "/platform");
        } else if (!getStoredSessionToken()) {
          const raw = getRawInitData();
          if (raw) {
            await authWithTelegram(raw);
          } else {
            setErrorMsg("Platform Admin requires a valid Telegram or /admin magic-link session.");
            setLoading(false);
            return;
          }
        }
        await loadData("ALL");
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(
            err instanceof ApiClientError ? err.message : "Failed to load Platform Admin.",
          );
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [loadData]);

  async function handleFilterChange(next: "ALL" | "UNASSIGNED" | "ACTIVE" | "REVOKED") {
    setCardFilter(next);
    const cRes = await fetchPlatformCards(next === "ALL" ? undefined : next);
    setCards(cRes.cards);
  }

  async function handleCreateShop(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await createPlatformShop({
        slug: slug.trim().toLowerCase(),
        name: name.trim(),
        owner_telegram_id: Number(ownerTelegramId),
        stamps_required: stampsRequired,
        reward_title: rewardTitle.trim(),
      });
      setNotice(`Created shop "${res.shop.name}" (${res.shop.slug}).`);
      setSlug("");
      setName("");
      setOwnerTelegramId("");
      await loadData(cardFilter);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Could not create shop.");
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] p-6">
        <div className="font-mono text-sm text-[#52525B]">Loading Platform Ops...</div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-[#FAFAFA] p-4 sm:p-6 text-[#111111]">
      <div className="mx-auto max-w-5xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E4E4E7] bg-white px-5 py-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#71717A]">
              Operator Console
            </div>
            <h1 className="text-lg font-bold">Platform Admin</h1>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => onNavigate("/")}
              className="rounded-lg border border-[#D4D4D8] px-3 py-1.5 text-xs font-semibold"
            >
              Wallet
            </button>
            <button
              type="button"
              onClick={() => onNavigate("/admin")}
              className="rounded-lg bg-[#111111] px-3 py-1.5 text-xs font-semibold text-white"
            >
              Merchant Admin
            </button>
          </div>
        </header>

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

        {/* Create New Café */}
        <form
          onSubmit={(e) => void handleCreateShop(e)}
          className="space-y-4 rounded-2xl border border-[#E4E4E7] bg-white p-5"
        >
          <h2 className="text-sm font-bold">Provision New Café</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs font-semibold">
              Shop Name
              <input
                required
                type="text"
                placeholder="Roast Lab"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
              />
            </label>
            <label className="text-xs font-semibold">
              Slug (lowercase)
              <input
                required
                type="text"
                placeholder="roast-lab"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 font-mono text-sm font-normal"
              />
            </label>
            <label className="text-xs font-semibold">
              Owner Telegram ID
              <input
                required
                type="number"
                placeholder="123456789"
                value={ownerTelegramId}
                onChange={(e) => setOwnerTelegramId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 font-mono text-sm font-normal"
              />
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs font-semibold">
              Stamps Target
              <input
                required
                type="number"
                min={1}
                max={50}
                value={stampsRequired}
                onChange={(e) => setStampsRequired(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 font-mono text-sm font-normal"
              />
            </label>
            <label className="text-xs font-semibold">
              Reward Title
              <input
                required
                type="text"
                value={rewardTitle}
                onChange={(e) => setRewardTitle(e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#D4D4D8] px-3 py-2 text-sm font-normal"
              />
            </label>
            <div className="flex items-end">
              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-lg bg-[#111111] px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50"
              >
                {submitting ? "Creating..." : "Create Shop"}
              </button>
            </div>
          </div>
        </form>

        {/* Shops List */}
        <section className="rounded-2xl border border-[#E4E4E7] bg-white p-5">
          <h2 className="text-sm font-bold">Cafés ({shops.length})</h2>
          <div className="mt-3 divide-y divide-[#F4F4F5]">
            {shops.map((s) => (
              <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                <div>
                  <div className="text-sm font-bold">{s.name}</div>
                  <div className="font-mono text-xs text-[#71717A]">
                    /{s.slug} · {s.stamps_required} stamps → {s.reward_title}
                  </div>
                </div>
                <span className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 font-mono text-[11px]">
                  {s.is_active ? "ACTIVE" : "INACTIVE"}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* Global NFC Card Inventory */}
        <section className="rounded-2xl border border-[#E4E4E7] bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold">NFC Card Inventory ({cards.length})</h2>
            <div className="flex gap-1.5">
              {(["ALL", "UNASSIGNED", "ACTIVE", "REVOKED"] as const).map((status) => (
                <button
                  key={status}
                  type="button"
                  onClick={() => void handleFilterChange(status)}
                  className="rounded-md border px-2.5 py-1 font-mono text-[11px] font-semibold"
                  style={{
                    backgroundColor: cardFilter === status ? "#111111" : "#FFFFFF",
                    borderColor: cardFilter === status ? "#111111" : "#D4D4D8",
                    color: cardFilter === status ? "#FFFFFF" : "#111111",
                  }}
                >
                  {status}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[#E4E4E7] text-[#71717A]">
                  <th className="py-2 pr-3">UID</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Counter</th>
                  <th className="py-2 pr-3">Batch</th>
                  <th className="py-2">Shop ID</th>
                </tr>
              </thead>
              <tbody>
                {cards.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-6 text-center text-[#71717A]">
                      No cards match filter {cardFilter}.
                    </td>
                  </tr>
                ) : (
                  cards.map((c) => (
                    <tr key={c.uid_hex} className="border-b border-[#F4F4F5] font-mono">
                      <td className="py-2 pr-3 font-bold">{c.uid_hex}</td>
                      <td className="py-2 pr-3">{c.status}</td>
                      <td className="py-2 pr-3">{c.last_counter}</td>
                      <td className="py-2 pr-3">{c.batch_label || "—"}</td>
                      <td className="py-2 text-[#71717A]">{c.shop_id || "—"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </main>
  );
}
