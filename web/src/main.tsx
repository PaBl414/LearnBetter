import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, envelope, type Material, type Notice, type SetDetail, type Settings, useConnection } from "./api";
import { translate, type Translate } from "./i18n";
import { SettingsPage } from "./settings";
import { CatalogPage, SetTools, type CatalogSet } from "./catalog";
import { EditorPage } from "./editorPage";
import { PrintPage } from "./printPage";
import { CardAudio, DiagramPractice, Picture, Rich } from "./cardMedia";
import { ExerciseSession, ExerciseSetup } from "./exercises";
import { ExamSession, ExamSetup } from "./exams";
import { LearningSession, LearningSetup } from "./learning";
import { FlashcardSession, FlashcardSetup } from "./flashcards";
import { ProgressPage } from "./progress";
import { GameSession, GamesSetup } from "./games";
import { DocumentList, DocumentViewer } from "./documents";
import { AssistantPage } from "./assistant";
import { StudioItem, StudioPage } from "./studio";
import { GroupView, GuestRoom, RoomHost, RoomsHome } from "./rooms";
import { OfflinePage } from "./offline";
import { useStudyActivity } from "./studyActivity";
import "@fontsource-variable/inter/wght.css";
import "./style.css";

const paths = {
  home: "m3 10 9-7 9 7v10H3z M9 20v-6h6v6",
  library: "M4 5h4v15H4z M11 5h4v15h-4z M16 6l3-1 3 14-3 1z",
  bell: "M6 17h12l-2-3V9a4 4 0 0 0-8 0v5z M10 20h4",
  settings: "M4 6h16M4 12h16M4 18h16M8 4v4m8 2v4m-5 2v4",
  menu: "M4 6h16M4 12h16M4 18h16",
  search: "M17 17l4 4M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0z",
  cards: "M7 3h13v13H7z M4 7H2v14h14v-2",
  plus: "M12 5v14M5 12h14",
  exercises: "M9 5H5v15h14V5h-4 M9 3h6v4H9z m-1 10 2 2 5-5",
  exam: "M6 3h9l4 4v14H6z M14 3v5h5 M9 12h6m-6 4h6",
  learn: "M4 5c4-1 6 0 8 2 2-2 4-3 8-2v13c-4-1-6 0-8 2-2-2-4-3-8-2z M12 7v13",
  progress: "M4 4v16h16 M8 16v-4m4 4V8m4 8V5",
  games: "M6 8h12l3 8a2 2 0 0 1-3 2l-3-2H9l-3 2a2 2 0 0 1-3-2z M8 10v4m-2-2h4m5 0h.01m3 1h.01",
  group: "M15 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2 M17 14a4 4 0 0 1 4 4v2 M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0z M16 3a4 4 0 0 1 0 8",
  download: "M12 3v12m-5-5 5 5 5-5 M4 16v4h16v-4",
  chat: "M20 5H4v12h4v4l4-4h8z M8 10h8m-8 3h5",
  studio: "m5 19 10-10 3 3L8 22z M16 3v3m-1.5-1.5h3m3.5 2v3m-1.5-1.5h3M7 3v5M4.5 5.5h5",
  arrow: "M5 12h14m-5-5 5 5-5 5",
};
function Icon({ name }: { name: keyof typeof paths }) {
  return <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

function Status({ t, error, retry }: { t: Translate; error?: boolean; retry?: () => void }) {
  return <section className={error ? "panel" : "panel page-loading"} role={error ? "alert" : "status"}>
    <p>{error ? t("Nie udało się odczytać danych.", "Could not load the data.") : t("Ładowanie…", "Loading…")}</p>
    {retry && <button onClick={retry}>{t("Spróbuj ponownie", "Try again")}</button>}
  </section>;
}

function Search({ t, onDone }: { t: Translate; onDone?: () => void }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const term = String(new FormData(event.currentTarget).get("q") || "").trim();
    const query = term ? "?" + new URLSearchParams({ q: term }) : "";
    onDone?.();
    navigate("/library" + query);
  }
  return <form className="search" role="search" onSubmit={find}>
    <input key={params.get("q")} name="q" type="search" maxLength={100}
      defaultValue={params.get("q") ?? ""} placeholder={t("Szukaj w zestawach", "Search sets")}
      aria-label={t("Szukaj w zestawach", "Search sets")} />
    <button className="icon-button" aria-label={t("Szukaj", "Search")}><Icon name="search" /></button>
  </form>;
}

