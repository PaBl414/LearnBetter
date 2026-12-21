import { useState, useRef, type FormEvent } from "react";
import { NavLink, useNavigate, useSearchParams, useLocation } from "react-router-dom";
import { hasFeature, type Capabilities, type Feature } from "./api";
import type { Translate } from "./i18n";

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
  pin: "M8 3h8l-1 6 3 3v2H6v-2l3-3-1-6z M12 14v7",
};
export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

export function Search({ t, onDone, capabilities }: { t: Translate; onDone?: () => void; capabilities?: Capabilities }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  const [term, setTerm] = useState("");
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState(-1);
  const field = useRef<HTMLInputElement>(null);
  const fold = (s: string) => s.toLowerCase().replaceAll("ł", "l").normalize("NFD").replace(/\p{M}/gu, "");
  const links = [
    ["/progress?tab=mistakes", t("Błędy", "Mistakes")], ["/exam", t("Sprawdzian · test", "Exam · test")],
    ["/settings", t("Miejsce na koncie · ustawienia", "Account storage · settings")],
    ["/flashcards", t("Fiszki i powtórki", "Flashcards and reviews")], ["/learn", t("Ucz się", "Learn")],
    ["/games", t("Gry", "Games")], ["/assistant", t("Asystent", "Assistant")],
    ["/documents", t("Dokumenty", "Documents")], ["/rooms", t("Wspólna nauka", "Group study")],
    ["/workshop", t("Warsztat fiszek", "Flashcard workshop")], ["/studio", t("Pracownia", "Studio")], ["/offline", t("Offline", "Offline")],
    ...(pathname.startsWith("/material/") ? [["/print/" + pathname.split("/")[2], t("Druk", "Print")]] : [])
  ].filter(([path, label]) => (!optionalPages[path] || hasFeature(capabilities, optionalPages[path])) &&
      term.trim() && fold(label).includes(fold(term.trim()))).slice(0, 5);
  function go(path: string) { setOpen(false); setChoice(-1); onDone?.(); navigate(path); }
  function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const term = String(new FormData(event.currentTarget).get("q") || "").trim();
    const query = term ? "?" + new URLSearchParams({ q: term }) : "";
    go(choice >= 0 && links[choice] ? links[choice][0] : "/library" + query);
  }
  return <form className="search" role="search" onSubmit={find} onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }}>
    <input ref={field} key={params.get("q")} name="q" type="search" maxLength={100}
      onFocus={event => { setOpen(true); setTerm(event.target.value); setChoice(-1); }}
      onChange={event => { setTerm(event.target.value); setOpen(true); setChoice(-1); }}
      onKeyDown={event => {
        if (event.key === "Escape") { setOpen(false); setChoice(-1); }
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault(); setOpen(true);
          setChoice(index => Math.max(-1, Math.min(links.length - 1, index + (event.key === "ArrowDown" ? 1 : -1))));
        }
      }}
      defaultValue={params.get("q") ?? ""} placeholder={t("Szukaj w zestawach", "Search sets")}
      aria-label={t("Szukaj w zestawach", "Search sets")} />
    <button className="icon-button" aria-label={t("Szukaj", "Search")}><Icon name="search" /></button>
    {open && !!links.length && <div className="search-suggestions panel">
      {links.map(([path, label], index) => <button key={path} type="button" aria-pressed={choice === index} onClick={() => go(path)}>{label}</button>)}
      <button type="button" onClick={() => go("/library?" + new URLSearchParams({q:term}))}>{t("Szukaj w bibliotece", "Search library")}</button>
    </div>}
  </form>;
}

export const optionalPages: Record<string, Feature> = {
  "/documents": "documents", "/assistant": "assistant", "/studio": "studio",
  "/rooms": "rooms", "/offline": "offline", "/workshop":"card_workshop",
};

export function activeSection(path:string): "today"|"library"|"study"|"more" {
  if(path==="/")return "today";
  if(/^\/(library|material|edit|print|study|workshop)(?:\/|$)/.test(path))return "library";
  if(/^\/(learn|flashcards|exercise|exam|games)(?:\/|$)/.test(path))return "study";
  return "more";
}
function activeModule(path:string) {
  if(activeSection(path)==="library")return "/library";
  return path==="/"?"/":"/"+path.split("/")[1];
}

export function Navigation({ t, count, capabilities, onNavigate, practiceOnly = false }: {
  t: Translate; count: number; capabilities?: Capabilities; onNavigate?: () => void; practiceOnly?: boolean;
}) {
  const {pathname}=useLocation();
  const module=activeModule(pathname);
  const items = [
    ["/", t("Dzisiaj", "Today"), "home"], ["/library", t("Biblioteka", "Library"), "library"],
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
    ["/workshop",t("Warsztat fiszek","Flashcard workshop"),"cards"], ["/notifications", t("Powiadomienia", "Notifications"), "bell"], ["/settings", t("Ustawienia", "Settings"), "settings"],
  ] as const;
  const groups = [
    [t("Moja nauka", "My study"), ["/", "/library", "/workshop", "/progress"]],
    [t("Ćwicz", "Practice"), ["/flashcards", "/learn", "/exercise", "/exam", "/games"]],
    [t("Narzędzia", "Tools"), ["/documents", "/assistant", "/studio", "/rooms", "/offline"]],
    [t("Konto", "Account"), ["/notifications", "/settings"]],
  ] as const;
  const available = items.filter(([to]) => !optionalPages[to] || hasFeature(capabilities, optionalPages[to]));
  return <nav aria-label={t("Główna nawigacja", "Main navigation")}>
    {groups.map(([heading, routes], index) => {
      if (practiceOnly && index !== 1) return null;
      const links = routes.flatMap(route => available.filter(([to]) => to === route));
      if (!links.length) return null;
      return <div key={heading} role="group" aria-label={heading} className="nav-group">
        <p>{heading}</p>
        {links.map(([to, label, icon]) => <NavLink key={to} to={to} end data-current-section={module===to} aria-label={label} onClick={onNavigate}>
          <Icon name={icon} /><span>{label}</span>{icon === "bell" && count > 0 && <strong aria-hidden="true">{count}</strong>}
        </NavLink>)}
      </div>;
    })}
  </nav>;
}
