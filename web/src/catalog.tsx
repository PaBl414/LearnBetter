import { Icon } from "./navigation";
import { SetCover } from "./setCover";
import { highlightSnippet } from "./catalogHighlight";
import { Status, RefreshIndicator } from "./pageStatus";
import { useConfirm } from "./accessibility";
import { answerSide } from "./flashcardDirection";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, envelope, hasFeature, type Settings } from "./api";
import type { Translate } from "./i18n";
import type { SetOverview } from "./setView/types";
import type { Card } from "./cardMedia";

export type Group = { id: string; name: string; kind: "folder" | "course" };
type Tag = { id: string; name: string };
type Entry = { revision: number; tags?: string[]; id: string; kind: string; title: string; snippet: string; target: string | null; card_count: number; pinned: number; due_count?: number; last_studied_at?: string | null };
type SavedView = {id:string;name:string;filters:Record<string,string>};
type Catalog = { page?: number; total?: number; timezone?: string; items: Entry[]; folders: Group[]; tags: Tag[] };
type CardHits = { items: { id: string; material_id: string; title: string; side: "front" | "back";
  before: string; match: string; after: string }[]; more: boolean };
type Duplicate = { term: string; definitions: string[]; count: number };
// The print and exercise screens still use the legacy full-set response.
export type CatalogSet = Omit<SetOverview, "card_count" | "first_card_id" | "fragment_count" | "actions"> & {
  cards: (Card & { starred: number })[];
  fragments: {id:string;text:string}[];
};