function Navigation({ t, count, onNavigate }: { t: Translate; count: number; onNavigate?: () => void }) {
  const items = [
    ["/", t("Główna", "Home"), "home"], ["/library", t("Biblioteka", "Library"), "library"],
    ["/exercise", t("Ćwiczenia", "Exercises"), "exercises"],
    ["/exam", t("Test z zestawu", "Test from a set"), "exam"],
    ["/learn", t("Ucz się", "Learn"), "learn"],
    ["/flashcards", t("Fiszki i powtórki", "Flashcards and reviews"), "cards"],
    ["/progress", t("Postępy i cele", "Progress and goals"), "progress"],
    ["/games", t("Gry", "Games"), "games"],
    ["/rooms", t("Wspólna nauka", "Group study"), "group"],
    ["/offline", t("Nauka offline", "Offline study"), "download"],
    ["/documents", t("Dokumenty", "Documents"), "exam"],
    ["/assistant", t("Asystent", "Assistant"), "chat"], ["/studio", t("Pracownia", "Studio"), "studio"],
    ["/notifications", t("Powiadomienia", "Notifications"), "bell"], ["/settings", t("Ustawienia", "Settings"), "settings"],
  ] as const;
  return <nav aria-label={t("Główna nawigacja", "Main navigation")}>
    {items.filter(([to]) => location.protocol !== "http:" ||
      !["/rooms", "/offline", "/documents", "/assistant", "/studio"].includes(to)).map(([to, label, icon]) => <NavLink key={to} to={to} end={to === "/"} aria-label={label} onClick={onNavigate}>
      <Icon name={icon} /><span>{label}</span>{icon === "bell" && count > 0 && <strong aria-hidden="true">{count}</strong>}
    </NavLink>)}
  </nav>;
}

function MaterialList({ items, t, backTo }: { items: Material[]; t: Translate; backTo?: string }) {
  return <ul className="sets">{items.map(item => <li key={item.id}>
    <Link className="set-link" id={"set-" + item.id} to={(item.kind === "document" ? "/documents/" : "/material/") + item.id} state={{ backTo }}>
      <span className="set-icon"><Icon name={item.kind === "document" ? "exam" : "cards"} /></span>
      <span><strong>{item.title}</strong><small>{item.kind === "document" ? t("Dokument", "Document") :
        item.card_count + " " + t("fiszek", "cards")}</small></span>
      <span className="set-arrow"><Icon name="arrow" /></span>
    </Link>
  </li>)}</ul>;
}

function LibraryPage({ home, t, onCreate }: { home?: boolean; t: Translate; onCreate?: () => void }) {
  const [params, setParams] = useSearchParams();
  const current = useLocation();
  const sets = useQuery({ queryKey: ["library"], queryFn: () => api<Material[]>("library") });
  const normalize = (text: string) => text.toLowerCase().replaceAll("ł", "l").normalize("NFD").replace(/\p{M}/gu, "");
  const filter = home ? "" : (params.get("q") ?? "").trim();
  const items = (sets.data ?? []).filter(item => normalize(item.title).includes(normalize(filter)));
  return <>
    {home ? <header className="home-hero">
      <div>
        <h1 id="page-title" tabIndex={-1}>{t("Twoja nauka", "Your study space")}</h1>
        <Link to="/library" className="hero-link">{t("Otwórz bibliotekę", "Open library")}<Icon name="arrow" /></Link>
      </div>
      <div className="hero-art" aria-hidden="true">
        <div className="hero-sheet hero-sheet-back" />
        <div className="hero-sheet hero-sheet-middle" />
        <div className="hero-sheet hero-sheet-front"><Icon name="cards" /><i /><i /></div>
      </div>
    </header> : <h1 id="page-title" tabIndex={-1}>{t("Biblioteka", "Library")}</h1>}
    {sets.isPending ? <Status t={t} /> : sets.isError ? <Status t={t} error retry={() => void sets.refetch()} /> :
      items.length ? <>
        {home && <h2>{t("Ostatnie zestawy", "Recent sets")}</h2>}
        {!home && filter && <p>{t("Wyniki dla", "Results for")} „{filter}” <button className="subtle" onClick={() => setParams({})}>{t("Wyczyść", "Clear")}</button></p>}
        <MaterialList items={home ? items.slice(0, 5) : items} t={t} backTo={current.pathname + current.search} />
      </> : <section className="panel empty"><div className="set-icon"><Icon name="cards" /></div>
        <h2>{filter ? t("Brak wyników", "No results") : t("Nie masz jeszcze zestawów", "Your library is empty")}</h2>
        {filter ? <button onClick={() => setParams({})}>{t("Wyczyść wyszukiwanie", "Clear search")}</button>
          : onCreate ? <button className="primary" onClick={onCreate}>{t("Utwórz zestaw", "Create a set")}</button>
          : <p>{t("Poproś właściciela o dodanie zestawu.", "Ask the owner to add a set.")}</p>}
      </section>}
  </>;
}

