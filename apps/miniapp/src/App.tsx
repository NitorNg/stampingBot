import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { CustomerWallet } from "./pages/CustomerWallet";

// Lazy-load non-customer surfaces so customer NFC cold-start stays ultra-fast
const BaristaKiosk = lazy(() =>
  import("./pages/BaristaKiosk").then((m) => ({ default: m.BaristaKiosk })),
);
const MerchantAdmin = lazy(() =>
  import("./pages/MerchantAdmin").then((m) => ({ default: m.MerchantAdmin })),
);
const PlatformAdmin = lazy(() =>
  import("./pages/PlatformAdmin").then((m) => ({ default: m.PlatformAdmin })),
);

function RouteFallback() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#FAFAFA] p-6">
      <div className="font-mono text-sm text-[#52525B]">Loading...</div>
    </main>
  );
}

export function App() {
  const [pathname, setPathname] = useState<string>(() => window.location.pathname);

  const navigate = useCallback((nextPath: string) => {
    if (window.location.pathname !== nextPath) {
      window.history.pushState({}, "", nextPath);
    }
    setPathname(nextPath);
  }, []);

  useEffect(() => {
    const onPopState = () => setPathname(window.location.pathname);
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  if (pathname.startsWith("/barista")) {
    return (
      <Suspense fallback={<RouteFallback />}>
        <BaristaKiosk />
      </Suspense>
    );
  }

  if (pathname.startsWith("/admin")) {
    return (
      <Suspense fallback={<RouteFallback />}>
        <MerchantAdmin onNavigate={navigate} />
      </Suspense>
    );
  }

  if (pathname.startsWith("/platform")) {
    return (
      <Suspense fallback={<RouteFallback />}>
        <PlatformAdmin onNavigate={navigate} />
      </Suspense>
    );
  }

  return <CustomerWallet onNavigate={navigate} />;
}
