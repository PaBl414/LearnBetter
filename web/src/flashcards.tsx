import { useSessionCommand } from "./sessionCommand";
import { BusyIndicator, useDelayed } from "./pageStatus";
import { StudyUnavailable } from "./pageStatus";
import { answerSide as readAnswerSide, visibleSide } from "./flashcardDirection";
import { isTextEntry, useCardSwipe } from "./accessibility";
import { MistakesPanel } from "./studyCoach";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, canRetryCommand, envelope, HttpError, type Settings } from "./api";
import { CardAudio, Picture, Rich, CardFace, SwipeHint, type CardMotion, type Card } from "./cardMedia";
import type { Translate } from "./i18n";
import { getBatchVisit, markBatch, readCardIds, type ReviewPreview } from "./setView/setStudy";
import { ReturnToSet } from "./setView/ReturnToSet";

type Mode = "browse" | "sort" | "review";
type ReviewSettings = { timezone: string; daily_limit: number; retention: number };
type Home = { settings: ReviewSettings; active: { id: string; mode: Mode } | null; introduced: number };
type Player = {
  id: string; revision: number; active: boolean; mode: Mode;
  scope: { set_id: string | null; origin: string | null; answer_side?: "front" | "back"; batch?: {part:number;parts:number;total:number;next:string|null;skipped:number} };
  card: (Omit<Card, "front" | "back"> & {front?: string; back?: string; material_id?: string}) | null; flipped: boolean; position: number; total: number;
  known: number; learning: number; ratings: number; speed: number; auto: boolean; auto_running: boolean;
  outcome: "known" | "learning" | null; can_undo: boolean; predictions: Record<string, string>; next_due: string | null;
  server_time: string; introduced: number; daily_limit: number; timezone: string;
};

const rootKey = ["study", "flashcards"];
const modeName = (mode: Mode, t: Translate) => ({
  browse: t("Przeglądanie", "Browse"), sort: t("Sortowanie", "Sort"), review: t("Powtórki FSRS", "FSRS reviews"),
})[mode];
const ratings = [[1, "Powtórz", "Again"], [2, "Trudno", "Hard"], [3, "Dobrze", "Good"], [4, "Łatwo", "Easy"]] as const;

