import "./contrast.css";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, refreshInterval, useConnectionHealth, type Settings } from "../api";
import type { Translate } from "../i18n";
import { useSessionCommand } from "../sessionCommand";
import { Check } from "./Check";
import { Comparison } from "./Comparison";
import { Note } from "./Note";
import { Paging, Picker } from "./Picker";
import { Practice } from "./Practice";
import { contrastError, directional, pairLink, timestamp, type PairDetail, type PairList, type PairStatus, type PairSummary } from "./types";

type Props = { t: Translate; settings: Settings; offline: boolean };
type Action = "arm" | "start" | "reveal" | "snooze" | "ignore" | "restore" | "delete";
const root = "/progress/contrast";
const statuses = ["due", "practice", "waiting", "passed", "hidden"] as const;
const uuid = /^[a-f\d]{8}(-[a-f\d]{4}){3}-[a-f\d]{12}$/i;
function identify(value: string | null) { return value && uuid.test(value) ? value : null; }
function tabLabel(tab: PairStatus, t: Translate) {
  return {
    due: t("Do sprawdzenia", "Ready to check"), practice: t("Do przećwiczenia", "To practice"),
    waiting: t("Po przerwie", "After the break"), passed: t("Rozróżniam", "I can tell them apart"), hidden: t("Odłożone", "Set aside"),
  }[tab];
}

function PairRow({ pair, zone, settings, t }: Omit<Props, "offline"> & { pair: PairSummary; zone: string }) {
  const [a, b] = pair.cards ?? [];
  const locale = settings.global.language;
  const name = pair.session_id ? t("Wznów", "Resume") :
    pair.status === "due" ? t("Sprawdź bez podpowiedzi", "Check without hints") :
    pair.stale ? t("Wymaga przeglądu", "Needs review") : t("Otwórz porównanie", "Open comparison");
  return <div className="contrast-stack">
    <strong>{pair.material}{a && b && <> · {a.label} / {b.label}</>}</strong>
    <div>{directional(pair.direction, t)}{pair.eligible_at && <> · {timestamp(pair.eligible_at, zone, locale)}</>}</div>
    {a && b && pair.origin === "manual" && <span>{t("Wybrano samodzielnie", "Chosen manually")}</span>}
    {a && b && !!pair.a_to_b && <span>{t("Pytano o", "Asked about")} {a.label} · {t("odpowiedź do", "answer for")} {b.label} ({pair.a_to_b})</span>}
    {a && b && !!pair.b_to_a && <span>{t("Pytano o", "Asked about")} {b.label} · {t("odpowiedź do", "answer for")} {a.label} ({pair.b_to_a})</span>}
    {pair.last_error_at && <span className="muted">{t("Ostatnia pomyłka", "Last mix-up")} · {timestamp(pair.last_error_at, zone, locale)}</span>}
    {pair.result && <span>{pair.result.correct}/2 · {timestamp(pair.result.at, zone, locale)}</span>}
    {pair.reopened && <strong>{t("Pomyłka wróciła", "The mix-up returned")}</strong>}
    <Link to={pair.session_id ? root + "?pair=" + pair.id + "&check=" + pair.session_id : pairLink(pair)}>{name}</Link>
  </div>;
}

