import QRCode from "qrcode";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, fetchBaristaKioskState } from "../lib/api";
import { resolveCardDesign } from "../lib/cardDesigns";
import type { KioskQrStep, KioskStateResponse } from "../lib/types";

const POLL_INTERVAL_MS = 15_000;

function pickActiveStep(steps: KioskQrStep[], nowMs: number): KioskQrStep | null {
  for (const step of steps) {
    const start = new Date(step.valid_from).getTime();
    const end = new Date(step.valid_until).getTime();
    if (nowMs >= start && nowMs < end) {
      return step;
    }
  }
  return steps[steps.length - 1] ?? null;
}

export function BaristaKiosk() {
  const kioskToken = new URLSearchParams(window.location.search).get("kiosk") || "";
  const [state, setState] = useState<KioskStateResponse | null>(null);
  const [clockOffsetMs, setClockOffsetMs] = useState(0);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [offlineBuffered, setOfflineBuffered] = useState(false);
  const [fatalError, setFatalError] = useState<string | null>(null);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const pollKiosk = useCallback(async () => {
    if (!kioskToken) {
      setFatalError("Missing ?kiosk=<token> parameter. Generate a Kiosk link in Merchant Admin.");
      return;
    }
    try {
      const data = await fetchBaristaKioskState(kioskToken);
      const serverMs = new Date(data.server_time).getTime();
      setClockOffsetMs(serverMs - Date.now());
      setState(data);
      setOfflineBuffered(false);
      setFatalError(null);
    } catch (err) {
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 400)) {
        setFatalError(err.message);
        setState(null);
      } else {
        // Keep serving the 3-step buffered QR codes during brief Wi-Fi drops (~60s resilience)
        setOfflineBuffered(true);
      }
    }
  }, [kioskToken]);

  useEffect(() => {
    void pollKiosk();
    const pollTimer = window.setInterval(() => void pollKiosk(), POLL_INTERVAL_MS);
    const tickTimer = window.setInterval(() => setNowMs(Date.now()), 250);
    return () => {
      window.clearInterval(pollTimer);
      window.clearInterval(tickTimer);
    };
  }, [pollKiosk]);

  const syncedNowMs = nowMs + clockOffsetMs;
  const activeStep = state ? pickActiveStep(state.qr_steps, syncedNowMs) : null;
  const secondsLeft = activeStep
    ? Math.max(0, Math.ceil((new Date(activeStep.valid_until).getTime() - syncedNowMs) / 1000))
    : 0;
  const stepPct = Math.min(100, Math.max(0, (secondsLeft / 30) * 100));

  useEffect(() => {
    if (!activeStep || !canvasRef.current) return;
    void QRCode.toCanvas(canvasRef.current, activeStep.startapp_url, {
      width: 280,
      margin: 1,
      errorCorrectionLevel: "M",
      color: {
        dark: "#111111",
        light: "#FFFFFF",
      },
    });
  }, [activeStep]);

  if (fatalError) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] p-6">
        <div className="w-full max-w-md rounded-2xl border border-[#E4E4E7] bg-white p-6 text-center">
          <div className="font-mono text-xs font-semibold uppercase tracking-wider text-[#B91C1C]">
            Barista Kiosk Disconnected
          </div>
          <h1 className="mt-2 text-lg font-bold text-[#111111]">Invalid or Revoked Kiosk Link</h1>
          <p className="mt-2 text-sm text-[#52525B]">{fatalError}</p>
        </div>
      </main>
    );
  }

  if (!state) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] p-6">
        <div className="font-mono text-sm text-[#52525B]">Loading Barista Kiosk...</div>
      </main>
    );
  }

  const accentColor = resolveCardDesign(state.shop.theme_json).accentColor;

  return (
    <main className="min-h-screen bg-[#FAFAFA] p-5 text-[#111111]">
      <div className="mx-auto max-w-4xl space-y-5">
        {/* Flat Kiosk Header */}
        <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E4E4E7] bg-white px-5 py-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#71717A]">
              Barista Counter Kiosk
            </div>
            <h1 className="text-xl font-bold">{state.shop.name}</h1>
          </div>
          <span
            className="inline-flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-xs font-semibold"
            style={{
              backgroundColor: offlineBuffered ? "#FEF3C7" : "#DCFCE7",
              borderColor: offlineBuffered ? "#F59E0B" : "#16A34A",
              color: offlineBuffered ? "#92400E" : "#166534",
            }}
          >
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: offlineBuffered ? "#F59E0B" : "#16A34A" }}
            />
            {offlineBuffered ? "Buffered Offline" : "Live Sync"}
          </span>
        </header>

        <div className="grid gap-5 md:grid-cols-2">
          {/* Backup Rotating 30s QR Code */}
          <section className="flex flex-col items-center rounded-2xl border border-[#E4E4E7] bg-white p-6 text-center">
            <h2 className="text-sm font-bold uppercase tracking-wider text-[#111111]">
              Backup Stamp QR
            </h2>
            <p className="mt-1 text-xs text-[#52525B]">
              Customers who can&apos;t tap the card can scan this rotating code in their camera.
            </p>

            <div className="mt-5 rounded-xl border-2 border-[#111111] bg-white p-3">
              <canvas ref={canvasRef} className="block" />
            </div>

            <div className="mt-5 w-full max-w-[280px]">
              <div className="flex items-center justify-between font-mono text-xs">
                <span className="text-[#71717A]">Rotates in</span>
                <span className="font-bold">{String(secondsLeft).padStart(2, "0")}s</span>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-[#E4E4E7]">
                <div
                  className="h-full transition-all duration-200"
                  style={{ width: `${stepPct}%`, backgroundColor: accentColor }}
                />
              </div>
            </div>
          </section>

          {/* Live Recent Redemptions Verification Strip (last 5 min) */}
          <section className="flex flex-col rounded-2xl border border-[#E4E4E7] bg-white p-6">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold uppercase tracking-wider text-[#111111]">
                Recent Redemptions (5 min)
              </h2>
              <span className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 font-mono text-xs font-semibold">
                {state.recent_redemptions.length}
              </span>
            </div>
            <p className="mt-1 text-xs text-[#52525B]">
              Match the 4-character code shown on the customer&apos;s live countdown screen.
            </p>

            <div className="mt-4 flex-1 space-y-2.5">
              {state.recent_redemptions.length === 0 ? (
                <div className="flex h-48 items-center justify-center rounded-xl border border-dashed border-[#D4D4D8] text-xs text-[#71717A]">
                  No redemptions in the last 5 minutes.
                </div>
              ) : (
                state.recent_redemptions.map((item) => {
                  const leftSec = Math.max(
                    0,
                    Math.ceil((new Date(item.expires_at).getTime() - syncedNowMs) / 1000),
                  );
                  const active = leftSec > 0;
                  return (
                    <div
                      key={item.id}
                      className="flex items-center justify-between rounded-xl border px-4 py-3"
                      style={{
                        borderColor: active ? accentColor : "#E4E4E7",
                        backgroundColor: active ? "#FFF7ED" : "#FAFAFA",
                      }}
                    >
                      <div>
                        <div className="text-sm font-bold text-[#111111]">{item.reward_title}</div>
                        <div className="mt-0.5 font-mono text-xs text-[#52525B]">
                          {active ? `ACTIVE · ${leftSec}s left` : "EXPIRED"}
                        </div>
                      </div>
                      <div className="rounded-lg border-2 border-[#111111] bg-white px-3 py-1.5 font-mono text-xl font-bold tracking-[0.2em]">
                        {item.verification_code}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </section>
        </div>
      </div>
    </main>
  );
}