export function FlashcardSetup({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [params, setParams] = useSearchParams();
  const {state:routeState}=useLocation();
  const scope = params.get("set"), origin = params.get("origin");
  const {ids:selected,problem}=readCardIds(params.get("cards"),100);
  const batch=params.get("batch")==="1";
  const visit=getBatchVisit(routeState?.setBatch);
  const [acceptPreview,setAcceptPreview]=useState(false);
  const [retrying,setRetrying]=useState(false);
  const answerSide = readAnswerSide(params.get("answer"));
  const review = params.get("review") === "1";
  const [workload, setWorkload] = useState(false);
  const forecast = useQuery({ queryKey: ["study", "flashcards", "workload"], enabled: workload && !offline,
    queryFn: () => api<{ reviews: Record<string, number>; cards: number; sampled: boolean }>("flashcards/workload") });
  const home = useQuery({ queryKey: [...rootKey, "home"], queryFn: () => api<Home>("flashcards") });
  const catalog = useQuery({ queryKey: ["library", "flashcard-scope"], enabled: !origin,
    queryFn: () => api<{ items: { id: string; title: string; kind: string; card_count: number }[] }>("catalog") });
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const starting = useRef(false);
  const [pendingMode,setPendingMode]=useState<Mode|null>(null);
  const retryStart = useRef<{key:string;command:ReturnType<typeof envelope>;seed:number;scope:object}>(undefined);
  const profile = home.data;
  const batchPreview=useQuery({
    queryKey:["study","set-batch-preview","flashcards",selected],
    queryFn:({signal})=>api<ReviewPreview>("flashcards/selection-preview",{ids:selected},undefined,signal),
    enabled:batch&&!!selected&&!offline,gcTime:0,retry:false,
  });
  const selectionToken=batchPreview.data?.selection_token;
  const outdated=batch&&!!visit?.token&&!!selectionToken&&visit.token!==selectionToken&&!acceptPreview;
  const invalid=!!problem||batch&&!selected;
  async function start(mode: Mode) {
    if (!profile || starting.current || offline || invalid ||
        (batch&&!retrying&&(!selectionToken||outdated||batchPreview.isError||batchPreview.isFetching))) return;
    if (!retrying&&profile.active && !window.confirm(t("Rozpocząć nową sesję zamiast bieżącej?", "Replace the current session?"))) return;
    starting.current=true; setPendingMode(mode); setBusy(true); setMessage("");
    const args={mode,set_id:selected?.length?null:scope,origin:selected?.length?null:origin,
      selected:selected?.length?selected:null,answer_side:answerSide,replace:profile.active?.id??null,
      ...(batch?{selection_token:selectionToken,preview_required:true}:{})};
    const key=JSON.stringify({...args,replace:undefined});
    const attempt=retryStart.current??{key,command:envelope(settings),seed:crypto.getRandomValues(new Uint32Array(1))[0]%2147483648,scope:args};
    retryStart.current=attempt;
    try {
      const session = await api<{ id: string }>("flashcards", { ...attempt.command, scope: {
        ...args,...("scope" in attempt ? attempt.scope as typeof args : {}),seed:attempt.seed,
      } });
      retryStart.current=undefined;
      setRetrying(false);
      if(batch)markBatch(routeState?.setBatch,"started");
      void home.refetch();
      navigate("/flashcards/" + session.id,{state:routeState});
    } catch (error) {
      const uncertain=canRetryCommand(error);setRetrying(uncertain);
      if(!uncertain)retryStart.current=undefined;
      if(batch&&error instanceof HttpError&&error.status===409){setAcceptPreview(false);void batchPreview.refetch();}
      setMessage(uncertain?t("Nie znamy wyniku zapisu. Sprawdź i ponów.","Save outcome unknown. Check and retry."):
        t("Nie udało się rozpocząć. Sprawdź aktualny podgląd lub zakres fiszek.","Could not start. Check the current preview or card scope."));
      void home.refetch();
    }
    finally { starting.current=false; setPendingMode(null); setBusy(false); }
  }
  async function preferences(timezone: string, daily_limit: number, retention: number) {
    setBusy(true); setMessage("");
    try {
      await api("flashcards/settings", { ...envelope(settings), settings: { timezone, daily_limit, retention } });
      await home.refetch();
      setMessage(t("Zapisano ustawienia powtórek.", "Review settings saved."));
    } catch { setMessage(t("Sprawdź strefę IANA, np. Europe/Warsaw.", "Check the IANA timezone, e.g. Europe/Warsaw.")); }
    finally { setBusy(false); }
  }

  return <>
    <ReturnToSet settings={settings} t={t}/>
    <h1 id="page-title" tabIndex={-1}>{t("Fiszki i powtórki", "Flashcards and reviews")}</h1>
    {home.isPending ? <p role="status">{t("Ładowanie…", "Loading…")}</p> : home.isError ? <p role="alert">{t("Nie można odczytać sesji.", "Could not load the session.")}</p> : null}
    {profile && <>
      {profile.active && <section className="panel flashcard-resume">
        <h2>{t("Ostatnia sesja", "Latest session")}</h2>
        <Link to={"/flashcards/" + profile.active.id}>{t("Wznów", "Resume")} · {modeName(profile.active.mode, t)}</Link>
      </section>}
      <section className="panel catalog-form">
        {invalid?<p role="alert">{problem==="limit"?t("Jedna partia może zawierać najwyżej 100 fiszek.","A batch can contain at most 100 cards."):
          t("Wybór musi zawierać poprawne, niepowtarzające się identyfikatory fiszek.","The selection must contain valid, unique card IDs.")}</p>:
        selected?.length ? <p>{t("Wybrane fiszki do powtórki", "Selected cards to revisit")} · {selected.length}</p> :
          origin ? <p>{t("Zakres z wybranej sesji", "Scope from the selected session")}</p> :
          <label>{t("Zakres", "Scope")}<select value={scope ?? ""} onChange={event => {
            const next = new URLSearchParams(params);
            if (event.target.value) next.set("set", event.target.value); else next.delete("set");
            setParams(next);
          }}>
            <option value="">{t("Wszystkie aktywne zestawy", "All active sets")}</option>
            {scope && !catalog.data?.items.some(item => item.id === scope && item.kind === "set" && item.card_count > 0) &&
              <option value={scope}>{t("Wybrany zestaw", "Selected set")}</option>}
            {catalog.data?.items.filter(item => item.kind === "set" && item.card_count > 0).map(item =>
              <option key={item.id} value={item.id}>{item.title}</option>)}
          </select></label>}
        {batch&&!invalid&&<p role="status">{t("Dostępne teraz w FSRS","Available now in FSRS")}: {batchPreview.data?.available_now??"…"}
          {batchPreview.isError&&<> · {t("Nie udało się przygotować podglądu.","Could not prepare preview.")} <button onClick={()=>void batchPreview.refetch()}>{t("Ponów","Retry")}</button></>}
          {outdated&&<> · {t("Zakres zmienił się od ostatniego podglądu.","The scope changed since the previous preview.")} <button onClick={()=>setAcceptPreview(true)}>{t("Przyjmij aktualny podgląd","Accept current preview")}</button></>}
        </p>}
        <label>{t("Kierunek", "Direction")}<select value={answerSide} disabled={busy || retrying || batch || params.get("mistakes") === "1"} onChange={event => {
          const next = new URLSearchParams(params);
          next.set("answer", event.target.value);
          setParams(next, { replace: true });
        }}>
          <option value="front">{t("Definicja → pojęcie", "Definition → term")}</option>
          <option value="back">{t("Pojęcie → definicja", "Term → definition")}</option>
        </select></label>
        <div className="form-actions">{(batch?["review"] as const:selected?.length || params.get("mistakes") === "1" ? ["browse"] as const : review ? ["review", "browse", "sort"] as const : ["browse", "sort", "review"] as const).map(mode =>
          <button key={mode} className={mode === "review" ? "primary" : undefined} disabled={busy || offline||invalid||
            (batch&&!retrying&&(!selectionToken||outdated||batchPreview.isError||batchPreview.isFetching))}
            aria-busy={pendingMode===mode} onClick={() => void start(mode)}>{retrying?t("Sprawdź i ponów","Check and retry"):modeName(mode, t)}<BusyIndicator active={pendingMode===mode}/></button>)}</div>
        <p>{t("Dziś rozpoczęte nowe fiszki", "New cards introduced today")}: {profile.introduced} / {profile.settings.daily_limit} · {profile.settings.timezone}</p>
      </section>
      {settings.role === "edit" && <details className="panel flashcard-resume"><summary>{t("Ustawienia powtórek", "Review settings")}</summary>
        <form className="catalog-form" key={profile.settings.timezone + "/" + profile.settings.daily_limit + "/" + profile.settings.retention} onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          void preferences(String(fields.get("timezone")).trim(), Number(fields.get("daily_limit")), Number(fields.get("retention")));
        }}>
          <label>{t("Strefa czasowa (IANA)", "Timezone (IANA)")}<input name="timezone" maxLength={80} required defaultValue={profile.settings.timezone} /></label>
          <label>{t("Dzienny limit nowych fiszek", "Daily new-card limit")}<input name="daily_limit" type="number" min="0" max="500" required defaultValue={profile.settings.daily_limit} /></label>
          <label>{t("Cel zapamiętania", "Retention goal")}<select name="retention" defaultValue={profile.settings.retention}>
            {[85, 90, 95].map(value => <option value={value} key={value}>{value}%</option>)}
          </select></label>
          <button disabled={busy || offline}>{t("Zapisz", "Save")}</button>
        </form>
        <button disabled={offline} onClick={() => setWorkload(value => !value)}>{t("Symulacja na 30 dni", "30-day forecast")}</button>
        {workload && forecast.isPending && <p role="status">{t("Obliczam…", "Calculating…")}</p>}
        {workload && forecast.isError && <p role="alert">{t("Nie można przygotować symulacji.", "Forecast unavailable.")}</p>}
        {workload && forecast.data && <>
          <p>{t("Szacunek dla zaplanowanych fiszek, przy ocenie „Dobrze” w każdej powtórce.", "Estimate for scheduled cards, assuming a Good grade each time.")}</p>
          <ul>{Object.entries(forecast.data.reviews).map(([target, count]) => <li key={target}>{target}% · {count}</li>)}</ul>
          {forecast.data.sampled && <p>{t("Uwzględniono pierwsze 2000 kart.", "The first 2,000 cards were included.")}</p>}
        </>}
      </details>}
      {!selected?.length && <MistakesPanel t={t} settings={settings} scope={scope ?? ""} offline={offline} difficulties />}
      {message && <p role="status">{message}</p>}
    </>}
  </>;
}

