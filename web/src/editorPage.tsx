import { randomUUID } from "./uuid";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, envelope, HttpError, type Settings } from "./api";
import type { Translate } from "./i18n";
import { Rich, type Card, type Draft, type Side } from "./cardMedia";
import { MediaEditor } from "./mediaEditor";
import { ImportPanel } from "./importPanel";
import { AssessmentEditor } from "./assessmentEditor";

type Version = Draft & { revision: number };
const blank = (): Card => ({ id: randomUUID(), front: "", back: "" });
const PAGE = 24;
const draftOf = ({ title, description, language, rows }: Version): Draft => ({ title, description, language, rows });

function readLocal(key: string) {
  if (location.protocol === "http:") return null;
  try { return JSON.parse(localStorage.getItem(key) ?? "null") as { draft: Draft; revision: number } | null; }
  catch { return null; }
}

const tools = [
  ["B", "**", "**", "Pogrubienie", "Bold"], ["I", "*", "*", "Kursywa", "Italic"],
  ["U", "++", "++", "Podkreślenie", "Underline"], ["◈", "==", "==", "Wyróżnienie", "Highlight"],
  ["•", "\n- ", "", "Lista", "List"], ["ₓ", "~", "~", "Indeks dolny", "Subscript"],
  ["ˣ", "^", "^", "Indeks górny", "Superscript"], ["∑", "$", "$", "Wzór LaTeX", "LaTeX equation"],
] as const;