export function CatalogPage({ settings, t, offline, onImport }: { settings: Settings; t: Translate; offline: boolean; onImport?: () => void }) {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const query = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const filterToggle = useRef<HTMLButtonElement>(null);
  const pendingFilterFocus = useRef<number | null>(null);
  const [combining, setCombining] = useState(false);
  const [selectedRows, setSelectedRows] = useState<Record<string,Entry>>({});
  const [viewName,setViewName]=useState("");
  const [tagEditor,setTagEditor]=useState(false);
  const [tagChanges,setTagChanges]=useState<Record<string,string>>({});
  const [bulkRetry,setBulkRetry]=useState<{key:string;command:ReturnType<typeof envelope>}>();
  const savedViews=useQuery({queryKey:["library","views"],queryFn:()=>api<SavedView[]>("catalog/views")});
  const page=Math.max(1,Number(params.get("page"))||1);
  const filterKey=new URLSearchParams(params);
  filterKey.delete("page");
  const selectionKey=filterKey.toString();
  const view = params.get("view") ?? "active";
  const canEdit = settings.role === "edit";
  const result = useQuery({ queryKey: ["library", "catalog", params.toString()],
    queryFn: () => api<Catalog>("catalog?" + new URLSearchParams({...Object.fromEntries(params),page:String(page)})) });
  useEffect(()=>{
    if (result.data?.page && result.data.page!==page) {
      const next=new URLSearchParams(params);
      next.set("page",String(result.data.page));setParams(next,{replace:true});
    }
  },[result.data,page,params,setParams]);
  const q = params.get("q")?.trim() ?? "";
  const cardPage = Number(params.get("card_page")) || 0;
  const cards = useQuery({ queryKey: ["library", "card-search", params.toString()], enabled: !!q && view !== "trash",
    queryFn: () => api<CardHits>("catalog/cards?" + params.toString()) });
  useEffect(() => {
    if (!location.hash || !(cards.data || result.data)) return;
    const frame = requestAnimationFrame(() => document.getElementById(location.hash.slice(1))?.scrollIntoView());
    return () => cancelAnimationFrame(frame);
  }, [cards.data, result.data, location.hash]);

  const ids = selected;
  const folder = result.data?.folders.find(item => item.id === params.get("folder"));
  const duplicateQuery = new URLSearchParams();
  ids.forEach(id => duplicateQuery.append("ids", id));
  const duplicates = useQuery({ queryKey: ["library", "duplicates", ids], enabled: combining && ids.length > 0,
    queryFn: () => api<Duplicate[]>("catalog/duplicates?" + duplicateQuery.toString()) });

  function change(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    if (key !== "card_page" && key !== "page") next.delete("card_page");
    if (key !== "page") { next.delete("page"); setSelected([]); setSelectedRows({}); setCombining(false); }
    setParams(next);
  }
  async function submit(path: string, data: object, next?: string) {
    setBusy(true);
    setNotice("");
    try {
      const updated = await api<{ id: string }>("catalog/" + path, { ...envelope(settings), ...data });
      await query.invalidateQueries({ queryKey: ["library"] });
      if (next) navigate(next + updated.id);
      if (path === "structure") setNotice(t("Zapisano.", "Saved."));
    } catch { setNotice(t("Nie udało się wykonać operacji. Sprawdź dane i spróbuj ponownie.", "The operation failed. Check the details and try again.")); }
    finally { setBusy(false); }
  }
  const filters = [
    ["view", t("Widok", "View"), [["active", t("Aktywne", "Active")], ["archive", t("Archiwum", "Archive")],
      ...(canEdit ? [["trash", t("Kosz", "Trash")]] : [])]],
    ["folder", t("Folder lub kurs", "Folder or course"), [["", t("Wszystkie", "All")],
      ...(result.data?.folders ?? []).map(item => [item.id, item.name + (item.kind === "course" ? t(" · kurs", " · course") : "")])]],
    ["tag", t("Tag", "Tag"), [["", t("Wszystkie", "All")], ...(result.data?.tags ?? []).map(item => [item.id, item.name])]],
    ["kind", t("Typ", "Type"), [["", t("Wszystkie", "All")], ["set", t("Zestawy", "Sets")], ["document", t("Dokumenty", "Documents")],
      ["note", t("Notatki", "Notes")], ["transcript", t("Transkrypcje", "Transcripts")]]],
    ["language", t("Język", "Language"), [["", t("Wszystkie", "All")], ["pl", "PL"], ["en", "EN"]]],
    ["progress", t("Postęp", "Progress"), [["", t("Wszystkie", "All")], ["new", t("Nowe", "New")], ["started", t("Rozpoczęte", "Started")]]],
    ["sort", t("Sortuj", "Sort"), [["recent", t("Ostatnio zmienione", "Recently updated")], ["title", t("Nazwa", "Title")], ["oldest", t("Najstarsze", "Oldest")]]],
  ] as const;
  const activeFilters: { key: string; title: string; label: string }[] = filters.flatMap(([key, title, list]) => {
    const value = params.get(key);
    if (!value || key === "sort" || (key === "view" && !list.some(([option]) => option === value)) || value === list[0][0]) return [];
    return [{ key, title, label: list.find(([option]) => option === value)?.[1] ?? title }];
  });
  const since = params.get("since");
  if (since) activeFilters.push({ key: "since", title: t("Zmienione od", "Updated since"), label: since });
  useEffect(() => {
    setSelected([]); setSelectedRows({}); setTagEditor(false); setTagChanges({});
    setCombining(false);
    const index = pendingFilterFocus.current;
    if (index === null) return;
    pendingFilterFocus.current = null;
    const frame = requestAnimationFrame(() => {
      const chips = document.querySelectorAll<HTMLButtonElement>(".catalog-filter-chips [data-filter]");
      const target = chips[index] ?? (filterToggle.current?.offsetWidth ? filterToggle.current :
        document.querySelector<HTMLElement>("#catalog-filters select"));
      target?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [selectionKey]);
  function removeFilters(key?: string, index = 0) {
    const next = new URLSearchParams(params);
    for (const filter of activeFilters) {
      if (!key || filter.key === key) next.delete(filter.key);
    }
    next.delete("card_page"); next.delete("page");
    pendingFilterFocus.current = index;
    setParams(next);
  }
  const disabled = busy || offline;
  async function saveView(remove?:string){
    const values=Object.fromEntries([...params].filter(([key,value])=>["view","folder","tag","kind","language","since","progress","sort"].includes(key)&&value));
    setBusy(true);setNotice("");
    try {
      await api("catalog/views",{...envelope(settings),...(remove?{remove}:{name:viewName.trim(),filters:values})});
      setViewName("");await savedViews.refetch();
    } catch {setNotice(t("Nie udało się zapisać widoku.","Could not save view."));} finally {setBusy(false);}
  }
  async function applyTags() {
    if (disabled || !ids.length || ids.length>100) return;
    const payload={materials:ids.map(id=>({id,revision:selectedRows[id].revision})),
      add:Object.keys(tagChanges).filter(id=>tagChanges[id]==="add"),remove:Object.keys(tagChanges).filter(id=>tagChanges[id]==="remove")};
    const key=JSON.stringify(payload);
    const command=bulkRetry?.key===key?bulkRetry.command:envelope(settings);
    setBulkRetry({key,command});setBusy(true);setNotice("");
    try {
      await api("catalog/bulk-tags",{...command,...payload});setBulkRetry(undefined);setTagEditor(false);setTagChanges({});setSelected([]);setSelectedRows({});
      await query.invalidateQueries({queryKey:["library"]});
    } catch (error) {setNotice(error instanceof Error ? error.message : t("Nie udało się zmienić tagów.","Could not modify tags."));}
    finally {setBusy(false);}
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Biblioteka", "Library")}</h1>
    <details className="panel collection-tools"><summary>{t("Zapisane widoki","Saved views")}</summary>
      <ul>{savedViews.data?.map(item=><li key={item.id}>
        <button onClick={()=>{
          const missing=["folder","tag"].some(key=>item.filters[key] && !(key==="folder"?result.data?.folders:result.data?.tags)?.some(row=>row.id===item.filters[key]));
          if(missing || item.filters.view==="trash"&&!canEdit){setNotice(t("Brak folderu, tagu lub uprawnień. Zmień filtr.","Missing folder, tag or access. Change the filter."));return;}
          setParams(new URLSearchParams(item.filters));
        }}>{item.name}</button>
        {canEdit&&<button disabled={disabled} onClick={()=>void saveView(item.id)}>{t("Usuń","Remove")}</button>}
      </li>)}</ul>
      {canEdit&&<form className="form-actions" onSubmit={event=>{event.preventDefault();void saveView();}}>
        <label>{t("Nazwa widoku","View name")} <input required maxLength={40} value={viewName} onChange={event=>setViewName(event.target.value)}/></label>
        <button disabled={disabled||!viewName.trim()}>{t("Zapisz widok","Save view")}</button>
      </form>}
    </details>
    <button ref={filterToggle} className="catalog-filter-toggle" type="button" aria-controls="catalog-filters"
      aria-expanded={filtersOpen} onClick={() => setFiltersOpen(value => !value)}>
      {t("Filtry", "Filters")} ({activeFilters.length})
    </button>
    <div id="catalog-filters" data-open={filtersOpen} className="catalog-filters panel">{filters.map(([key, title, list]) => <label key={key}>{title}
      <select value={params.get(key) ?? list[0][0]} onChange={event => change(key, event.target.value)}>
        {list.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select>
    </label>)}
      <label>{t("Zmienione od", "Updated since")}<input type="date" value={params.get("since") ?? ""} onChange={event => change("since", event.target.value)} /></label>
    </div>
    {!!activeFilters.length && <div className="form-actions catalog-filter-chips">
      {activeFilters.map(({ key, title, label }, index) => <button key={key} type="button" data-filter={key}
        aria-label={t("Usuń filtr", "Remove filter") + " " + title + " " + label}
        onClick={() => removeFilters(key, index)}>{label} ×</button>)}
      <button type="button" onClick={() => removeFilters()}>{t("Wyczyść filtry", "Clear filters")}</button>
    </div>}
    <form className="form-actions" key={q} onSubmit={event => {
      event.preventDefault();
      change("q", String(new FormData(event.currentTarget).get("q") ?? "").trim());
    }}>
      <label>{t("Szukaj w bieżącym widoku", "Search this view")}<input name="q" maxLength={100} defaultValue={q} /></label>
      <button>{t("Szukaj", "Search")}</button>
    </form>
    {q && view !== "trash" && <section className="panel" aria-label={t("Trafienia w fiszkach", "Card matches")}>
      <h2>{t("Trafienia w fiszkach", "Card matches")}</h2>
      <label><input type="checkbox" checked={params.get("match") === "literal"}
        onChange={event => change("match", event.target.checked ? "literal" : "")} /> {t("Dokładne znaki i wielkość liter",
          "Exact characters and letter case")}</label>
      {cards.isPending ? <p role="status">{t("Szukam…", "Searching…")}</p> : cards.isError ?
        <p role="alert">{t("Nie udało się wyszukać fiszek.", "Could not search cards.")}</p> :
        <ul className="sets">{cards.data.items.map(hit => <li className="card-search-hit" key={hit.id} id={"hit-" + hit.id}>
          <strong>{hit.title} · {hit.side === "front" ? t("Pytanie", "Question") : t("Odpowiedź", "Answer")}</strong>
          <div>{hit.before}<mark>{hit.match}</mark>{hit.after}</div>
          <Link to={(canEdit ? "/edit/" : "/material/") + hit.material_id + "#card-" + hit.id + (canEdit ? "-" + hit.side : "")}
            state={{ backTo: location.pathname + location.search + "#hit-" + hit.id }}>
            {t("Otwórz tę fiszkę", "Open this card")}
          </Link>
        </li>)}</ul>}
      {cards.data && !cards.data.items.length && <p>{t("Brak pasujących fiszek.", "No matching cards.")}</p>}
      {(cardPage > 0 || cards.data?.more) && <div className="form-actions">
        <button disabled={cardPage <= 0} onClick={() => change("card_page", cardPage > 1 ? String(cardPage - 1) : "")}>
          {t("Poprzednie trafienia", "Previous matches")}</button>
        <span>{t("Strona", "Page")} {cardPage + 1}</span>
        <button disabled={!cards.data?.more} onClick={() => change("card_page", String(cardPage + 1))}>
          {t("Następne trafienia", "Next matches")}</button>
      </div>}
    </section>}
    {params.get("q") && <p>{t("Wyniki dla", "Results for")} „{params.get("q")}” <button className="subtle" onClick={() => change("q", "")}>{t("Wyczyść", "Clear")}</button></p>}
    <div className="form-actions catalog-actions">
      {view !== "trash" && ids.length > 0 && <button className="primary" disabled={disabled}
        onClick={() => void submit("study", { ids }, "/study/")}>{t("Ucz się razem", "Study selected")} · {ids.length}</button>}
      {view === "active" && folder && <button disabled={disabled || !result.data?.items.length}
        onClick={() => void submit("study", { ids: [], folder: folder.id }, "/study/")}>{t("Ucz się całego folderu", "Study the entire folder")}</button>}
      {view !== "trash" && canEdit && ids.length > 0 && <button disabled={disabled}
        onClick={() => setCombining(!combining)}>{ids.length === 1 ? t("Kopiuj zestaw", "Copy set") : t("Połącz w nowy zestaw", "Combine into a new set")}</button>}
    </div>
    {canEdit && view!=="trash" && !!ids.length && <div className="form-actions">
      <button disabled={disabled||ids.length>100} onClick={()=>setTagEditor(value=>!value)}>{t("Tagi dla wybranych","Tags for selected")} · {ids.length}</button>
      <button onClick={()=>{setSelected([]);setSelectedRows({});setTagEditor(false);}}>{t("Odznacz","Deselect")}</button>
    </div>}
    {tagEditor && !!ids.length && <section className="panel catalog-form">
      {result.data?.tags.map(tag=>{
        const count=ids.filter(id=>selectedRows[id]?.tags?.includes(tag.id)).length;
        return <label key={tag.id}>{tag.name} · {count}/{ids.length}
          <select value={tagChanges[tag.id]??""} onChange={event=>setTagChanges(previous=>({...previous,[tag.id]:event.target.value}))}>
            <option value="">{t("Bez zmian","Unchanged")}</option><option value="add">{t("Dodaj","Add")}</option><option value="remove">{t("Odepnij","Remove")}</option>
          </select>
        </label>;
      })}
      <button disabled={disabled||!Object.values(tagChanges).some(Boolean)} onClick={()=>void applyTags()}>{t("Zapisz tagi","Save tags")}</button>
    </section>}
    {combining && ids.length > 0 && <form className="panel catalog-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      void submit("combine", { ids, title: form.get("title"), keep_duplicates: ids.length === 1 || form.get("keep") === "on" }, "/material/");
    }}>
      <label>{t("Nazwa nowego zestawu", "New set title")}<input name="title" required maxLength={120} /></label>
      {duplicates.isPending ? <p role="status">{t("Sprawdzam powtórzenia…", "Checking duplicates…")}</p> :
        duplicates.isError ? <p role="alert">{t("Nie udało się sprawdzić powtórzeń.", "Could not check duplicates.")}</p> :
        <ul>{duplicates.data.map(item => <li key={item.term}><strong>{item.term}</strong> · {item.count}
          <ul>{item.definitions.map((value, index) => <li key={index}>{value}</li>)}</ul>
        </li>)}</ul>}
      {ids.length > 1 && <label><input type="checkbox" name="keep" /> {t("Zachowaj też identyczne pary", "Keep identical pairs too")}</label>}
      <button className="primary" disabled={disabled || !duplicates.isSuccess}>{t("Zapisz zestaw", "Save set")}</button>
    </form>}
    {onImport && result.isSuccess && !result.data.items.length && <button type="button" className="primary" onClick={onImport}>
      {t("Wklej fiszki", "Paste flashcards")}
    </button>}
    <RefreshIndicator t={t} active={result.isFetching&&!result.isPending}/>{result.isPending ? <Status t={t} variant="list"/> : result.isError ?
      <p role="alert">{t("Nie udało się otworzyć biblioteki.", "Could not open the library.")} <button onClick={() => void result.refetch()}>{t("Ponów", "Retry")}</button></p> :
      result.data.items.length ? <ul className="sets" data-material-list="ready" aria-busy={result.isFetching}>{result.data.items.map(item => <li className="catalog-row" key={item.id}>
        {view !== "trash" && <label><input type="checkbox" checked={selected.includes(item.id)} aria-label={t("Zaznacz ", "Select ") + item.title}
          onChange={event => {
            const checked=event.target.checked;
            if(checked && selected.length>=100){setNotice(t("Limit 100 materiałów.","Limit of 100 materials."));return;}
            setSelected(previous=>checked?[...previous,item.id]:previous.filter(id=>id!==item.id));
            setSelectedRows(previous=>{const next={...previous};if(checked)next[item.id]=item;else delete next[item.id];return next;});
          }} /></label>}
        <Link className="set-link" id={"set-" + item.id}
          to={(item.kind === "document" && view !== "trash" ? "/documents/" : "/material/") + item.id + (item.target ? "#" + item.target : "")}
          state={{ backTo: location.pathname + location.search }}><SetCover id={item.id} kind={item.kind}/><span className="catalog-row-main"><strong>{item.title}</strong>
          <small className="catalog-meta">{item.pinned>0&&<span className="pin-indicator" title={t("Przypięty", "Pinned")}><Icon name="pin"/><span className="sr-only">{t("Przypięty", "Pinned")}</span></span>}{item.kind === "document" ? t("Dokument", "Document") :
            item.card_count + " " + t("fiszek", "cards")}
          {item.kind === "set" && !(settings.local.hide_time ?? settings.global.hide_time) && <> · {item.last_studied_at ? new Date(item.last_studied_at).toLocaleDateString(settings.local.language ?? settings.global.language,
              { timeZone: result.data.timezone }) : t("Jeszcze nierozpoczęty", "Not studied yet")}</>}</small>
          {q&&item.snippet&&<small className="catalog-context">{(()=>{const snippet=highlightSnippet(item.snippet,q);return <>{snippet.before}{snippet.match&&<mark>{snippet.match}</mark>}{snippet.after}</>;})()}</small>}</span>
          {item.kind==="set"&&Boolean(item.due_count)&&<span className="catalog-due">{t("Do powtórki", "Due for review")} <strong>{item.due_count}</strong></span>}</Link>
      </li>)}</ul> : <section className="panel" data-material-list="ready"><p>{t("Brak pasujących materiałów.", "No matching materials.")}</p></section>}
    {!!result.data?.total && <div className="form-actions">
      <button disabled={page<=1} onClick={()=>change("page",String(page-1))}>{t("Poprzednia","Previous")}</button>
      <span>{(page-1)*30+1}–{Math.min(page*30,result.data.total)} / {result.data.total}</span>
      <button disabled={page*30>=result.data.total} onClick={()=>change("page",String(page+1))}>{t("Następna","Next")}</button>
    </div>}
    {canEdit && <details className="panel collection-tools">
      <summary>{t("Zarządzaj folderami, kursami i tagami", "Manage folders, courses and tags")}</summary>
      <form className="catalog-form" onSubmit={event => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void submit("structure", { kind: form.get("kind"), name: form.get("name") });
      }}>
        <label>{t("Rodzaj", "Type")}<select name="kind"><option value="folder">{t("Folder", "Folder")}</option>
          <option value="course">{t("Kurs", "Course")}</option><option value="tag">{t("Tag", "Tag")}</option></select></label>
        <label>{t("Nazwa", "Name")}<input name="name" required maxLength={120} /></label>
        <button disabled={disabled}>{t("Dodaj", "Add")}</button>
      </form>
      <ul className="collection-list">{[...(result.data?.folders ?? []), ...(result.data?.tags ?? []).map(item => ({ ...item, kind: "tag" }))].map(item =>
        <li key={item.id}>{item.name} <button disabled={disabled} onClick={() => {
          if (window.confirm(t("Usunąć „", "Delete “") + item.name + t("”? Zestawy pozostaną w bibliotece.", "”? The sets will stay in the library."))) {
            void submit("structure", { kind: item.kind, id: item.id });
            if (params.get(item.kind === "tag" ? "tag" : "folder") === item.id) change(item.kind === "tag" ? "tag" : "folder", "");
          }
        }}>{t("Usuń", "Delete")}</button></li>)}</ul>
    </details>}
    {notice && <p role="status">{notice}</p>}
  </>;
}

export function SetTools({ set, settings, t, offline }: { set: SetOverview; settings: Settings; t: Translate; offline: boolean }) {
  const confirm=useConfirm();
  const canEdit = settings.role === "edit";
  const [organizeOpen, setOrganizeOpen] = useState(false);
  const choices = useQuery({ queryKey: ["library", "organize"], enabled: canEdit && !set.trashed_at && organizeOpen, queryFn: ({signal}) => api<Catalog>("catalog?page=1", undefined, undefined, signal) });
  const client = useQueryClient();
  const [params] = useSearchParams();
  const answer = answerSide(params.get("answer"));
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [undo,setUndo]=useState<{revision:number;remaining:number}|null>(null);
  const [undoPaused,setUndoPaused]=useState(false);
  useEffect(()=>{
    if(!undo||undoPaused)return;
    const timer=window.setTimeout(()=>setUndo(previous=>previous&&previous.remaining>1?{...previous,remaining:previous.remaining-1}:null),1000);
    return ()=>clearTimeout(timer);
  },[undo,undoPaused]);
  const disabled = busy || offline;

  async function change(path: string, data: object) {
    setBusy(true);
    setStatus("");
    try {
      const result = await api<{ id: string; revision?:number }>("catalog/" + path, { ...envelope(settings, set.revision), ...data });
      if ("action" in data && data.action==="trash" && result.revision) setUndo({revision:result.revision,remaining:10});
      if ("action" in data && data.action==="restore") setUndo(null);
      await client.invalidateQueries({ queryKey: ["library"] });
      setStatus(t("Zapisano.", "Saved."));
    } catch {
      setStatus(t("Nie zapisano. Odśwież zestaw i spróbuj ponownie.", "Could not save. Refresh the set and try again."));
      void client.invalidateQueries({ queryKey: ["library"] });
    } finally { setBusy(false); }
  }
  return <>
    {!set.trashed_at && <details className="panel collection-tools"><summary>{t("Inne tryby · cały zestaw", "Other modes · entire set")}</summary><div className="form-actions catalog-actions">
      {set.card_count > 0 && !set.archived_at && <><Link to={"/flashcards?set=" + set.id + "&answer=" + answer}>{t("Fiszki", "Flashcards")}</Link><Link to={"/learn?tab=lesson&set=" + set.id + "&direction=" + answer}>{t("Ułóż lekcję", "Plan a lesson")}</Link></>}
      {set.card_count > 0 && <Link to={"/exercise?set=" + set.id + "&direction=" + answer}>{t("Ćwicz pytania", "Practice questions")}</Link>}
      {set.card_count > 0 && <Link to={"/exam?set=" + set.id + "&direction=" + answer}>{t("Test z zestawu", "Test from a set")}</Link>}

      {set.card_count > 0 && <Link to={"/progress?set=" + set.id}>{t("Postępy", "Progress")}</Link>}
      {set.card_count > 0 && <Link to={"/games?set=" + set.id + "&direction=" + answer}>{t("Gry", "Games")}</Link>}
      </div></details>}
    {!set.trashed_at && <details className="panel collection-tools"><summary>{t("Narzędzia", "Tools")}</summary><div className="form-actions">
      {hasFeature(settings.capabilities, "assistant") && <Link to={"/assistant?source=" + set.id}>{t("Zapytaj o zestaw", "Ask about the set")}</Link>}
      {canEdit && !set.archived_at && set.kind==="set" && hasFeature(settings.capabilities,"card_workshop") && <Link to={"/workshop?set="+set.id}>{t("Uzupełnij z notatek","Add from notes")}</Link>}
      {canEdit && hasFeature(settings.capabilities, "studio") && <Link to={"/studio?source=" + set.id}>{t("Utwórz z zestawu", "Create from the set")}</Link>}
      <a href={"/api/v1/editor/" + set.id + "/export/csv"}>{t("Pobierz CSV", "Download CSV")}</a>
      <a href={"/api/v1/editor/" + set.id + "/export/tsv"}>{t("Pobierz TSV", "Download TSV")}</a>
      <a href={"/api/v1/editor/" + set.id + "/export/lbset"}>{t("Pobierz LBSET", "Download LBSET")}</a>
      {set.kind !== "document" && <Link to={"/print/" + set.id}>{t("Podgląd wydruku A4", "A4 print preview")}</Link>}
    </div></details>}
    {undo && set.trashed_at && <div className="panel form-actions" onMouseEnter={()=>setUndoPaused(true)} onMouseLeave={()=>setUndoPaused(false)}
      onFocus={()=>setUndoPaused(true)} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))setUndoPaused(false);}}>
      <span role="status">{t("Przeniesiono do kosza","Moved to trash")}</span>
      <button disabled={disabled || undo.revision!==set.revision} onClick={()=>void change("set/"+set.id,{action:"restore"})}>{t("Cofnij","Undo")}</button>
    </div>}
    {confirm.dialog}
    {canEdit && <div className="form-actions catalog-actions">
      {(set.trashed_at ? [["restore", t("Przywróć", "Restore")], ["delete", t("Usuń trwale", "Delete permanently")]] :
        [[set.pinned ? "unpin" : "pin", set.pinned ? t("Odepnij", "Unpin") : t("Przypnij", "Pin")],
          [set.archived_at ? "unarchive" : "archive", set.archived_at ? t("Wyjmij z archiwum", "Unarchive") : t("Archiwizuj", "Archive")],
          ["trash", t("Przenieś do kosza", "Move to trash")]]).map(([action, label]) => <button key={action} disabled={disabled}
        onClick={async () => {
          if ((action==="delete"||action==="trash") && !await confirm.ask({
            title:label+" — "+set.title,
            consequence:action==="delete"?t("Zestaw i jego dane zostaną trwale usunięte.","The set and its data will be permanently deleted."):t("Zestaw można później przywrócić z kosza.","You can restore this set from the trash."),
            accept:label,cancel:t("Anuluj","Cancel")}))return;
          void change("set/" + set.id, { action });
        }}>{label}</button>)}
    </div>}
    {!set.trashed_at && canEdit && <details className="panel collection-tools" onToggle={event=>setOrganizeOpen(event.currentTarget.open)}>
      <summary>{t("Foldery i tagi zestawu", "Set folders and tags")}</summary>
      {organizeOpen && (choices.data ? <form key={set.revision} className="catalog-form" onSubmit={event => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        void change("set/" + set.id, { action: "organize", folders: data.getAll("folders"), tags: data.getAll("tags") });
      }}>
        {[["folders", choices.data.folders, set.folders], ["tags", choices.data.tags, set.tags]].map(([key, list, checked]) =>
          (list as Tag[]).map(item => <label key={item.id}><input type="checkbox" name={key as string} value={item.id}
            defaultChecked={(checked as string[]).includes(item.id)} /> {item.name}</label>))}
        <button disabled={disabled}>{t("Zapisz przypisanie", "Save assignment")}</button>
      </form> : <Status t={t} error={choices.error} retry={choices.isError?()=>void choices.refetch():undefined}/>)}
    </details>}
    {status && <p role="status">{status}</p>}
  </>;
}