function PairPanel({ id, focus, t, settings, offline, copied, copy, onCopyUsed }: Props & {
  id: string; focus: string | null; copied?: string; copy: (body: string, set: string) => void; onCopyUsed: () => void;
}) {
  const [practice, setPractice] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [dirtyNote, setDirtyNote] = useState(false);
  const connected = useConnectionHealth();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const commands = useSessionCommand();
  const path = "contrast/pairs/" + id;
  const detail = useQuery({ queryKey: ["study", "contrast", "pair", id], queryFn: () => api<PairDetail>(path),
    refetchOnWindowFocus: "always", refetchInterval: query => refreshInterval(connected, query.state.data, 30000), gcTime: 0 });
  const pair = detail.isError ? undefined : detail.data;
  async function act(action: Action) {
    if (!pair || busy || offline) return;
    if (dirtyNote && !commands.pending.current && ["delete", "arm", "snooze", "ignore", "restore"].includes(action) &&
      !window.confirm(t("Porzucić niezapisane zmiany wskazówki?", "Discard unsaved memory note changes?"))) return;
    if (action === "reveal" && !commands.pending.current && !window.confirm(t(
      "Pokazanie porównania przerwie sprawdzenie i usunie roboczą odpowiedź. Po nauce wybierz „Sprawdź później”, aby ustawić nową przerwę.",
      "Opening the comparison interrupts the check and discards its draft answer. Choose Check later after reviewing to set a new break."
    ))) return;
    setBusy(true); setMessage("");
    try {
      let revision = pair.revision;
      if (action === "delete" && !commands.pending.current) {
        const preview = await api<{ revision: number; has_note: boolean; cycles: number }>(path + "/delete");
        const count = t("Cykle sprawdzenia do usunięcia", "Check cycles to delete") + " · " + preview.cycles;
        const note = preview.has_note ? t("Zapisana wskazówka zostanie usunięta.", "The saved memory note will be deleted.") : "";
        if (!window.confirm([count, note, t("Odpowiedzi pozostaną w historii nauki. Usunąć parę?",
          "Answers stay in study history. Delete this pair?")].filter(Boolean).join(" "))) return;
        revision = preview.revision;
      }
      const body = action === "arm" || action === "start" ? { token: pair.token } : {};
      const { result } = await commands.send<{ id: string; session_id?: string }>(settings, revision, path + "/" + action, action, body, body);
      if (action === "arm" || action === "delete") { setPractice(false); setDirtyNote(false); }
      if (action === "start" && result.session_id) {
        navigate(root + "?pair=" + id + "&check=" + result.session_id);
      } else if (action === "delete" || action === "snooze" || action === "ignore" || action === "restore") {
        navigate(root + (action === "snooze" || action === "ignore" ? "?tab=hidden" : ""));
      } else await detail.refetch();
      void cache.invalidateQueries({ queryKey: ["study"] });
    } catch (error) {
      setMessage(contrastError(error, t));
      if (!commands.pending.current) void detail.refetch();
    } finally { setBusy(false); }
  }
  if (!pair) return <p role={detail.isError ? "alert" : "status"}>{detail.isError ? contrastError(detail.error, t) : t("Ładowanie…", "Loading…")}</p>;
  const disabled = offline || busy || !!commands.uncertain;
  const canCompare = !pair.locked && !pair.stale && pair.cards && pair.token;
  return <>
    {message && <p role="alert">{message}</p>}
    {commands.uncertain && <button disabled={offline || busy} onClick={() => {
      if (commands.uncertain) void act(commands.uncertain.action as Action);
    }}>{t("Sprawdź i ponów", "Check and retry")}</button>}
    {practice && canCompare && pair.token ? <Practice id={id} token={pair.token} t={t} settings={settings} offline={disabled}
      exit={() => setPractice(false)} arm={() => void act("arm")} /> : <section className="panel contrast-panel">
      <h2>{pair.stale ? t("Wymaga przeglądu", "Needs review") : pair.locked ?
        t("Zaplanowane sprawdzenie", "Scheduled check") : t("Porównanie fiszek", "Compare flashcards")}</h2>
      <p>{pair.material} · {directional(pair.direction, t)}</p>
      {pair.locked && <>
        {pair.eligible_at && <p>{t("Samodzielna próba od", "Check without hints from")} · {timestamp(pair.eligible_at, pair.timezone, settings.global.language)}</p>}
        {pair.stale && <p>{t("Treść się zmieniła. Odsłoń porównanie, aby przerwać bieżący cykl.", "The content changed. Reveal the comparison to interrupt the current check.")}</p>}
        <div className="form-actions">
          {!pair.stale && (pair.session_id ? <Link className="primary" to={root + "?pair=" + id + "&check=" + pair.session_id}>{t("Wznów", "Resume")}</Link> :
            <button className="primary" disabled={disabled || !pair.due} onClick={() => void act("start")}>{t("Sprawdź bez podpowiedzi", "Check without hints")}</button>)}
          <button disabled={disabled} onClick={() => void act("reveal")}>{t("Pokaż i zacznij przerwę od nowa", "Reveal and restart the break")}</button>
        </div>
      </>}
      {!pair.locked && pair.stale && <>
        <p>{t("Treść się zmieniła. Możesz wybrać aktualne fiszki i zachować tekst wcześniejszej wskazówki.", "The content changed. Choose current flashcards and keep the text of the previous memory note.")}</p>
        <Note id={id} t={t} settings={settings} offline={offline} readonly copy={body => {
          if (window.confirm(t("Użyć tekstu dawnej wskazówki w nowej parze?", "Use the previous memory note in a new pair?")))
            copy(body, pair.set_id);
        }} />
        <Link to={root + "?choose=1&set=" + pair.set_id}>{t("Wybierz aktualne fiszki", "Choose current flashcards")}</Link>
      </>}
      {canCompare && pair.cards && <>
        {pair.origin === "manual" && <p>{t("Wybrano samodzielnie", "Chosen manually")}</p>}
        <Comparison cards={pair.cards} direction={pair.direction} evidence={pair.evidence} focus={focus ?? undefined} settings={settings} t={t} />
        <Note id={id} t={t} settings={settings} offline={offline} onDirty={setDirtyNote} copied={copied} onCopyUsed={onCopyUsed} />
        <div className="form-actions">
          <button className="primary" disabled={disabled} onClick={() => {
            if (!dirtyNote || window.confirm(t("Porzucić niezapisane zmiany wskazówki?", "Discard unsaved memory note changes?"))) {
              setDirtyNote(false); setPractice(true);
            }
          }}>{t("Poćwicz różnicę", "Practice the difference")}</button>
          <button disabled={disabled} onClick={() => void act("arm")}>{t("Sprawdź później", "Check later")}</button>
          <Link to={root + "?" + new URLSearchParams({ set: pair.set_id, cards: pair.cards.map(card => card.id).join(","),
            answer: pair.direction === "front" ? "back" : "front" })}>{t("Osobna para w drugim kierunku", "Separate pair in the other direction")}</Link>
        </div>
      </>}
      <div className="form-actions">
        {!pair.stale && <button disabled={disabled} onClick={() => void act("snooze")}>{t("Odłóż na tydzień", "Set aside for a week")}</button>}
        {!pair.locked && pair.can_ignore && <button disabled={disabled} onClick={() => void act("ignore")}>{t("Nie sugeruj tej pary", "Stop suggesting this pair")}</button>}
        {pair.hidden && <button disabled={disabled} onClick={() => void act("restore")}>{t("Pokaż ponownie", "Show again")}</button>}
        <button className="danger" disabled={disabled} onClick={() => void act("delete")}>{t("Usuń moją parę", "Delete my pair")}</button>
      </div>
    </section>}
  </>;
}