function TextSide({ side, card, change, t, onTab, onBlur }: {
  side: Side; card: Card; change: (card: Card) => void; t: Translate;
  onTab?: (event: KeyboardEvent<HTMLTextAreaElement>) => void; onBlur: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const title = side === "front" ? t("Pojęcie", "Term") : t("Definicja", "Definition");
  function wrap(left: string, right: string) {
    if (!ref.current) return;
    const { selectionStart: start, selectionEnd: end } = ref.current;
    const text = card[side];
    change({ ...card, [side]: text.slice(0, start) + left + text.slice(start, end) + right + text.slice(end) });
    requestAnimationFrame(() => { ref.current?.focus(); ref.current?.setSelectionRange(start + left.length, end + left.length); });
  }
  return <div className="editor-side">
    <label>{title}<textarea ref={ref} id={card.id + "-" + side} maxLength={4000} rows={3}
      value={card[side]} onChange={event => change({ ...card, [side]: event.target.value })} onBlur={onBlur} onKeyDown={onTab} /></label>
    <div className="format-tools">{tools.map(([symbol, left, right, pl, en]) =>
      <button type="button" key={symbol} title={t(pl, en)} aria-label={t(pl, en)} onMouseDown={event => event.preventDefault()}
        onClick={() => wrap(left, right)}>{symbol}</button>)}
      <button type="button" onMouseDown={event => event.preventDefault()} onClick={() => wrap("ą", "")}>ą</button>
    </div>
    <label>{t("Język", "Language")} <select value={card[side === "front" ? "front_language" : "back_language"] ?? ""}
      onChange={event => change({ ...card, [side === "front" ? "front_language" : "back_language"]: event.target.value || null })}>
      <option value="">{t("Z zestawu", "From set")}</option><option>pl</option><option>en</option>
    </select></label>
    {card[side] && <details><summary>{t("Podgląd", "Preview")}</summary><Rich text={card[side]} /></details>}
  </div>;
}

function Workspace({ id, initial, settings, t, offline }: { id: string; initial: Version; settings: Settings; t: Translate; offline: boolean }) {
  const storage = "lernbetter/editor/" + settings.installation_id + "/" + id;
  const [local] = useState(() => readLocal(storage));
  const [draft, setDraft] = useState<Draft>(() => local?.draft ?? draftOf(initial));
  const [status, setStatus] = useState<"saved" | "changed" | "saving" | "error" | "conflict">(
    local && local.revision !== initial.revision ? "conflict" : local ? "changed" : "saved");
  const [page, setPage] = useState(0);
  const [chosen, setChosen] = useState<string[]>([]);
  const [storageError, setStorageError] = useState(false);
  const current = useRef(draft);
  const accepted = useRef(JSON.stringify(draftOf(initial)));
  const revision = useRef(local?.revision ?? initial.revision);
  const blocked = useRef(status === "conflict");
  const inFlight = useRef(false);
  const retry = useRef<{ serialized: string; command: ReturnType<typeof envelope> } | undefined>(undefined);
  const undo = useRef<Draft[]>([]);
  const redo = useRef<Draft[]>([]);
  const query = useQueryClient();

  const persist = useCallback((value: Draft) => {
    if (location.protocol !== "http:") try { localStorage.setItem(storage, JSON.stringify({ draft: value, revision: revision.current })); setStorageError(false); }
    catch { setStorageError(true); }
  }, [storage]);

  function adopt(value: Draft) {
    current.current = value;
    setDraft(value);
    persist(value);
    setStatus(blocked.current ? "conflict" : "changed");
  }
  function change(next: Draft) {
    undo.current = [...undo.current.slice(-99), current.current]; redo.current = []; adopt(next);
  }
  const save = useCallback(async () => {
    if (offline || blocked.current || inFlight.current) return;
    const serialized = JSON.stringify(current.current);
    if (serialized === accepted.current) {
      try { localStorage.removeItem(storage); } catch { /* local storage can be disabled */ }
      setStatus("saved");
      return;
    }
    inFlight.current = true;
    setStatus("saving");
    const command = retry.current?.serialized === serialized ? retry.current.command : envelope(settings, revision.current);
    retry.current = { serialized, command };
    let acknowledged = false;
    try {
      const result = await api<{ revision: number }>("editor/" + id, { ...command, draft: JSON.parse(serialized) });
      revision.current = result.revision;
      accepted.current = serialized;
      retry.current = undefined;
      acknowledged = true;
      if (JSON.stringify(current.current) === serialized) {
        try { localStorage.removeItem(storage); } catch { /* local storage can be disabled */ }
        setStatus("saved");
      } else {
        persist(current.current);
        setStatus("changed");
      }
      void query.invalidateQueries({ queryKey: ["library"] });
    } catch (error) {
      blocked.current = error instanceof HttpError && error.status === 409;
      setStatus(blocked.current ? "conflict" : "error");
    } finally {
      inFlight.current = false;
      if (acknowledged && JSON.stringify(current.current) !== accepted.current) window.setTimeout(() => void save(), 500);
    }
  }, [id, offline, persist, query, settings, storage]);

  useEffect(() => {
    if (status !== "changed") return;
    const timer = window.setTimeout(() => void save(), 500);
    return () => clearTimeout(timer);
  }, [draft, save, status]);

  async function resolveConflict(keep: boolean) {
    if (!window.confirm(keep ? t("Zastąpić nowszy zapis tym szkicem?", "Replace the newer save with this draft?")
      : t("Usunąć lokalne zmiany i wczytać zapis z serwera?", "Discard local changes and load the server version?"))) return;
    try {
      const latest = await api<Version>("editor/" + id);
      revision.current = latest.revision;
      retry.current = undefined;
      blocked.current = false;
      accepted.current = JSON.stringify(draftOf(latest));
      if (keep) { persist(current.current); setStatus("changed"); }
      else {
        undo.current = []; redo.current = [];
        current.current = draftOf(latest); setDraft(current.current);
        try { localStorage.removeItem(storage); } catch { /* local storage can be disabled */ }
        setStatus("saved");
      }
    } catch { setStatus("conflict"); }
  }

  const count = draft.rows.length;
  const pageCount = Math.max(1, Math.ceil(count / PAGE));
  const currentPage = Math.min(page, pageCount - 1);
  function addBlank() {
    if (current.current.rows.length >= 5000) return;
    const row = blank();
    const rows = [...current.current.rows, row];
    change({ ...current.current, rows });
    setPage(Math.floor((rows.length - 1) / PAGE));
    requestAnimationFrame(() => document.getElementById(row.id + "-front")?.focus());
  }
  function editCard(card: Card) {
    change({ ...current.current, rows: current.current.rows.map(item => item.id === card.id ? card : item) });
  }
  const swap = (card: Card): Card => ({ ...card, front: card.back, back: card.front,
    front_language: card.back_language, back_language: card.front_language,
    options: { ...card.options, media: { front: card.options?.media?.back, back: card.options?.media?.front },
      assessment: { front: card.options?.assessment?.back, back: card.options?.assessment?.front } } });

  return <>
    <Link to={"/material/" + id}>{t("← Wróć do zestawu", "← Back to set")}</Link>
    <h1 id="page-title" tabIndex={-1}>{t("Edytuj zestaw", "Edit set")}</h1>
    <Link to={"/assistant?" + new URLSearchParams({ source: id, action: "definitions" })}>
      {t("Sugestie definicji, tłumaczeń i wariantów", "Suggest definitions, translations and options")}</Link>
    <section className="panel catalog-form">
      <label>{t("Tytuł", "Title")}<input maxLength={120} value={draft.title}
        onChange={event => change({ ...current.current, title: event.target.value })} onBlur={() => void save()} /></label>
      <label>{t("Opis", "Description")}<textarea maxLength={1000} value={draft.description}
        onChange={event => change({ ...current.current, description: event.target.value })} onBlur={() => void save()} /></label>
      <label>{t("Domyślny język", "Default language")}<select value={draft.language ?? ""} onChange={event =>
        change({ ...current.current, language: (event.target.value || null) as Draft["language"] })}>
        <option value="">{t("Dowolny", "Any")}</option><option>pl</option><option>en</option>
      </select></label>
      <div className="form-actions">
        <button disabled={offline || status === "saving" || status === "conflict" || !draft.title.trim()} onClick={() => void save()}>{t("Zapisz teraz", "Save now")}</button>
        <button disabled={!undo.current.length} onClick={() => { const before = undo.current.pop(); if (before) { redo.current.push(current.current); adopt(before); } }}>{t("Cofnij", "Undo")}</button>
        <button disabled={!redo.current.length} onClick={() => { const after = redo.current.pop(); if (after) { undo.current.push(current.current); adopt(after); } }}>{t("Ponów", "Redo")}</button>
        <span role="status">{status === "saved" ? t("Zapisano.", "Saved.") : status === "saving" ? t("Zapisuję…", "Saving…")
          : status === "conflict" ? t("Konflikt. Zachowano szkic lokalny.", "Conflict. Local draft retained.")
          : status === "error" ? t("Nie udało się zapisać. Został szkic lokalny.", "Could not save. Local draft retained.")
          : t("Zmiany w szkicu.", "Draft changes pending.")}</span>
      </div>
      {storageError && <p role="alert">{t("Przeglądarka nie zapisała lokalnego szkicu.", "The browser could not store the local draft.")}</p>}
      {status === "conflict" && <div className="form-actions">
        <button disabled={offline} onClick={() => void resolveConflict(true)}>{t("Zapisz mój szkic", "Save my draft")}</button>
        <button disabled={offline} onClick={() => void resolveConflict(false)}>{t("Wczytaj zapis serwera", "Load server version")}</button>
      </div>}
    </section>
    <ImportPanel id={id} t={t} apply={(rows, incoming) => {
      if (current.current.rows.length + rows.length > 5000) return false;
      const original = current.current;
      change(incoming && !original.rows.length
        ? { ...incoming, rows } : { ...original, rows: [...original.rows, ...rows] });
      if (rows.length) setPage(Math.floor(original.rows.length / PAGE));
      return true;
    }} />
    <div className="form-actions catalog-actions">
      <button className="primary" onClick={addBlank} disabled={count >= 5000}>{t("Dodaj kartę", "Add card")}</button>
      <button disabled={!chosen.length} onClick={() => change({ ...draft, rows: draft.rows.map(card => chosen.includes(card.id) ? swap(card) : card) })}>
        {t("Odwróć zaznaczone", "Swap selected")}</button>
      <button disabled={!chosen.length} onClick={() => {
        if (window.confirm(t("Usunąć zaznaczone karty ze szkicu?", "Remove the selected cards from the draft?"))) {
          change({ ...draft, rows: draft.rows.filter(card => !chosen.includes(card.id)) }); setChosen([]);
        }
      }}>{t("Usuń zaznaczone", "Remove selected")}</button>
      <button disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>←</button>
      <span>{currentPage + 1} / {pageCount} · {count} {t("kart", "cards")}</span>
      <button disabled={currentPage + 1 === pageCount} onClick={() => setPage(currentPage + 1)}>→</button>
    </div>
    {draft.rows.slice(currentPage * PAGE, (currentPage + 1) * PAGE).map((card, j) => {
      const index = currentPage * PAGE + j;
      return <section className="panel editor-card" key={card.id}>
        <div className="form-actions">
          <label><input type="checkbox" checked={chosen.includes(card.id)} onChange={event =>
            setChosen(event.target.checked ? [...chosen, card.id] : chosen.filter(item => item !== card.id))} /> {index + 1}</label>
          {([-1, 1] as const).map(step => <button key={step} disabled={index + step < 0 || index + step >= count}
            aria-label={step < 0 ? t("Przesuń wyżej", "Move up") : t("Przesuń niżej", "Move down")} onClick={() => {
              const rows = [...draft.rows]; [rows[index], rows[index + step]] = [rows[index + step], rows[index]];
              change({ ...draft, rows }); setPage(Math.floor((index + step) / PAGE));
            }}>{step < 0 ? "↑" : "↓"}</button>)}
          <button disabled={count >= 5000} onClick={() => { const rows = [...draft.rows]; rows.splice(index + 1, 0, { ...card, id: randomUUID() }); change({ ...draft, rows }); }}>
            {t("Duplikuj", "Duplicate")}</button>
          <button onClick={() => editCard(swap(card))}>{t("Odwróć strony", "Swap sides")}</button>
        </div>
        <div className="editor-fields">
          <TextSide side="front" card={card} change={editCard} t={t} onBlur={() => void save()} />
          <TextSide side="back" card={card} change={editCard} t={t} onBlur={() => void save()} onTab={event => {
            if (event.key === "Tab" && !event.shiftKey && index === count - 1 && count < 5000) { event.preventDefault(); addBlank(); }
          }} />
        </div>
        <details><summary>{t("Podpowiedzi i warianty", "Hints and variants")}</summary><div className="editor-fields">
          {(["hint", "explanation"] as const).map(key => <label key={key}>{key === "hint" ? t("Podpowiedź", "Hint") : t("Wyjaśnienie", "Explanation")}
            <textarea maxLength={4000} value={card.options?.[key] ?? ""} onChange={event => editCard({ ...card, options: { ...card.options, [key]: event.target.value } })} /></label>)}
          {(["aliases", "distractors"] as const).map(key => <label key={key}>{key === "aliases" ? t("Aliasy, po jednym w wierszu", "Aliases, one per line")
            : t("Dystraktory, po jednym w wierszu", "Distractors, one per line")}
            <textarea value={(card.options?.[key] ?? []).join("\n")} onChange={event =>
              editCard({ ...card, options: { ...card.options, [key]: event.target.value.split("\n").slice(0, key === "aliases" ? 40 : 20).map(value => value.slice(0, 512)) } })} /></label>)}
        </div></details>
        {(["front", "back"] as const).map(side => <details key={side}><summary>{side === "front" ? t("Multimedia pojęcia", "Term media") : t("Multimedia definicji", "Definition media")}</summary>
          <MediaEditor id={id} value={card.options?.media?.[side] ?? {}} t={t} change={value => {
            const latest = current.current.rows.find(row => row.id === card.id);
            if (latest) editCard({ ...latest, options: { ...latest.options, media: { ...latest.options?.media, [side]: value } } });
          }} /></details>)}
        {(["front", "back"] as const).map(side => <details key={"assessment-" + side}>
          <summary>{side === "front" ? t("Ocenianie pojęcia", "Term grading") : t("Ocenianie definicji", "Definition grading")}</summary>
          <AssessmentEditor key={JSON.stringify(card.options?.assessment?.[side])} value={card.options?.assessment?.[side]} t={t} change={rules => {
            const latest = current.current.rows.find(row => row.id === card.id);
            if (latest) editCard({ ...latest, options: { ...latest.options, assessment: { ...latest.options?.assessment, [side]: rules } } });
          }} />
        </details>)}
      </section>;
    })}
  </>;
}

export function EditorPage({ t, settings, offline }: { t: Translate; settings: Settings; offline: boolean }) {
  const { id = "" } = useParams();
  const result = useQuery({ queryKey: ["editor", id], queryFn: () => api<Version>("editor/" + id), enabled: settings.role === "edit" });
  if (settings.role !== "edit") return <p role="alert">{t("Brak dostępu do edycji.", "Edit access is required.")}</p>;
  if (result.isPending) return <p role="status">{t("Ładowanie edytora…", "Loading editor…")}</p>;
  if (result.isError) return <p role="alert">{t("Nie udało się otworzyć zestawu.", "Could not open the set.")} <button onClick={() => void result.refetch()}>{t("Ponów", "Retry")}</button></p>;
  return <Workspace key={id} id={id} initial={result.data} settings={settings} t={t} offline={offline} />;
}