function MaterialPage({ t, settings, offline }: { t: Translate; settings: Settings; offline: boolean }) {
  const { id } = useParams();
  const { state, hash } = useLocation();
  const detail = useQuery({ queryKey: ["library", id], queryFn: () => api<CatalogSet>("catalog/set/" + id) });
  useEffect(() => {
    if (!detail.data || !hash) return;
    const frame = requestAnimationFrame(() => {
      const target = document.getElementById(hash.slice(1));
      target?.scrollIntoView({ block: "center" });
      target?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [detail.data, hash]);
  if (detail.data?.kind === "document" && !detail.data.trashed_at) return <Navigate to={"/documents/" + id + hash} replace />;
  return <>
    <Link to={typeof state?.backTo === "string" ? state.backTo : "/library"}
      state={{ focus: "set-" + id }}>{t("← Wróć do zestawów", "← Back to sets")}</Link>
    {detail.isPending ? <Status t={t} /> : detail.isError ?
      <><h1 id="page-title" tabIndex={-1}>{t("Zestaw", "Set")}</h1><Status t={t} error retry={() => void detail.refetch()} /></> :
      <><SetContent key={id} set={detail.data.trashed_at ? { ...detail.data, cards: [] } : detail.data} t={t} settings={settings} />
        <SetTools key={id} set={detail.data} settings={settings} t={t} offline={offline} /></>}
  </>;
}

function StudyPage({ t, settings }: { t: Translate; settings: Settings }) {
  const { id } = useParams();
  const study = useQuery({ queryKey: ["study", id], queryFn: () => api<Pick<SetDetail, "id" | "cards">>("catalog/study/" + id) });
  return <><div className="form-actions"><Link to="/library">{t("← Wróć do biblioteki", "← Back to library")}</Link>
    <Link to={"/flashcards?origin=" + encodeURIComponent(id ?? "")}>{t("Sortuj lub powtarzaj te fiszki", "Sort or review these cards")}</Link></div>
    {study.data ? <SetContent key={id} set={{ ...study.data, title: t("Sesja fiszek", "Flashcard session"), description: "" }} t={t} settings={settings} />
      : <Status t={t} error={study.isError} retry={study.isError ? () => void study.refetch() : undefined} />}</>;
}

function SetContent({ set, t, settings }: { set: SetDetail; t: Translate; settings: Settings }) {
  const { hash, pathname } = useLocation();
  const wanted = hash.startsWith("#card-") ? hash.slice(6) : "";
  const [index, setIndex] = useState(() => Math.max(0, set.cards.findIndex(item => item.id === wanted)));
  const [flipped, setFlipped] = useState(false);
  const card = set.cards[index];
  const side = flipped ? "front" : "back";
  const media = card?.options?.media?.[side];
  function go(step: number) {
    setIndex(value => Math.min(set.cards.length - 1, Math.max(0, value + step)));
    setFlipped(false);
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{set.title}</h1>
    {pathname.startsWith("/material/") && <div className="form-actions">
      <Link to={"/assistant?source=" + set.id}>{t("Zapytaj o zestaw", "Ask about the set")}</Link>
      {settings.role === "edit" && <Link to={"/studio?source=" + set.id}>{t("Utwórz z zestawu", "Create from the set")}</Link>}
    </div>}
    {set.description && <p>{set.description}</p>}
    {card ? <section className="flashcards" aria-label={t("Przegląd fiszek", "Card preview")}>
      <button className="flashcard" data-side={side} onClick={() => setFlipped(!flipped)} onKeyDown={event => {
        if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
          event.preventDefault();
          go(event.key === "ArrowRight" ? 1 : -1);
        }
      }} aria-describedby="flip-hint"><span aria-live="polite"><span className="card-face" key={card.id + side}><Rich text={card[side]} /></span></span></button>
      <p className="muted" id="flip-hint">{t("Kliknij kartę lub naciśnij spację, aby ją odwrócić.", "Click the card or press Space to flip it.")}</p>
      <div className="card-controls">
        <button disabled={index === 0} onClick={() => go(-1)}>{t("Poprzednia", "Previous")}</button>
        <span aria-live="polite">{index + 1} / {set.cards.length}</span>
        <button disabled={index === set.cards.length - 1} onClick={() => go(1)}>{t("Następna", "Next")}</button>
      </div>
      {media?.image && <Picture key={card.id + side} media={media} t={t} />}
      <CardAudio key={card.id + side} card={card} side={side} t={t} settings={settings} defaultLanguage={set.default_language} />
      {media?.regions?.length ? <DiagramPractice key={card.id + side} media={media} t={t} /> : null}
      {card.options?.hint && !flipped && <details><summary>{t("Podpowiedź", "Hint")}</summary><Rich text={card.options.hint} /></details>}
      {card.options?.explanation && flipped && <details><summary>{t("Wyjaśnienie", "Explanation")}</summary><Rich text={card.options.explanation} /></details>}
    </section> : <p>{t("Zestaw jest pusty.", "This set has no cards.")}</p>}
  </>;
}

function Notifications({ list, t, settings, offline }: {
  list: ReturnType<typeof useNotices>; t: Translate; settings: Settings; offline: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function mark(items: string[]) {
    setBusy(true);
    setError(false);
    try {
      await api("notifications/read", { ...envelope(settings), ids: items });
      await list.refetch();
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  const unread = list.data?.filter(item => !item.read).map(item => item.id) ?? [];
  const effective = { ...settings.global, ...settings.local };
  return <>
    <div className="title-row"><h1 id="page-title" tabIndex={-1}>{t("Powiadomienia", "Notifications")}</h1>
      {!!unread.length && <button disabled={busy || offline} onClick={() => void mark(unread)}>{t("Oznacz jako przeczytane", "Mark as read")}</button>}</div>
    {error && <p role="alert">{t("Nie udało się zmienić stanu powiadomień.", "Could not update notifications.")}</p>}
    {list.isPending ? <Status t={t} /> : list.isError ? <Status t={t} error retry={() => void list.refetch()} /> :
      list.data?.length ? <ul className="notices">{list.data.map(item => <li className="panel" key={item.id}>
        <strong>{item.kind === "demo_created" ? t("Dodano przykładowy zestaw", "Sample set added") :
          item.kind === "study_reminder" ? t("Zaplanowana nauka", "Scheduled study") : t("Utworzono kopię biblioteki", "Library backup created")}</strong>
        {item.kind === "study_reminder" && <Link to="/progress?tab=plan">{item.title || t("Otwórz plan nauki", "Open study plan")}</Link>}
        <span className="muted">{item.read ? t("Przeczytane", "Read") : t("Nowe", "Unread")}</span>
        {!effective.hide_time && <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString(effective.language)}</time>}
      </li>)}</ul> : <section className="panel"><p>{t("Brak powiadomień.", "No notifications.")}</p></section>}
  </>;
}

function useNotices(enabled: boolean) {
  return useQuery({ queryKey: ["notifications"], queryFn: () => api<Notice[]>("notifications"), enabled });
}

function App() {
  const settings = useQuery({ queryKey: ["preferences"], queryFn: () => api<Settings>("preferences") });
  const preferences = settings.data && { ...settings.data.global, ...settings.data.local };
  const t = translate(preferences?.language ?? "pl");
  const notices = useNotices(!!settings.data);
  const unread = notices.data?.filter(item => !item.read).length ?? 0;
  const connection = useConnection();
  const offline = connection === "offline";
  const location = useLocation();
  useStudyActivity(location.pathname, !!settings.data && !offline);
  const navigate = useNavigate();
  const query = useQueryClient();
  const menu = useRef<HTMLDialogElement>(null);
  const create = useRef<HTMLDialogElement>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState(false);
  const savedScroll = useRef(new Map<string, number>());
  const [pageReady, setPageReady] = useState(false);

  useEffect(() => {
    if (!preferences) return;
    const root = document.documentElement;
    root.lang = preferences.language;
    root.dataset.theme = preferences.theme;
    root.dataset.contrast = String(preferences.high_contrast);
    root.dataset.motion = String(preferences.reduce_motion);
    root.style.fontSize = preferences.text_size + "%";
    root.style.setProperty("--tracking", preferences.letter_spacing / 100 + "em");
    root.style.setProperty("--leading", String(preferences.line_spacing / 100));
  }, [preferences]);

  useEffect(() => {
    if (!settings.data) return;
    setPageReady(true);
  }, [settings.data]);
  useEffect(() => {
    if (!pageReady) return;
    const withFocus = typeof location.state?.focus === "string" ? location.state.focus : "page-title";
    const target = () => document.getElementById(withFocus) ?? document.getElementById("page-title");
    const focus = () => { target()?.focus({ preventScroll: true }); };
    const observer = new MutationObserver(() => {
      if (target()) { focus(); observer.disconnect(); }
    });
    if (target()) focus();
    else observer.observe(document.querySelector("main") ?? document.body, { childList: true, subtree: true });
    const key = location.pathname + location.search;
    window.scrollTo(0, savedScroll.current.get(key) ?? 0);
    const save = () => savedScroll.current.set(key, window.scrollY);
    window.addEventListener("scroll", save, { passive: true });
    return () => { observer.disconnect(); window.removeEventListener("scroll", save); };
  }, [location.pathname, location.search, location.state, pageReady]);

  async function addDemo() {
    if (!settings.data) return;
    setCreating(true);
    setCreateError(false);
    try {
      const result = await api<{ id: string }>("demo", envelope(settings.data));
      void query.invalidateQueries({ queryKey: ["library"] });
      void query.invalidateQueries({ queryKey: ["notifications"] });
      create.current?.close();
      navigate("/material/" + result.id);
    } catch { setCreateError(true); }
    finally { setCreating(false); }
  }
  async function createSet(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings.data) return;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    setCreating(true);
    setCreateError(false);
    try {
      const result = await api<{ id: string }>("catalog/create", { ...envelope(settings.data), ...data });
      void query.invalidateQueries({ queryKey: ["library"] });
      create.current?.close();
      navigate("/material/" + result.id);
    } catch { setCreateError(true); }
    finally { setCreating(false); }
  }
  const openCreate = () => { setCreateError(false); create.current?.showModal(); };
  const canCreate = settings.data?.role === "edit";
  const heading = (children: ReactNode) => <h1 id="page-title" tabIndex={-1}>{children}</h1>;

  return <>
    <a className="skip" href="#content">{t("Przejdź do treści", "Skip to content")}</a>
    <header className="top">
      <button className="icon-button menu-button" aria-label={t("Otwórz menu", "Open menu")} onClick={() => menu.current?.showModal()}><Icon name="menu" /></button>
      <Link to="/" className="brand"><Icon name="cards" /> LernBetter</Link>
      <div className="header-search"><Search t={t} /></div>
      {canCreate && <button className="primary create-button" aria-label={t("Utwórz", "Create")} onClick={openCreate}><Icon name="plus" /><span>{t("Utwórz", "Create")}</span></button>}
    </header>
    <aside className="rail"><Navigation t={t} count={unread} /></aside>
    <main id="content" className="workspace" tabIndex={-1}>
      {offline && <div className="connection-status" role="status">{t("Brak połączenia z serwerem. Ponawiam połączenie.", "Server disconnected. Reconnecting.")}</div>}
      {!settings.data ? <>{heading("LernBetter")}<Status t={t} error={settings.isError} retry={settings.isError ? () => void settings.refetch() : undefined} /></> :
        <Routes>
          <Route path="/" element={<LibraryPage home t={t} onCreate={canCreate ? openCreate : undefined} />} />
          <Route path="/library" element={<CatalogPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/material/:id" element={<MaterialPage t={t} settings={settings.data} offline={offline} />} />
          <Route path="/study/:id" element={<StudyPage t={t} settings={settings.data} />} />
          <Route path="/edit/:id" element={<EditorPage t={t} settings={settings.data} offline={offline} />} />
          <Route path="/print/:id" element={<PrintPage t={t} />} />
          <Route path="/exercise" element={<ExerciseSetup settings={settings.data} t={t} offline={offline} />} />
          <Route path="/exercise/:id" element={<ExerciseSession key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/exam" element={<ExamSetup key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/exam/:id" element={<ExamSession key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/learn" element={<LearningSetup key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/learn/:id" element={<LearningSession key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/flashcards" element={<FlashcardSetup settings={settings.data} t={t} offline={offline} />} />
          <Route path="/flashcards/:id" element={<FlashcardSession key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/settings" element={<SettingsPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/progress" element={<ProgressPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/games" element={<GamesSetup key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/games/:id" element={<GameSession key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/rooms" element={<RoomsHome settings={settings.data} t={t} offline={offline} />} />
          <Route path="/rooms/:code" element={<RoomHost settings={settings.data} t={t} offline={offline} />} />
          <Route path="/documents" element={<DocumentList settings={settings.data} t={t} offline={offline} />} />
          <Route path="/documents/:id" element={<DocumentViewer key={location.pathname + location.hash} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/assistant" element={<AssistantPage key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/studio" element={<StudioPage key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/studio/:id" element={<StudioItem key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/notifications" element={<Notifications settings={settings.data} list={notices} t={t} offline={offline} />} />
        </Routes>}
    </main>
    <dialog ref={menu} className="drawer" aria-label={t("Menu i wyszukiwanie", "Menu and search")}>
      <div className="title-row"><strong>LernBetter</strong><button onClick={() => menu.current?.close()}>{t("Zamknij", "Close")}</button></div>
      <Search t={t} onDone={() => menu.current?.close()} />
      <Navigation t={t} count={unread} onNavigate={() => menu.current?.close()} />
    </dialog>
    <dialog ref={create} aria-labelledby="create-title">
      <h2 id="create-title">{t("Utwórz zestaw", "Create a set")}</h2>
      {createError && <p role="alert">{t("Nie udało się dodać zestawu.", "Could not add the set.")}</p>}
      <form className="catalog-form" onSubmit={event => void createSet(event)}>
        <label>{t("Tytuł", "Title")}<input name="title" required maxLength={120} /></label>
        <label>{t("Opis", "Description")}<input name="description" maxLength={1000} /></label>
        <label>{t("Język", "Language")}<select name="language"><option value="">{t("Dowolny", "Any")}</option><option>pl</option><option>en</option></select></label>
        <button className="primary" disabled={creating || offline}>{t("Utwórz zestaw", "Create set")}</button>
      </form>
      <div className="form-actions"><button disabled={creating || offline} onClick={() => void addDemo()}>
        {creating ? t("Dodaję…", "Adding…") : t("Dodaj przykładowy zestaw", "Add sample set")}
      </button><button onClick={() => create.current?.close()}>{t("Zamknij", "Close")}</button></div>
    </dialog>
  </>;
}

const client = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 5000 } } });
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}><BrowserRouter><Routes>
    <Route path="/join" element={<GuestRoom t={translate("pl")} />} />
    <Route path="/join/:code" element={<GuestRoom t={translate("pl")} />} />
    <Route path="/group-view/:code" element={<GroupView t={translate("pl")} />} />
    <Route path="/offline" element={<OfflinePage t={translate("pl")} />} />
    <Route path="*" element={<App />} />
  </Routes></BrowserRouter></QueryClientProvider>,
);