export default function ContrastPage({ t, settings, offline }: Props) {
  const [params, setParams] = useSearchParams();
  const [copied, setCopied] = useState<{ body: string; chooser: string; target?: string }>();
  const connected = useConnectionHealth();
  const cache = useQueryClient();
  const pair = identify(params.get("pair"));
  const check = identify(params.get("check"));
  const set = identify(params.get("set"));
  const ids = (params.get("cards") ?? "").split(",").filter(value => identify(value));
  const revisions = (params.get("revisions") ?? "").split(",").map(Number).filter(value => Number.isInteger(value) && value >= 1);
  const choosing = params.get("choose") === "1" || !!set && ids.length === 2;
  const tab = statuses.find(status => status === params.get("tab")) ?? "practice";
  const page = Math.max(1, Math.min(100000, Math.floor(Number(params.get("page")) || 1)));
  const listArgs = new URLSearchParams({ status: tab, page: String(page) });
  if (set) listArgs.set("set_id", set);
  const list = useQuery({ queryKey: ["study", "contrast", "list", listArgs.toString()], enabled: !pair && !check && !choosing,
    queryFn: () => api<PairList>("contrast/pairs?" + listArgs), gcTime: 0,
    refetchOnWindowFocus: "always", refetchInterval: query => refreshInterval(connected, query.state.data, 30000) });
  const data = list.isError ? undefined : list.data;
  const link = (query: Record<string, string>) => root + "?" + new URLSearchParams({ ...(set ? { set } : {}), ...query });
  return <div className="contrast-page">
    <nav aria-label={t("Mylone pojęcia", "Confused concepts")} className="form-actions">
      <Link to="/progress?tab=mistakes">{t("← Błędy do powtórzenia", "← Mistakes to revisit")}</Link>
      {(pair || check || choosing) && <Link to={set ? link({}) : root}>{t("Wszystkie pary", "All pairs")}</Link>}
    </nav>
    <h1 id="page-title" tabIndex={-1}>{t("Mylone pojęcia", "Confused concepts")}</h1>
    {offline && <p role="status">{t("Porównania i sprawdzenia wymagają połączenia.", "Comparisons and checks require a connection.")}</p>}
    {check ? <Check key={check} id={check} pair={pair} t={t} offline={offline} settings={settings} /> :
      pair ? <PairPanel key={pair} id={pair} focus={params.get("focus")} t={t} offline={offline} settings={settings}
        copied={copied?.target === pair ? copied.body : undefined} onCopyUsed={() => setCopied(undefined)} copy={(body, set) => {
          const chooser = new URLSearchParams({ choose: "1", set, copy: "1" });
          setCopied({ body, chooser: chooser.toString() });
          setParams(chooser);
        }} /> :
      choosing ? <Picker key={params.toString()} t={t} settings={settings} offline={offline}
        initialSet={set ?? ""} initialIds={ids.length === 2 ? ids : []} initialDirection={params.get("answer") === "front" ? "front" : "back"}
        initialRevisions={revisions} suggested={params.get("origin") === "suggested"} open={id => {
          if (copied?.chooser === params.toString()) setCopied({ ...copied, target: id });
          setParams({ pair: id }); void cache.invalidateQueries({ queryKey: ["study", "contrast"] });
        }} /> : <section className="panel contrast-panel">
          <div className="form-actions">
            {data?.can_choose && <Link className="primary" to={link({ choose: "1" })}>{t("Wybierz dwie fiszki", "Choose two flashcards")}</Link>}
            {set && <Link to={root}>{t("Wszystkie zestawy", "All sets")}</Link>}
            {data && !data.can_choose && <Link to={set ? "/material/" + set : "/library"}>{t("Wróć do materiałów", "Back to materials")}</Link>}
          </div>
          {list.isError && <p role="alert">{contrastError(list.error, t)}</p>}
          {list.isPending && <p role="status">{t("Ładowanie…", "Loading…")}</p>}
          {data && <>
            <p>{t("Rozróżniane po przerwie", "Confirmed after a break")} · {data.confirmed}/{data.attempted}</p>
            {data.recommendation && <section className="contrast-recommendation">
              <h2>{t("Zalecane teraz", "Recommended now")}</h2>
              <PairRow pair={data.recommendation} zone={data.timezone} t={t} settings={settings} />
            </section>}
            <nav className="contrast-tabs" aria-label={t("Stan par", "Pair status")}>{statuses.map(status =>
              <Link key={status} aria-current={tab === status ? "page" : undefined} to={link({ tab: status })}>
                {tabLabel(status, t)} ({data.counts[status]})</Link>)}</nav>
            {data.items.length ? <ul className="contrast-list">{data.items.map(item => <li key={pairLink(item)}>
              <PairRow pair={item} zone={data.timezone} t={t} settings={settings} />
            </li>)}</ul> : <p>{tab === "practice" ? t(
              "Sugestia pojawia się po jednoznacznych zamianach w co najmniej dwóch różnych sesjach. Możesz też wybrać dwie fiszki.",
              "A suggestion appears after unambiguous mix-ups in at least two separate sessions. You can also choose two flashcards."
            ) : t("Brak par w tym widoku.", "No pairs in this view.")}</p>}
            <Paging page={data.page} count={data.page_count} move={next => setParams(new URLSearchParams(link({ tab, page: String(next) }).split("?")[1]))} t={t} />
          </>}
        </section>}
  </div>;
}
