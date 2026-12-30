import { lockVault } from "./offlineVault";
import { useViewMemory } from "./viewMemory";
import { QuickImport } from "./quickImport";
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { createBrowserRouter, createRoutesFromElements, RouterProvider, Link, NavLink, Route, Routes, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { api, canRetryCommand, envelope, errorMessage, HttpError, resetSession, sessionNotice, hasFeature, type Feature, type Settings, useConnection } from "./api";
import { failureText, portalLanguageKey, translate, type Translate } from "./i18n";
import { CatalogPage } from "./catalog";
import { useStudyActivity } from "./studyActivity";
import "@fontsource-variable/inter/wght.css";
import "./style.css";
import { ChunkBoundary } from "./chunkBoundary";
import { Modal, useModal, useVisibleEntry } from "./accessibility";
import { StandaloneFeature, UnavailableFeature } from "./featureAccess";
import { LibraryPage, MaterialPage, StudyPage } from "./materialPages";
import { activeSection, Icon, Navigation, optionalPages, Search } from "./navigation";
import { Notifications, useNotices } from "./notifications";
import { Status } from "./pageStatus";

const SettingsPage = lazy(() => import("./settings").then(module => ({ default: module.SettingsPage })));
const EditorPage = lazy(() => import("./editorPage").then(module => ({ default: module.EditorPage })));
const PrintPage = lazy(() => import("./printPage").then(module => ({ default: module.PrintPage })));
const ExerciseSession = lazy(() => import("./exercises").then(module => ({ default: module.ExerciseSession })));
const ExerciseSetup = lazy(() => import("./exercises").then(module => ({ default: module.ExerciseSetup })));
const ExamSession = lazy(() => import("./exams").then(module => ({ default: module.ExamSession })));
const ExamSetup = lazy(() => import("./exams").then(module => ({ default: module.ExamSetup })));
const LearningSession = lazy(() => import("./learning").then(module => ({ default: module.LearningSession })));
const LearningSetup = lazy(() => import("./learning").then(module => ({ default: module.LearningSetup })));
const FlashcardSession = lazy(() => import("./flashcards").then(module => ({ default: module.FlashcardSession })));
const FlashcardSetup = lazy(() => import("./flashcards").then(module => ({ default: module.FlashcardSetup })));
const ProgressPage = lazy(() => import("./progress").then(module => ({ default: module.ProgressPage })));
const RecallSetup = lazy(() => import("./imageRecall/RecallSetup"));
const RecallPlayer = lazy(() => import("./imageRecall/RecallPlayer"));
const ContrastPage = lazy(() => import("./contrast/ContrastPage"));
const GameSession = lazy(() => import("./games").then(module => ({ default: module.GameSession })));
const GamesSetup = lazy(() => import("./games").then(module => ({ default: module.GamesSetup })));
const DocumentList = lazy(() => import("./documents").then(module => ({ default: module.DocumentList })));
const DocumentViewer = lazy(() => import("./documents").then(module => ({ default: module.DocumentViewer })));
const AssistantPage = lazy(() => import("./assistant").then(module => ({ default: module.AssistantPage })));
const StudioItem = lazy(() => import("./studio").then(module => ({ default: module.StudioItem })));
const WorkshopPage = lazy(() => import("./workshop/WorkshopPage").then(module => ({ default: module.WorkshopPage })));
const StudioPage = lazy(() => import("./studio").then(module => ({ default: module.StudioPage })));
const GroupView = lazy(() => import("./rooms").then(module => ({ default: module.GroupView })));
const GuestRoom = lazy(() => import("./rooms").then(module => ({ default: module.GuestRoom })));
const RoomHost = lazy(() => import("./rooms").then(module => ({ default: module.RoomHost })));
const RoomsHome = lazy(() => import("./rooms").then(module => ({ default: module.RoomsHome })));
const OfflinePage = lazy(() => import("./offline").then(module => ({ default: module.OfflinePage })));

function App() {
  const keyboardOpen=useVisibleEntry();
  const settings = useQuery({ queryKey: ["preferences"], queryFn: () => api<Settings>("preferences") });
  const preferences = settings.data && { ...settings.data.global, ...settings.data.local };
  const t = translate(preferences?.language ?? "pl");
  const notices = useNotices(!!settings.data);
  const unread = notices.data?.filter(item => !item.read).length ?? 0;
  const { state: connection, addressChange } = useConnection();
  const offline = connection === "offline";
  const location = useLocation();
  useStudyActivity(location.pathname, !!settings.data && !offline);
  const studySession = /^\/(?:learn|flashcards|exercise|exam|study)\/[a-f0-9-]{36}$/.test(location.pathname);
  const [focus, setFocus] = useState(false);
  const flashcardRoute = location.pathname.startsWith("/flashcards/");
  const focused = studySession && focus;
  useEffect(() => { setFocus(false); }, [location.pathname, settings.data?.installation_id]);
  useEffect(() => {
    document.documentElement.dataset.studyFocus = focused ? "true" : "false";
    return () => { delete document.documentElement.dataset.studyFocus; };
  }, [focused]);
  const navigate = useNavigate();
  const query = useQueryClient();
  const menu = useModal();
  const paste = useModal();
  const [menuMode, setMenuMode] = useState<"practice" | "all" | null>(null);
  const hideMobileNav = keyboardOpen || focused || /^\/games\/[a-f0-9-]{36}$/.test(location.pathname);
  const menuRef = menu.ref;
  useEffect(() => {
    const wide = matchMedia("(min-width: 768px)");
    const closeOnDesktop = () => {
      if (wide.matches && menuRef.current?.open) {
        menuRef.current.close();
        requestAnimationFrame(() => (document.querySelector<HTMLElement>(".rail [aria-current=page]") ??
          document.getElementById("page-title"))?.focus());
      }
    };
    wide.addEventListener("change", closeOnDesktop);
    return () => wide.removeEventListener("change", closeOnDesktop);
  }, [menuRef]);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k" ||
          (event.target instanceof Element && event.target.closest("input,textarea,select,[contenteditable=true]"))) return;
      event.preventDefault();
      const input = document.querySelector<HTMLInputElement>(".header-search input");
      if (input?.getClientRects().length) input.focus();
      else { setMenuMode("all"); menu.open(); requestAnimationFrame(() => menu.ref.current?.querySelector("input")?.focus()); }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  });
  function openMenu(mode: "practice" | "all") {
    setMenuMode(mode);
    menu.open();
  }
  const create = useModal();
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<unknown>();
  const createAttempt = useRef<{ key: string; command: ReturnType<typeof envelope> }>(undefined);
  const scrollSearch = /^\/(material|study)\//.test(location.pathname)
    ? (() => {
      const params = new URLSearchParams(location.search);
      params.delete("answer");
      return params.toString();
    })()
    : location.search;
  const viewRef = useRef<HTMLElement>(null);
  const previousView = useRef(location.pathname);
  const navigationType = useNavigationType();
  const section = activeSection(location.pathname);
  const [pageReady, setPageReady] = useState(false);

  useEffect(() => {
    if (!preferences) return;
    const root = document.documentElement;
    root.lang = preferences.language;
    try { sessionStorage.setItem(portalLanguageKey, preferences.language); } catch { /* Optional display preference. */ }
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
  useViewMemory({account:settings.data?.installation_id,path:location.pathname,search:scrollSearch,hash:location.hash,
    focus:typeof location.state?.focus==="string"?location.state.focus:undefined,ready:pageReady&&!!settings.data});
  useLayoutEffect(()=>{
    const changed=previousView.current!==location.pathname;previousView.current=location.pathname;
    const node=viewRef.current;
    if(!node||!changed||navigationType==="POP"||preferences?.reduce_motion||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
    delete node.dataset.viewEnter;
    // Force only the animation style, not layout/data remount, for rapid route changes.
    void node.offsetWidth;node.dataset.viewEnter="true";
    const timer=window.setTimeout(()=>delete node.dataset.viewEnter,180);
    return()=>{window.clearTimeout(timer);delete node.dataset.viewEnter;};
  },[location.pathname,navigationType,preferences?.reduce_motion]);

  async function addSet(path: "demo" | "catalog/create", data: object) {
    if (!settings.data || creating) return;
    const key = JSON.stringify([path, data]);
    const command = createAttempt.current?.key === key ? createAttempt.current.command : envelope(settings.data);
    createAttempt.current = { key, command };
    setCreating(true);
    setCreateError(undefined);
    try {
      const result = await api<{ id: string }>(path, { ...command, ...data });
      createAttempt.current = undefined;
      void query.invalidateQueries({ queryKey: ["library"] });
      void query.invalidateQueries({ queryKey: ["notifications"] });
      create.close();
      navigate("/material/" + result.id);
    } catch (error) {
      if (!canRetryCommand(error)) createAttempt.current = undefined;
      setCreateError(error);
    }
    finally { setCreating(false); }
  }
  function createSet(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void addSet("catalog/create", Object.fromEntries(new FormData(event.currentTarget)));
  }
  const openCreate = () => { setCreateError(undefined); create.open(); };
  const canCreate = settings.data?.role === "edit";
  const heading = (children: ReactNode) => <h1 id="page-title" tabIndex={-1}>{children}</h1>;

  const feature: Feature | undefined = location.pathname.startsWith("/image-recall") ? "image_recall" :
    location.pathname.startsWith("/progress/contrast") ? "contrast_practice" :
    optionalPages["/" + location.pathname.split("/")[1]];

  return <>
    <a className="skip" href="#content">{t("Przejdź do treści", "Skip to content")}</a>
    <header className="top">
      <button hidden={!hideMobileNav} className="icon-button menu-button" aria-label={t("Otwórz menu", "Open menu")} onClick={() => openMenu("all")}><Icon name="menu" /></button>
      <Link to="/" className="brand"><Icon name="cards" /> LernBetter</Link>
      {studySession && !flashcardRoute && <button type="button" className="focus-toggle" aria-pressed={focused} onClick={() => setFocus(value => !value)}>
        {t("Tryb skupienia", "Focus mode")}</button>}
      <div className="header-search"><Search t={t} capabilities={settings.data?.capabilities} /></div>
      {canCreate && <button className="primary create-button" aria-label={t("Utwórz", "Create")} onClick={openCreate}><Icon name="plus" /><span>{t("Utwórz", "Create")}</span></button>}
    </header>
    <aside className="rail"><Navigation t={t} count={unread} capabilities={settings.data?.capabilities} /></aside>
    <main ref={viewRef} id="content" className={"workspace" + (!hideMobileNav ? " with-mobile-nav" : "")} tabIndex={-1}>
      {addressChange ? <div className="connection-status" role="status">
        {t("Adres serwera się zmienia. Zapisz pracę i przejdź pod nowy adres.", "The server address is changing. Save your work and open the new address.")}
        {" "}<a href={addressChange}>{addressChange}</a>
      </div> : offline && <div className="connection-status" role="status">{failureText("lan_unreachable", t)}
        {" "}{t("Ponawiam połączenie.", "Reconnecting.")}</div>}
      {!settings.data ? <>{heading("LernBetter")}<Status t={t} error={settings.error} retry={settings.isError ? () => void settings.refetch() : undefined} /></> :
        feature && !hasFeature(settings.data.capabilities, feature) ?
          <UnavailableFeature t={t} capabilities={settings.data.capabilities} feature={feature} /> :
        <ChunkBoundary key={location.pathname} t={t}><Suspense fallback={<Status t={t} />}>
        <Routes>
          <Route path="/" element={<LibraryPage home t={t} settings={settings.data} offline={offline}
            onCreate={canCreate ? openCreate : undefined} onImport={canCreate && !offline ? paste.open : undefined} />} />
          <Route path="/library" element={<CatalogPage settings={settings.data} t={t} offline={offline} onImport={canCreate && !offline ? paste.open : undefined} />} />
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
          <Route path="/flashcards/:id" element={<FlashcardSession key={location.pathname} settings={settings.data} t={t} offline={offline} focused={focused} setFocused={setFocus} />} />
          <Route path="/settings" element={<SettingsPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/progress" element={<ProgressPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/image-recall" element={<RecallSetup key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/image-recall/:id" element={<RecallPlayer key={location.pathname} id={location.pathname.split("/")[2]}
            settings={settings.data} t={t} offline={offline} />} />
          <Route path="/progress/contrast" element={<ContrastPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/games" element={<GamesSetup key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/games/:id" element={<GameSession key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/rooms" element={<RoomsHome settings={settings.data} t={t} offline={offline} />} />
          <Route path="/rooms/:code" element={<RoomHost settings={settings.data} t={t} offline={offline} />} />
          <Route path="/documents" element={<DocumentList settings={settings.data} t={t} offline={offline} />} />
          <Route path="/documents/:id" element={<DocumentViewer key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/assistant" element={<AssistantPage key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/workshop" element={<WorkshopPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/workshop/:id" element={<WorkshopPage settings={settings.data} t={t} offline={offline} />} />
          <Route path="/studio" element={<StudioPage key={location.search} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/studio/:id" element={<StudioItem key={location.pathname} settings={settings.data} t={t} offline={offline} />} />
          <Route path="/notifications" element={<Notifications settings={settings.data} list={notices} t={t} offline={offline} />} />
        </Routes></Suspense></ChunkBoundary>}
    </main>
    {!hideMobileNav && <nav className="mobile-nav" aria-label={t("Skróty nawigacji", "Navigation shortcuts")}>
      <NavLink to="/" end data-current-section={section==="today"}><Icon name="home" />{t("Dzisiaj", "Today")}</NavLink>
      <NavLink to="/library" end data-current-section={section==="library"}><Icon name="library" />{t("Biblioteka", "Library")}</NavLink>
      <button type="button" data-current-section={section==="study"} aria-expanded={menuMode === "practice"} onClick={() => openMenu("practice")}><Icon name="learn" />{t("Nauka", "Study")}</button>
      <button type="button" data-current-section={section==="more"} aria-expanded={menuMode === "all"} onClick={() => openMenu("all")}><Icon name="menu" />{t("Więcej", "More")}</button>
    </nav>}
    {canCreate && settings.data && <QuickImport modal={paste} settings={settings.data} offline={offline} t={t} />}
    <Modal modal={menu} onClose={() => setMenuMode(null)} className={"drawer"+(menuMode==="practice"?" practice-sheet":"")} aria-label={menuMode==="practice"?t("Tryby nauki","Study modes"):t("Menu i wyszukiwanie", "Menu and search")}>
      <div className="title-row"><strong>{menuMode==="practice"?t("Nauka","Study"):"LernBetter"}</strong><button data-dialog-focus onClick={() => menu.close()}>{t("Zamknij", "Close")}</button></div>
      {menuMode !== "practice" && <Search t={t} capabilities={settings.data?.capabilities} onDone={() => menu.close()} />}
      <Navigation t={t} count={unread} capabilities={settings.data?.capabilities} onNavigate={() => menu.close()} practiceOnly={menuMode === "practice"} />
    </Modal>
    <Modal modal={create} aria-labelledby="create-title">
      <h2 id="create-title">{t("Utwórz zestaw", "Create a set")}</h2>
      {settings.data && hasFeature(settings.data.capabilities,"card_workshop") && <Link to="/workshop" onClick={()=>create.close()}>{t("Z notatek – warsztat fiszek","From notes – flashcard workshop")}</Link>}
      {createError != null && <p role="alert">{errorMessage(createError, t, true) ?? t("Nie udało się dodać zestawu.", "Could not add the set.")}</p>}
      <form className="catalog-form" onSubmit={event => void createSet(event)}>
        <label>{t("Tytuł", "Title")}<input name="title" data-dialog-focus required maxLength={120} /></label>
        <label>{t("Opis", "Description")}<input name="description" maxLength={1000} /></label>
        <label>{t("Język", "Language")}<select name="language"><option value="">{t("Dowolny", "Any")}</option><option>pl</option><option>en</option></select></label>
        <button className="primary" disabled={creating || offline}>{t("Utwórz zestaw", "Create set")}</button>
      </form>
      <div className="form-actions"><button disabled={creating || offline} onClick={() => void addSet("demo", {})}>
        {creating ? t("Dodaję…", "Adding…") : t("Dodaj przykładowy zestaw", "Add sample set")}
      </button><button onClick={() => create.close()}>{t("Zamknij", "Close")}</button></div>
    </Modal>
  </>;
}

const client = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 5000 } } });
const router = createBrowserRouter(createRoutesFromElements(<>

    <Route path="/join" element={<StandaloneFeature feature="rooms"><GuestRoom t={translate("pl")} /></StandaloneFeature>} />
    <Route path="/join/:code" element={<StandaloneFeature feature="rooms"><GuestRoom t={translate("pl")} /></StandaloneFeature>} />
    <Route path="/group-view/:code" element={<StandaloneFeature feature="rooms"><GroupView t={translate("pl")} /></StandaloneFeature>} />
    <Route path="/offline" element={<StandaloneFeature feature="offline"><OfflinePage t={translate("pl")} /></StandaloneFeature>} />
    <Route path="*" element={<App />} />
</>));
const root = createRoot(document.getElementById("root")!);
window.addEventListener(sessionNotice, () => {
  lockVault();
  void client.cancelQueries();
  client.clear();
  document.getElementById("root")!.hidden = true;
  root.unmount();
}, { once: true });
const checkHost=document.getElementById("root")!;
let checking:Promise<void>|undefined;
let verificationNotice:HTMLElement|undefined;
function verifySession(){
  if(!client.getQueryData<Settings>(["preferences"])?.session_context)return;
  if(checking)return;
  checkHost.hidden=true;
  verificationNotice?.remove();
  const notice=document.createElement("p");verificationNotice=notice;
  notice.setAttribute("role","status");notice.textContent=translate(document.documentElement.lang==="en"?"en":"pl")("Sprawdzam sesję…","Checking session…");
  checkHost.after(notice);
  checking=api<Settings>("preferences").then(()=>{checkHost.hidden=false;notice.remove();}).catch(error=>{
    if(error instanceof HttpError&&error.status===401){notice.remove();return;}
    notice.textContent=translate(document.documentElement.lang==="en"?"en":"pl")("Nie można sprawdzić sesji. Odśwież po połączeniu z serwerem.","Cannot verify session. Reload once connected.");
    const retry=document.createElement("button");retry.textContent=translate(document.documentElement.lang==="en"?"en":"pl")("Ponów","Retry");
    retry.onclick=()=>{notice.remove();verifySession();};notice.append(retry);
  }).finally(()=>{checking=undefined;});
}
window.addEventListener("storage", event => {if(event.key===sessionNotice)verifySession();});
window.addEventListener("lernbetter-verify-session",verifySession);
window.addEventListener("pagehide",()=>{if(client.getQueryData<Settings>(["preferences"])?.session_context)checkHost.hidden=true;});
window.addEventListener("pageshow",event=>{if(event.persisted)verifySession();});
document.addEventListener("visibilitychange",()=>{if(!document.hidden)verifySession();});
root.render(<QueryClientProvider client={client}><RouterProvider router={router} /></QueryClientProvider>);
