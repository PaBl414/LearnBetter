import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, envelope, type Settings } from "./api";
import type { Translate } from "./i18n";
import { Rich, type Card } from "./cardMedia";

export type Group = { id: string; name: string; kind: "folder" | "course" };
type Tag = { id: string; name: string };
type Entry = { id: string; kind: string; title: string; snippet: string; target: string | null; card_count: number; pinned: number };
type Catalog = { items: Entry[]; folders: Group[]; tags: Tag[] };
type Duplicate = { term: string; definitions: string[]; count: number };
export type CatalogSet = {
  id: string; kind: string; title: string; description: string; revision: number; pinned: number;
  trashed_at: string | null; archived_at: string | null; folders: string[]; tags: string[];
  default_language?: "pl" | "en" | null;
  cards: (Card & { starred: number })[];
  fragments: {id: string; text: string}[];
};

export function CatalogPage({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const query = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [combining, setCombining] = useState(false);
  const view = params.get("view") ?? "active";
  const canEdit = settings.role === "edit";
  const result = useQuery({ queryKey: ["library", "catalog", params.toString()],
    queryFn: () => api<Catalog>("catalog?" + params.toString()) });
  const ids = selected.filter(id => result.data?.items.some(item => item.id === id));
  const folder = result.data?.folders.find(item => item.id === params.get("folder"));
  const duplicateQuery = new URLSearchParams();
  ids.forEach(id => duplicateQuery.append("ids", id));
  const duplicates = useQuery({ queryKey: ["library", "duplicates", ids], enabled: combining && ids.length > 0,
    queryFn: () => api<Duplicate[]>("catalog/duplicates?" + duplicateQuery.toString()) });

  function change(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setSelected([]);
    setCombining(false);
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
  const disabled = busy || offline;
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Biblioteka", "Library")}</h1>
    <div className="catalog-filters panel">{filters.map(([key, title, list]) => <label key={key}>{title}
      <select value={params.get(key) ?? list[0][0]} onChange={event => change(key, event.target.value)}>
        {list.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select>
    </label>)}
      <label>{t("Zmienione od", "Updated since")}<input type="date" value={params.get("since") ?? ""} onChange={event => change("since", event.target.value)} /></label>
    </div>
    {params.get("q") && <p>{t("Wyniki dla", "Results for")} „{params.get("q")}” <button className="subtle" onClick={() => change("q", "")}>{t("Wyczyść", "Clear")}</button></p>}
    <div className="form-actions catalog-actions">
      {view !== "trash" && ids.length > 0 && <button className="primary" disabled={disabled}
        onClick={() => void submit("study", { ids }, "/study/")}>{t("Ucz się razem", "Study selected")} · {ids.length}</button>}
      {view === "active" && folder && <button disabled={disabled || !result.data?.items.length}
        onClick={() => void submit("study", { ids: [], folder: folder.id }, "/study/")}>{t("Ucz się całego folderu", "Study the entire folder")}</button>}
      {view !== "trash" && canEdit && ids.length > 0 && <button disabled={disabled}
        onClick={() => setCombining(!combining)}>{ids.length === 1 ? t("Kopiuj zestaw", "Copy set") : t("Połącz w nowy zestaw", "Combine into a new set")}</button>}
    </div>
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
    {result.isPending ? <p role="status">{t("Ładowanie…", "Loading…")}</p> : result.isError ?
      <p role="alert">{t("Nie udało się otworzyć biblioteki.", "Could not open the library.")} <button onClick={() => void result.refetch()}>{t("Ponów", "Retry")}</button></p> :
      result.data.items.length ? <ul className="sets">{result.data.items.map(item => <li className="catalog-row" key={item.id}>
        {view !== "trash" && <label><input type="checkbox" checked={selected.includes(item.id)} aria-label={t("Zaznacz ", "Select ") + item.title}
          onChange={event => setSelected(event.target.checked ? [...selected, item.id] : selected.filter(id => id !== item.id))} /></label>}
        <Link className="set-link" id={"set-" + item.id}
          to={(item.kind === "document" && view !== "trash" ? "/documents/" : "/material/") + item.id + (item.target ? "#" + item.target : "")}
          state={{ backTo: location.pathname + location.search }}><span><strong>{item.title}</strong>
          <small>{item.pinned ? t("Przypięty · ", "Pinned · ") : ""}{item.kind === "document" ? t("Dokument", "Document") :
            item.card_count + " " + t("fiszek", "cards")}</small>
          {params.get("q") && item.snippet && <small>{item.snippet}</small>}</span></Link>
      </li>)}</ul> : <section className="panel"><p>{t("Brak pasujących materiałów.", "No matching materials.")}</p></section>}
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

export function SetTools({ set, settings, t, offline }: { set: CatalogSet; settings: Settings; t: Translate; offline: boolean }) {
  const canEdit = settings.role === "edit";
  const choices = useQuery({ queryKey: ["library", "organize"], enabled: canEdit && !set.trashed_at, queryFn: () => api<Catalog>("catalog") });
  const client = useQueryClient();
  const navigate = useNavigate();
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [hidden, setHidden] = useState<"front" | "back" | null>(null);
  const [rangeStart, setRangeStart] = useState<number | null>(null);
  const selectedIds = set.cards.filter(card => selected.includes(card.id)).map(card => card.id);
  const disabled = busy || offline;

  async function change(path: string, data: object, study = false) {
    setBusy(true);
    setStatus("");
    try {
      const result = await api<{ id: string }>("catalog/" + path, { ...envelope(settings, set.revision), ...data });
      await client.invalidateQueries({ queryKey: ["library"] });
      if (study) navigate("/study/" + result.id);
      else setStatus(t("Zapisano.", "Saved."));
    } catch {
      setStatus(t("Nie zapisano. Odśwież zestaw i spróbuj ponownie.", "Could not save. Refresh the set and try again."));
      void client.invalidateQueries({ queryKey: ["library"] });
    } finally { setBusy(false); }
  }
  return <>
    {!set.trashed_at && <div className="form-actions catalog-actions">
    {canEdit && set.kind !== "document" && <Link to={"/edit/" + set.id}>{t("Edytuj zestaw", "Edit set")}</Link>}
      {set.cards.length > 0 && <Link to={"/exercise?set=" + set.id}>{t("Ćwicz pytania", "Practice questions")}</Link>}
      {set.cards.length > 0 && <Link to={"/exam?set=" + set.id}>{t("Test z zestawu", "Test from a set")}</Link>}
      {set.cards.length > 0 && <Link to={"/learn?set=" + set.id}>{t("Ucz się", "Learn")}</Link>}
      {set.cards.length > 0 && <Link to={"/progress?set=" + set.id}>{t("Postępy", "Progress")}</Link>}
      {set.cards.length > 0 && <Link to={"/games?set=" + set.id}>{t("Gry", "Games")}</Link>}
      {set.cards.length > 0 && <Link to={"/flashcards?set=" + set.id}>{t("Fiszki i powtórki", "Flashcards and reviews")}</Link>}
      <a href={"/api/v1/editor/" + set.id + "/export/csv"}>{t("Pobierz CSV", "Download CSV")}</a>
      <a href={"/api/v1/editor/" + set.id + "/export/tsv"}>{t("Pobierz TSV", "Download TSV")}</a>
      <a href={"/api/v1/editor/" + set.id + "/export/lbset"}>{t("Pobierz LBSET", "Download LBSET")}</a>
      {set.kind !== "document" && <Link to={"/print/" + set.id}>{t("Podgląd wydruku A4", "A4 print preview")}</Link>}
    </div>}
    {canEdit && <div className="form-actions catalog-actions">
      {(set.trashed_at ? [["restore", t("Przywróć", "Restore")], ["delete", t("Usuń trwale", "Delete permanently")]] :
        [[set.pinned ? "unpin" : "pin", set.pinned ? t("Odepnij", "Unpin") : t("Przypnij", "Pin")],
          [set.archived_at ? "unarchive" : "archive", set.archived_at ? t("Wyjmij z archiwum", "Unarchive") : t("Archiwizuj", "Archive")],
          ["trash", t("Przenieś do kosza", "Move to trash")]]).map(([action, label]) => <button key={action} disabled={disabled}
        onClick={() => {
          if (action === "delete" && !window.confirm(t("Trwale usunąć zestaw?", "Delete this set permanently?"))) return;
          if (action === "trash" && !window.confirm(t(
            "Przenieść materiał do kosza? Trwałe usunięcie jest dostępne w koszu.",
            "Move the material to the trash? You can delete it permanently from the trash."
          ))) return;
          void change("set/" + set.id, { action });
        }}>{label}</button>)}
    </div>}
    {!set.trashed_at && canEdit && choices.data && <details className="panel collection-tools">
      <summary>{t("Foldery i tagi zestawu", "Set folders and tags")}</summary>
      <form key={set.revision} className="catalog-form" onSubmit={event => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        void change("set/" + set.id, { action: "organize", folders: data.getAll("folders"), tags: data.getAll("tags") });
      }}>
        {[["folders", choices.data.folders, set.folders], ["tags", choices.data.tags, set.tags]].map(([key, list, checked]) =>
          (list as Tag[]).map(item => <label key={item.id}><input type="checkbox" name={key as string} value={item.id}
            defaultChecked={(checked as string[]).includes(item.id)} /> {item.name}</label>))}
        <button disabled={disabled}>{t("Zapisz przypisanie", "Save assignment")}</button>
      </form>
    </details>}
    {!set.trashed_at && set.cards.length > 0 && <>
      <h2>{t("Pojęcia w zestawie", "Terms in this set")}</h2>
      <div className="form-actions catalog-actions">
        <button onClick={() => setSelected(selectedIds.length === set.cards.length ? [] : set.cards.map(card => card.id))}>
          {selectedIds.length === set.cards.length ? t("Odznacz wszystko", "Deselect all") : t("Zaznacz wszystko", "Select all")}</button>
        <label>{t("Ukryj stronę", "Hide side")} <select value={hidden ?? ""} onChange={event => setHidden((event.target.value || null) as typeof hidden)}>
          <option value="">{t("Żadna", "None")}</option><option value="front">{t("Pojęcie", "Term")}</option><option value="back">{t("Definicja", "Definition")}</option>
        </select></label>
        <button className="primary" disabled={disabled} onClick={() => void change("study", { ids: [set.id], selected: selectedIds.length ? selectedIds : null }, true)}>
          {selectedIds.length ? t("Ucz się zaznaczonych", "Study selected") : t("Ucz się zestawu", "Study set")}</button>
        <button disabled={disabled || !selectedIds.length} onClick={() => void change("set/" + set.id + "/stars", { cards: selectedIds, starred: true })}>{t("Dodaj gwiazdki", "Star selected")}</button>
        <button disabled={disabled || !selectedIds.length} onClick={() => void change("set/" + set.id + "/stars", { cards: selectedIds, starred: false })}>{t("Usuń gwiazdki", "Unstar selected")}</button>
      </div>
      <ul className="sets">{set.cards.map((card, index) => <li className="catalog-row panel" key={card.id} id={card.id} tabIndex={-1}>
        <label><input type="checkbox" checked={selected.includes(card.id)} aria-label={t("Zaznacz ", "Select ") + card.front}
          onChange={event => {
            const checked = event.target.checked;
            const range = rangeStart !== null && event.nativeEvent instanceof MouseEvent && event.nativeEvent.shiftKey
              ? set.cards.slice(Math.min(rangeStart, index), Math.max(rangeStart, index) + 1).map(item => item.id)
              : [card.id];
            setSelected(previous => checked ? [...new Set([...previous, ...range])] : previous.filter(id => !range.includes(id)));
            setRangeStart(index);
          }} /></label>
        {hidden !== "front" && <div className="term-field"><Rich text={card.front} /></div>}
        {hidden !== "back" && <div className="term-field"><Rich text={card.back} /></div>}
        {Boolean(card.starred) && <span aria-label={t("Gwiazdka", "Starred")}>★</span>}
      </li>)}</ul>
    </>}
    {set.fragments.map(fragment => <article key={fragment.id} className="panel" tabIndex={-1} id={fragment.id}><p>{fragment.text}</p></article>)}
    {status && <p role="status">{status}</p>}
  </>;
}
