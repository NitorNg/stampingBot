interface TelegramHapticFeedback {
  notificationOccurred?: (type: "error" | "success" | "warning") => void;
  impactOccurred?: (style: "light" | "medium" | "heavy" | "rigid" | "soft") => void;
}

interface TelegramWebAppInstance {
  initData?: string;
  initDataUnsafe?: {
    start_param?: string;
  };
  ready?: () => void;
  expand?: () => void;
  close?: () => void;
  openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
  requestWriteAccess?: (callback?: (granted: boolean) => void) => void;
  HapticFeedback?: TelegramHapticFeedback;
}

declare global {
  interface Window {
    Telegram?: {
      WebApp?: TelegramWebAppInstance;
    };
  }
}

function getWebApp(): TelegramWebAppInstance | null {
  return window.Telegram?.WebApp ?? null;
}

export function initTelegramWebApp(): void {
  const wa = getWebApp();
  wa?.ready?.();
  wa?.expand?.();
}

export function getRawInitData(): string {
  const wa = getWebApp();
  if (wa?.initData && wa.initData.length > 0) {
    return wa.initData;
  }
  // Dev-only convenience: allow passing signed initData via ?dev_init_data=... in Chrome
  if (import.meta.env.DEV) {
    const params = new URLSearchParams(window.location.search);
    const devInit = params.get("dev_init_data");
    if (devInit) return devInit;
  }
  return "";
}

export function getClientStartParam(): string | null {
  const wa = getWebApp();
  const unsafeParam = wa?.initDataUnsafe?.start_param;
  if (unsafeParam) return unsafeParam;

  const raw = getRawInitData();
  if (raw) {
    const parsed = new URLSearchParams(raw).get("start_param");
    if (parsed) return parsed;
  }
  return null;
}

export function openExternalLink(url: string): void {
  const wa = getWebApp();
  if (wa?.openLink) {
    wa.openLink(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

export function requestBotWriteAccess(): Promise<boolean> {
  const wa = getWebApp();
  if (wa?.requestWriteAccess) {
    return new Promise((resolve) => {
      wa.requestWriteAccess?.((granted) => resolve(Boolean(granted)));
    });
  }
  return Promise.resolve(true);
}

export function closeMiniApp(): void {
  getWebApp()?.close?.();
}

export function hapticSuccess(): void {
  getWebApp()?.HapticFeedback?.notificationOccurred?.("success");
}

export function hapticWarning(): void {
  getWebApp()?.HapticFeedback?.notificationOccurred?.("warning");
}

export function hapticLight(): void {
  getWebApp()?.HapticFeedback?.impactOccurred?.("light");
}
