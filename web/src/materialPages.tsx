import { useCardSwipe } from "./accessibility";
import { SetCover } from "./setCover";
import { answerSide, visibleSide } from "./flashcardDirection";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useNavigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { api, hasFeature, type Material, type SetDetail, type Settings } from "./api";
import { CardAudio, DiagramPractice, Picture, Rich, CardFace, SwipeHint, type CardMotion } from "./cardMedia";
import { SetWorkspace } from "./setView/SetWorkspace";
import { ReturnToSet } from "./setView/ReturnToSet";
import type { SetOverview } from "./setView/types";
import type { Translate } from "./i18n";
import { Icon } from "./navigation";
import { Status, RefreshIndicator } from "./pageStatus";
import { TodayStudy } from "./studyCoach";

function MaterialList({ items, t, backTo }: { items: (Material & {last_studied_at?: string | null})[]; t: Translate; backTo?: string }) {
  return <ul className="sets" data-material-list="ready">{items.map(item => <li key={item.id}>
    <Link className="set-link" id={"set-" + item.id} to={(item.kind === "document" ? "/documents/" : "/material/") + item.id} state={{ backTo }}>
      <SetCover id={item.id} kind={item.kind}/>
      <span><strong>{item.title}</strong><small>{item.kind === "document" ? t("Dokument", "Document") :
        item.card_count + " " + t("fiszek", "cards")}</small>{item.last_studied_at === null && <small>{t("Ostatnio edytowany", "Recently edited")}</small>}</span>
      <span className="set-arrow"><Icon name="arrow" /></span>
    </Link>
  </li>)}</ul>;
}

export function LibraryPage({ home, t, onCreate, onImport, settings, offline }: {
  home?: boolean; t: Translate; onCreate?: () => void; onImport?: () => void; settings: Settings; offline: boolean;
}) {
  const [params, setParams] = useSearchParams();
  const current = useLocation();
  const sets = useQuery({ queryKey: home ? ["library", "recent"] : ["library"], queryFn: () => api<(Material & {last_studied_at?: string | null})[]>(home ? "library/recent" : "library") });
  const normalize = (text: string) => text.toLowerCase().replaceAll("ł", "l").normalize("NFD").replace(/\p{M}/gu, "");
  const filter = home ? "" : (params.get("q") ?? "").trim();
  const items = (sets.data ?? []).filter(item => normalize(item.title).includes(normalize(filter)));
  return <>
    {home ? <TodayStudy t={t} onCreate={onCreate} onImport={onImport} settings={settings} offline={offline}/> : <h1 id="page-title" tabIndex={-1}>{t("Biblioteka", "Library")}</h1>}
    <RefreshIndicator t={t} active={sets.isFetching&&!sets.isPending}/>{sets.isPending ? <Status t={t} variant="list" /> : sets.isError ? <Status t={t} error retry={() => void sets.refetch()} /> :
      items.length ? <>
        {home && <h2>{t("Ostatnie zestawy", "Recent sets")}</h2>}
        {!home && filter && <p>{t("Wyniki dla", "Results for")} „{filter}” <button className="subtle" onClick={() => setParams({})}>{t("Wyczyść", "Clear")}</button></p>}
        <MaterialList items={home ? items.slice(0, 5) : items} t={t} backTo={current.pathname + current.search} />
      </> : home ? <span data-material-list="ready" hidden/> : <section className="panel empty" data-material-list="ready"><div className="set-icon"><Icon name="cards" /></div>
        <h2>{filter ? t("Brak wyników", "No results") : t("Nie masz jeszcze zestawów", "Your library is empty")}</h2>
        {filter ? <button onClick={() => setParams({})}>{t("Wyczyść wyszukiwanie", "Clear search")}</button>
          : onCreate ? <button className="primary" onClick={onCreate}>{t("Utwórz zestaw", "Create a set")}</button>
          : <p>{t("Poproś właściciela o dodanie zestawu.", "Ask the owner to add a set.")}</p>}
      </section>}
  </>;
}

export function MaterialPage({ t, settings, offline }: { t: Translate; settings: Settings; offline: boolean }) {
  const { id } = useParams();
  const { state, hash } = useLocation();
  const overview = useQuery({ queryKey: ["library","set-overview",id], enabled:!!id,
    queryFn: ({signal}) => api<SetOverview>("catalog/set/" + id + "/overview",undefined,undefined,signal) });
  if (overview.data?.kind === "document" && !overview.data.trashed_at) return <Navigate to={"/documents/" + id + hash} replace />;
  return <>
    <Link to={typeof state?.backTo === "string" ? state.backTo : "/library"}
      state={{ focus: "set-" + id }}>{t("← Wróć do zestawów", "← Back to sets")}</Link>
    {!overview.data ? (overview.isPending ? <Status t={t} variant="card" /> :
      <><h1 id="page-title" tabIndex={-1}>{t("Zestaw", "Set")}</h1><Status t={t} error={overview.error} retry={() => void overview.refetch()} /></>) :
      <SetWorkspace key={(settings.session_context??settings.installation_id)+":"+id} set={overview.data} settings={settings} t={t} offline={offline} reloadOverview={()=>overview.refetch()}/>}
  </>;
}

export function StudyPage({ t, settings }: { t: Translate; settings: Settings }) {
  const { id } = useParams();
  const [params] = useSearchParams();
  const study = useQuery({ queryKey: ["study", id], queryFn: () => api<Pick<SetDetail, "id" | "cards">>("catalog/study/" + id) });
  return <><div className="form-actions"><ReturnToSet settings={settings} t={t}/><Link to="/library">{t("← Wróć do biblioteki", "← Back to library")}</Link>
    <Link to={"/flashcards?origin=" + encodeURIComponent(id ?? "") + "&answer=" + answerSide(params.get("answer"))}>{t("Sortuj lub powtarzaj te fiszki", "Sort or review these cards")}</Link></div>
    {study.data ? <SetContent key={id} set={{ ...study.data, title: t("Sesja fiszek", "Flashcard session"), description: "" }} t={t} settings={settings} />
      : <Status t={t} error={study.isError} retry={study.isError ? () => void study.refetch() : undefined} />}</>;
}

