import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { HttpError, errorMessage } from "./api";
import { saveState, failureText, type Translate } from "./i18n";

export function useDelayed(active: boolean, delay: number) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!active) { setVisible(false); return; }
    const timer = window.setTimeout(() => setVisible(true), delay);
    return () => window.clearTimeout(timer);
  }, [active, delay]);
  return active && visible;
}

export function BusyIndicator({ active }: { active: boolean }) {
  return <span aria-hidden="true" className="busy-indicator" data-visible={useDelayed(active,180)} />;
}

export function RefreshIndicator({ active, t }: {active:boolean;t:Translate}) {
  return <span className="refresh-indicator" role="status">{useDelayed(active,150)?t("Odświeżanie…","Refreshing…"):""}</span>;
}

export function Status({ t, error, retry, variant = "default" }: { t: Translate; error?: unknown; retry?: () => void; variant?: "default"|"day"|"list"|"card" }) {
  const visible = useDelayed(!error,150);
  return <section className={error ? "panel" : "panel page-loading"} data-loading-variant={variant} role={error ? "alert" : "status"}>
    <p>{error ? (errorMessage(error, t) ?? t("Nie udało się odczytać danych.", "Could not load the data.")) : t("Ładowanie…", "Loading…")}</p>
    {!error && <div className="loading-shapes" data-visible={visible} aria-hidden="true">{Array.from({length:variant==="list"?3:variant==="default"?1:2},(_,i)=><span key={i}/>)}</div>}
    {retry && <button onClick={retry}>{t("Spróbuj ponownie", "Try again")}</button>}
  </section>;
}

export function StudyUnavailable({ t, error, retry, closed = false }: {
  t: Translate; error?: unknown; retry?: () => void; closed?: boolean;
}) {
  const query = useQueryClient();
  const expired = closed || error instanceof HttpError && [404, 410].includes(error.status);
  if (!expired) return <Status t={t} error={error} retry={retry} />;
  return <section className="panel" role="status">
    <p>{t("Sesja jest już niedostępna.", "This session is no longer available.")}</p>
    <Link to="/" onClick={() => void query.invalidateQueries({ queryKey: ["study", "today"] })}>
      {t("Wróć do Dzisiaj", "Back to Today")}
    </Link>
  </section>;
}


export type SavePhase = "memory"|"local"|"sending"|"saved"|"conflict"|"unknown";
export function SaveStatus({phase,t,error,retry}: {phase?:SavePhase;t:Translate;error?:unknown;retry?:()=>void}) {
  if(!phase)return null;
  const labels={memory:t("Zmiany w tej karcie","Changes in this tab"),local:t("Zapisano na urządzeniu","Saved on device"),
    sending:t("Wysyłanie…","Sending…"),saved:t("Zapisano na serwerze.","Saved on server."),
    conflict:t("Konflikt zapisu","Save conflict"),unknown:t("Nie udało się potwierdzić zapisu.","Could not confirm save.")};
  const known=error instanceof HttpError?error.code:undefined;
  return <span className="save-status" data-phase={phase}><span role="status"><span aria-hidden="true">{phase==="saved"||phase==="local"?"✓":phase==="unknown"||phase==="conflict"?"!":phase==="sending"?"↻":"·"}</span>{" "}{labels[phase]}
    {known&&failureText(known,t)&&" "+failureText(known,t)+" "+saveState(known,t)}</span>
    {retry&&<button type="button" onClick={retry}>{t("Ponów zapis","Retry save")}</button>}</span>;
}