export function FlashcardSession({ settings, t, offline, focused, setFocused }: {
  settings: Settings; t: Translate; offline: boolean; focused: boolean; setFocused: (value: boolean) => void;
}) {
  const { id = "" } = useParams();
  const {state:routeState}=useLocation();
  const query = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [visible, setVisible] = useState(() => !document.hidden);
  const panel = useRef<HTMLDivElement>(null);
  const focusButton = useRef<HTMLButtonElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const pointer = useRef<{x: number; y: number; id:number} | null>(null);
  const [drag, setDrag] = useState(0);
  const dragFrame = useRef(0);
  function clearDrag() { cancelAnimationFrame(dragFrame.current); pointer.current = null; setDrag(0); }
  useEffect(() => {
    const hide=()=>{if(document.hidden){swiped.current=true;clearDrag();}};
    window.addEventListener("blur",clearDrag);document.addEventListener("visibilitychange",hide);
    return()=>{cancelAnimationFrame(dragFrame.current);window.removeEventListener("blur",clearDrag);document.removeEventListener("visibilitychange",hide);};
  }, []);
  const swiped = useRef(false);
  const sending = useRef(false);
  const commands = useSessionCommand();
  const savingCommand = useDelayed(busy,180);
  const session = useQuery({ queryKey: [...rootKey, id], queryFn: () => api<Player>("flashcards/" + id),
    refetchOnMount: "always",
    refetchInterval: result => result.state.data?.mode === "review" && !result.state.data?.card && !offline ? 2000 : false });
  const [frozen,setFrozen]=useState<Player>();
  const data = frozen ?? session.data;
  useEffect(()=>{
    if(data?.mode==="review"&&data.active&&!data.card&&data.ratings>0)markBatch(routeState?.setBatch,"finished");
  },[data,routeState?.setBatch]);
  const revision = data?.revision;
  useEffect(()=>{if(pointer.current){swiped.current=true;clearDrag();}},[revision]);
  const [motion, setMotion] = useState<CardMotion>();
  const send = useCallback(async (action: string, values: object = {}) => {
    if (offline || sending.current || revision === undefined) return;
    sending.current = true;
    setFrozen(data);
    setBusy(true); setMessage("");
    const key = [...rootKey, id];
    try {
      const {result,replay} = await commands.send<Player>(settings,revision,"flashcards/"+id+"/action",action,values,{operation:{action,...values}});
      const previous = query.getQueryData<Player>(key);
      if (!replay && previous?.revision === revision && result.revision > revision && result.card && previous.card) {
        const before = visibleSide(previous.scope.answer_side ?? "front", previous.flipped);
        const after = visibleSide(result.scope.answer_side ?? "front", result.flipped);
        if ((action === "flip" && previous.card.id === result.card.id && before !== after) ||
            ((action === "next" || action === "previous") && previous.mode === "browse" && previous.card.id !== result.card.id)) {
          setMotion({ kind: action as CardMotion["kind"], target: result.card.id + after });
        }
      }
      query.setQueryData<Player>(key, previous => previous && previous.revision > result.revision ? previous : result);
    } catch {
      setMessage(t("Stan się zmienił lub zapis się nie udał. Odświeżono sesję.", "The session changed or could not be saved. Refreshed the session."));
      if (!commands.pending.current) await query.invalidateQueries({ queryKey: key });
    } finally { if(!commands.pending.current)setFrozen(undefined);sending.current = false; setBusy(false); }
  }, [id, offline, query, revision, settings, t, commands, data]);
  const sendLatest = useRef(send);
  sendLatest.current = send;

  useEffect(() => {
    function visibility() {
      setVisible(!document.hidden);
      if (document.hidden) panel.current?.querySelectorAll("audio").forEach(audio => audio.pause());
    }
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);

  useEffect(() => {
    if (data?.card) button.current?.focus({ preventScroll: true });
  }, [data?.card?.id, data?.flipped]);

  useEffect(() => {
    if (!data?.auto || !data.active || !data.card || !visible || offline || commands.uncertain) return;
    let timer: number;
    const advance = () => {
      if (document.hidden) return;
      const audio = Array.from(panel.current?.querySelectorAll("audio") ?? []);
      if (audio.some(clip => !clip.paused && !clip.ended) || sending.current) {
        timer = window.setTimeout(advance, 150);
      } else {
        void sendLatest.current(data.flipped ? "next" : "flip");
      }
    };
    timer = window.setTimeout(advance, 1000 * data.speed);
    return () => window.clearTimeout(timer);
  }, [data?.active, data?.auto, data?.card?.id, data?.flipped, data?.revision, data?.speed, visible, offline, commands.uncertain]);

  function toggleFocus(value: boolean) {
    setFocused(value);
    requestAnimationFrame(() => focusButton.current?.focus({ preventScroll: true }));
  }
  useEffect(() => {
    if (!focused) return;
    if (data && !data.active) {
      setFocused(false);
      return;
    }
    function exit(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
      event.preventDefault();
      setFocused(false);
      requestAnimationFrame(() => focusButton.current?.focus({ preventScroll: true }));
    }
    document.addEventListener("keydown", exit);
    return () => document.removeEventListener("keydown", exit);
  }, [data?.active, focused, setFocused]);

  const swipe=useCardSwipe(Boolean(data?.mode==="browse" && data.active && !busy && !offline && !commands.uncertain && !data.auto_running),step=>{
    if(!data)return;
    if(step>0 && data.position>=data.total-1){setMessage(t("Ostatnia fiszka.","Last card."));return;}
    if(step<0 && data.position===0){setMessage(t("Pierwsza fiszka.","First card."));return;}
    void send(step>0?"next":"previous");
  });
  if (!data) return <StudyUnavailable t={t} error={session.error} retry={session.isError ? () => void session.refetch() : undefined} />;
  const card = data.card;
  const disabled = busy || offline || !data.active || Boolean(commands.uncertain);
  const answerSide = data.scope.answer_side ?? "front";
  const side = visibleSide(answerSide, data.flipped);
  const media = card?.options?.media?.[side];
  const locale = settings.global.language === "pl" ? "pl-PL" : "en-GB";
  const date = (value: string) => new Date(value).toLocaleString(locale, { timeZone: data.timezone, dateStyle: "short", timeStyle: "short" });
  const due = (value: string) => {
    const seconds = Math.max(0, (Date.parse(value) - Date.parse(data.server_time)) / 1000);
    return seconds < 3600 && seconds > 0 ? t("za ", "in ") + Math.ceil(seconds / 60) + " min" : date(value);
  };
  const practice = "/learn?flashcards=" + encodeURIComponent(data.id) + "&direction=" + answerSide;

  function keyboard(event: KeyboardEvent) {
    if (!data || disabled || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
        isTextEntry(event.target) || (event.target instanceof Element && !!event.target.closest("audio"))) return;
    if (data.mode === "review" && card && data.flipped && (data.predictions[event.key])) {
      event.preventDefault(); void send("rate", { rating: Number(event.key) });
    } else if (data.mode === "sort" && card && ["ArrowRight", "ArrowLeft"].includes(event.key)) {
      event.preventDefault(); void send("sort", { outcome: event.key === "ArrowRight" ? "known" : "learning" });
    } else if (data.mode === "browse" && event.key === "ArrowRight" && card) {
      event.preventDefault(); void send("next");
    } else if (data.mode === "browse" && event.key === "ArrowLeft" && data.position > 0) {
      event.preventDefault(); void send("previous");
    }
  }

  return <section className={focused ? "flashcard-focus" : undefined} onKeyDown={keyboard}>
    {data.active && <div className="flashcard-focus-controls">
      <button type="button" ref={focusButton} aria-pressed={focused} onClick={() => toggleFocus(!focused)}>
        {focused ? t("Zakończ skupienie", "Exit focus") : t("Skupienie", "Focus")}
      </button>
    </div>}
    {!focused && <Link to={"/flashcards?answer=" + answerSide}>{t("← Sesje fiszek", "← Flashcard sessions")}</Link>}
    {!focused && <ReturnToSet settings={settings} t={t}/>}
    <h1 id="page-title" tabIndex={-1}>{modeName(data.mode, t)}</h1>
    {message && <p role="alert">{message}</p>}
    {savingCommand&&<p role="status">{t("Zapisywanie…","Saving…")}</p>}
    {commands.uncertain && <p role="status">{t("Nie znamy wyniku zapisu.","Save outcome unknown.")} <button disabled={offline||busy} onClick={()=>void send(commands.uncertain!.action,commands.uncertain!.values)}>{t("Sprawdź i ponów","Check and retry")}</button></p>}
    {!data.active && <StudyUnavailable t={t} closed />}
    {data.mode === "review" ? <p>{t("Oceny w tej sesji", "Ratings in this session")}: {data.ratings}
        {!focused && <> · {t("Nowe dziś", "New today")} {data.introduced}/{data.daily_limit}</>}</p> :
      <p>{card ? Math.min(data.position + 1, data.total) : data.position} / {data.total}
        {!focused && data.mode === "sort" && " · " + t("Umiem", "Known") + " " + data.known + " · " + t("Jeszcze się uczę", "Still learning") + " " + data.learning}</p>}
    {card && <div className="flashcards" ref={panel}>
      <p className="muted">{side === "front" ? t("Pojęcie", "Term") : t("Definicja", "Definition")}
        {data.outcome && " · " + t("Samoocena", "Self-assessment") + ": " +
          (data.outcome === "known" ? t("Umiem", "Known") : t("Jeszcze się uczę", "Still learning"))}</p>
      <button ref={button} className="flashcard flashcard-player" data-side={side} data-browse-swipe={data.mode==="browse"||undefined} disabled={offline || !data.active} aria-disabled={disabled}
        onPointerDown={event => {
          if(data.mode==="browse"){swipe.onPointerDown(event);return;}
          if (!event.isPrimary) { swiped.current = true; clearDrag(); return; }
          if (disabled || data.mode !== "sort" || event.button !== 0) return;
          swiped.current = false; pointer.current = { x: event.clientX, y: event.clientY, id: event.pointerId };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={event => {
          if(data.mode==="browse"){swipe.onPointerMove(event);return;}
          const start = pointer.current;
          if (!start || start.id !== event.pointerId) return;
          const dx=event.clientX-start.x, dy=event.clientY-start.y;
          if (Math.hypot(dx, dy) > 8) swiped.current = true;
          cancelAnimationFrame(dragFrame.current);
          dragFrame.current=requestAnimationFrame(()=>setDrag(Math.abs(dx)>1.4*Math.abs(dy)?Math.max(-120,Math.min(120,dx)):0));
        }}
        onPointerCancel={() => { swipe.onPointerCancel(); swiped.current = true; clearDrag(); }} onLostPointerCapture={() => { swipe.onLostPointerCapture(); if (pointer.current) swiped.current = true; clearDrag(); }}
        data-drag={drag >= 55 ? "known" : drag <= -55 ? "learning" : undefined}
        style={{"--card-drag": drag + "px"} as React.CSSProperties}
        onPointerUp={event => {
          if(data.mode==="browse"){swipe.onPointerUp(event);return;}
          const start = pointer.current;
          if (!start || start.id !== event.pointerId || data.mode !== "sort") return;
          clearDrag();
          const horizontal = event.clientX - start.x;
          if (Math.abs(horizontal) >= 55 && Math.abs(horizontal) >= 1.4 * Math.abs(event.clientY - start.y)) {
            swiped.current = true;
            void send("sort", { outcome: horizontal > 0 ? "known" : "learning" });
          }
        }}
        onClick={event => { if (data.mode==="browse" ? !swipe.consumeClick(event.detail) : event.detail === 0 || !swiped.current) void send("flip"); swiped.current = false; }}
        aria-label={t("Odwróć fiszkę", "Flip the card")}>
        {drag !== 0 && <span className="card-drag-label" aria-hidden="true">{drag > 0 ? t("Umiem","Known") : t("Jeszcze się uczę","Still learning")}</span>}
        <CardFace text={card[side] ?? ""} identity={card.id + side} motion={motion} />
      </button>
      {media?.image && <Picture key={card.id + side} media={media} t={t} />}
      <CardAudio key={card.id + side} card={{ ...card, front: card.front ?? "", back: card.back ?? "" }} side={side} t={t}
        settings={settings} autoplay={data.auto && visible} />
    </div>}
    {!focused && data.active && data.flipped && card?.material_id && settings.role === "edit" && !offline &&
      <Link to={"/edit/" + card.material_id + "#card-" + card.id + "-" + side} state={{ studyReturn: "/flashcards/" + id }}>
        {t("Popraw fiszkę", "Edit this card")}
      </Link>}
    {data.scope.batch && <p role="status">{t("Partia","Batch")} {data.scope.batch.part}/{data.scope.batch.parts} · {data.scope.batch.total} {t("fiszek","cards")}
      {!!data.scope.batch.skipped && " · " + t("Pominięte zmienione karty: ","Changed cards skipped: ") + data.scope.batch.skipped}</p>}
    {!card && data.scope.batch?.next && <Link className="primary" to={"/flashcards?" + new URLSearchParams({origin:data.scope.batch.next,answer:answerSide,mistakes:"1"})}>{t("Następna partia","Next batch")}</Link>}
    {data.mode==="browse"&&card&&!data.auto_running&&<SwipeHint t={t}/>}
    <div className="form-actions flashcard-actions">
      {data.mode === "browse" && <>
        <button disabled={disabled || data.position === 0} onClick={() => void send("previous")}>{t("Poprzednia", "Previous")}</button>
        <button disabled={disabled || !card} onClick={() => void send("next")}>{t("Następna", "Next")}</button>
        <button disabled={disabled} onClick={() => void send("shuffle")}>{t("Tasuj", "Shuffle")}</button>
        <button disabled={disabled || !card} aria-pressed={data.auto_running} onClick={() => void send("auto", { enabled: !data.auto_running })}>
          {data.auto_running ? t("Zatrzymaj automat", "Stop autoplay") : t("Włącz automat", "Start autoplay")}</button>
        <label>{t("Sekundy na stronę", "Seconds per side")} <select value={data.speed} disabled={disabled}
          onChange={event => void send("speed", { speed: Number(event.target.value) })}>
          {[1, 2, 3, 5, 8, 10, 15, 20, 30].map(speed => <option key={speed}>{speed}</option>)}
        </select></label>
        {!card && <button disabled={disabled} onClick={() => void send("restart")}>{t("Przeglądaj od nowa", "Browse again")}</button>}
      </>}
      {data.mode === "sort" && (card ? <>
        <button disabled={disabled} onClick={() => void send("sort", { outcome: "learning" })}>{t("← Jeszcze się uczę", "← Still learning")}</button>
        <button className="primary" disabled={disabled} onClick={() => void send("sort", { outcome: "known" })}>{t("Umiem →", "Known →")}</button>
      </> : <>
        <strong>{t("Runda zakończona.", "Round finished.")}</strong>
        <button disabled={disabled || data.learning === 0} onClick={() => void send("hard-only")}>{t("Tylko trudne", "Difficult only")}</button>
        <button disabled={disabled} onClick={() => void send("restart")}>{t("Cały zakres", "Full scope")}</button>
        {!focused && <Link to={practice}>{t("Przejdź do Ucz się", "Go to Learn")}</Link>}
      </>)}
      {data.mode === "review" && card && <div className="review-rating-area">
        <div className="review-ratings" aria-label={t("Ocena fiszki", "Card rating")}>
          {ratings.map(([rating, pl, en]) => <button key={rating} disabled={disabled || !data.flipped || !data.predictions[String(rating)]}
            onClick={() => void send("rate", { rating })}><strong>{rating} · {t(pl, en)}</strong><small>{data.flipped && data.predictions[String(rating)] ? due(data.predictions[String(rating)]) : "—"}</small></button>)}
        </div>
        {!data.flipped ? <p className="muted">{t("Odsłoń fiszkę, aby wystawić ocenę.", "Reveal the card to rate it.")}</p> :
          !Object.keys(data.predictions).length && <button disabled={disabled} onClick={() => void send("forecast")}>{t("Odśwież prognozę", "Refresh forecast")}</button>}
      </div>}
      {data.mode === "review" && !card && <>
        <span role="status">{data.next_due ? t("Następny termin ", "Next due ") + date(data.next_due) : t("Brak zaplanowanych powtórek.", "No reviews scheduled.")}</span>
        <button disabled={disabled} onClick={() => void send("browse")}>{t("Przeglądaj bez zmiany terminów", "Browse without rescheduling")}</button>
      </>}
      <button disabled={disabled || !data.can_undo} onClick={() => void send("undo")}>{t("Cofnij", "Undo")}</button>
    </div>
  </section>;
}
