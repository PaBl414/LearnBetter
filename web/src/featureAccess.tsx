import { Suspense, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, hasFeature, HttpError, type Capabilities, type Feature } from "./api";
import { ChunkBoundary } from "./chunkBoundary";
import { translate, type Translate } from "./i18n";
import { Status } from "./pageStatus";

export function UnavailableFeature({ t, capabilities, feature, unsupported = false }: {
  t: Translate; capabilities?: Capabilities; feature: Feature; unsupported?: boolean;
}) {
  const accountMode = capabilities?.features[feature]?.reason === "unavailable_for_accounts";
  return <section className="panel">
    <h1>{t("Funkcja niedostępna", "Feature unavailable")}</h1>
    <p>{unsupported ? t("Nauka offline wymaga bezpiecznego kontekstu i obsługi Service Worker.",
      "Offline study requires a secure context and Service Worker support.") :
      feature === "image_recall" ? t("Nauka z obrazów wymaga prywatnego konta.", "Image recall requires a private account.") :
      feature === "contrast_practice" ? t("Mylone pojęcia wymagają prywatnego konta.", "Confused concepts require a private account.") :
      feature === "card_workshop" ? t("Warsztat wymaga prywatnego konta.","Workshop requires a private account.") : accountMode ? t("Ta funkcja jest dostępna w starszym trybie ze sparowanymi urządzeniami.",
        "This feature is available in the legacy mode with paired devices.") :
        t("Serwer nie udostępnia tej funkcji.", "The server does not offer this feature.")}</p>
    <Link to="/">{t("Wróć do strony głównej", "Return home")}</Link>
  </section>;
}

export function StandaloneFeature({ feature, children }: { feature: "rooms" | "offline"; children: ReactNode }) {
  const t = translate("pl");
  const config = useQuery({ queryKey: ["capabilities"], queryFn: () => api<Capabilities>("capabilities"),
    retry: false, networkMode: "always" });
  const offlineSupported = window.isSecureContext && !!window.crypto?.subtle && "serviceWorker" in navigator;
  // A device with the legacy application shell can keep studying when disconnected.
  const cachedOffline = feature === "offline" && config.error instanceof HttpError && config.error.code === "lan_unreachable" &&
    offlineSupported && navigator.serviceWorker.controller?.scriptURL === new URL("/offline-worker.js", location.origin).href;
  if (config.isPending) return <p role="status">{t("Ładowanie…", "Loading…")}</p>;
  if (!cachedOffline && !hasFeature(config.data, feature))
    return <UnavailableFeature t={t} capabilities={config.data} feature={feature} />;
  if (feature === "offline" && !offlineSupported)
    return <UnavailableFeature t={t} feature={feature} unsupported />;
  return <ChunkBoundary t={t}><Suspense fallback={<Status t={t} />}>{children}</Suspense></ChunkBoundary>;
}