function SetContent({ set, t, settings, trashed = false }: { set: SetDetail; t: Translate; settings: Settings; trashed?: boolean }) {
  const { hash, pathname, search, state } = useLocation();
  const navigate = useNavigate();
  const answer = answerSide(new URLSearchParams(search).get("answer"));
  const wanted = hash.startsWith("#card-") ? hash.slice(6) : "";
  const [index, setIndex] = useState(() => Math.max(0, set.cards.findIndex(item => item.id === wanted)));
  const [flipped, setFlipped] = useState(false);
  const [motion, setMotion] = useState<CardMotion>();
  const card = set.cards[index];
  const side = visibleSide(answer, flipped);
  useEffect(() => setFlipped(false), [answer]);
  function changeDirection(value: string) {
    const params = new URLSearchParams(search);
    params.set("answer", value);
    setFlipped(false);
    navigate({ pathname, search: params.toString(), hash }, { replace: true, state, preventScrollReset: true });
  }
  const media = card?.options?.media?.[side];
  const [boundary,setBoundary]=useState("");
  const {consumeClick,...swipe}=useCardSwipe(Boolean(card),step=>{if(index+step<0 || index+step>=set.cards.length)setBoundary(step>0?t("Ostatnia fiszka.","Last card."):t("Pierwsza fiszka.","First card."));else {setBoundary("");go(step);}});
  function go(step: number) {
    const next = Math.min(set.cards.length - 1, Math.max(0, index + step));
    if (next === index) return;
    setMotion({ kind: step > 0 ? "next" : "previous", target: set.cards[next].id + visibleSide(answer, false) });
    setIndex(next);
    setFlipped(false);
  }
  return <>
    <div className="material-heading">{pathname.startsWith("/material/")&&<SetCover id={set.id} kind={set.kind}/>}<h1 id="page-title" tabIndex={-1}>{set.title}</h1></div>
    {pathname.startsWith("/material/") && !trashed && <div className="form-actions">
      {card && <><Link to={"/learn?tab=lesson&set="+set.id+"&direction="+answer}>{t("Ułóż lekcję","Plan a lesson")}</Link><Link className="primary" to={"/learn?set=" + set.id + "&direction=" + answer}>{t("Ucz się", "Learn")}</Link>
      <Link to={"/flashcards?set=" + set.id + "&answer=" + answer}>{t("Fiszki", "Flashcards")}</Link></>}
      {settings.role === "edit" && <Link to={"/edit/" + set.id}>{t("Edytuj zestaw", "Edit set")}</Link>}
    </div>}
    {set.description && <p>{set.description}</p>}
    {card ? <section className="flashcards" aria-label={t("Przegląd fiszek", "Card preview")}>
      <label>{t("Kierunek", "Direction")} <select value={answer} onChange={event => changeDirection(event.target.value)}>
        <option value="front">{t("Definicja → pojęcie", "Definition → term")}</option>
        <option value="back">{t("Pojęcie → definicja", "Term → definition")}</option>
      </select></label>
      <button className="flashcard" data-browse-swipe {...swipe} data-side={side} onClick={event => { if(consumeClick(event.detail))return; setBoundary(""); setMotion({ kind: "flip", target: card.id + visibleSide(answer, !flipped) }); setFlipped(!flipped); }} onKeyDown={event => {
        if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
          event.preventDefault();
          go(event.key === "ArrowRight" ? 1 : -1);
        }
      }} aria-describedby="flip-hint"><CardFace text={card[side]} identity={card.id + side} motion={motion} /></button>
      <p className="muted" id="flip-hint">{t("Kliknij kartę lub naciśnij spację, aby ją odwrócić.", "Click the card or press Space to flip it.")}</p>
      <span role="status">{boundary}</span><SwipeHint t={t}/>
      <div className="card-controls">
        <button disabled={index === 0} onClick={() => go(-1)}>{t("Poprzednia", "Previous")}</button>
        <span aria-live="polite">{index + 1} / {set.cards.length}</span>
        <button disabled={index === set.cards.length - 1} onClick={() => go(1)}>{t("Następna", "Next")}</button>
      </div>
      {media?.image && <Picture key={card.id + side} media={media} t={t} />}
      {hasFeature(settings.capabilities, "documents") && card.origins?.map((origin, position) => origin.missing ? <span key={position}>{t("Brak pierwotnego fragmentu dokumentu","Original document fragment missing")}</span> :
        <Link key={position} to={"/documents/" + origin.document + (origin.start === null ? "" :
          "?start=" + origin.start + "&end=" + origin.end + "&revision=" + origin.revision) + "#" + origin.fragment}>
          {t("Fragment źródłowy", "Source fragment")} · {origin.page + 1}
        </Link>)}
      <CardAudio key={card.id + side} card={card} side={side} t={t} settings={settings} defaultLanguage={set.default_language} />
      {media?.regions?.length ? <DiagramPractice key={card.id + side} media={media} t={t} /> : null}
      {card.options?.hint && !flipped && <details><summary>{t("Podpowiedź", "Hint")}</summary><Rich text={card.options.hint} /></details>}
      {card.options?.explanation && flipped && <details><summary>{t("Wyjaśnienie", "Explanation")}</summary><Rich text={card.options.explanation} /></details>}
    </section> : <p>{t("Zestaw jest pusty.", "This set has no cards.")}</p>}
  </>;
}
