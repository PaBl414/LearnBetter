import { BusyIndicator, Status, SaveStatus } from "./pageStatus";
import { randomUUID } from "./uuid";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useParams } from "react-router-dom";
import { api, canRetryCommand, hasFeature, errorMessage, envelope, HttpError, type Settings } from "./api";
import type { Translate } from "./i18n";
import { Rich, type Card, type Draft, type Side } from "./cardMedia";
import { MediaEditor } from "./mediaEditor";
import { ImportPanel } from "./importPanel";
import { mergeEditorDraft, type MergeChoices, type MergeConflict } from "./editorMerge";
import { useUnsavedChanges } from "./unsavedChanges";
import { AssessmentEditor } from "./assessmentEditor";
import { DraftMetrics, headerChanged } from "./draftMetrics";
import { DraftIssueIndex, parsePastedTable, replaceText } from "./draftIssues";
import { setReturnLocation } from "./viewMemory";

type Version = Draft & { revision: number; saved_at?: string };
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

const formulas = [
  ["a⁄b", "$\\frac{", "}{b}$", "a", "Ułamek", "Fraction"],
  ["x²", "$", "^{2}$", "x", "Potęga", "Power"],
  ["x₂", "$", "_{2}$", "x", "Indeks dolny we wzorze", "Subscript in formula"],
  ["→", "$", " \\rightarrow B$", "A", "Strzałka reakcji", "Reaction arrow"],
  ["SO₄²⁻", "$", "^{2-}$", "SO_{4}", "Ładunek jonu", "Ion charge"],
] as const;

function TextSide({ side, card, change, t, onTab, onBlur }: {
  side: Side; card: Card; change: (card: Card) => void; t: Translate;
  onTab?: (event: KeyboardEvent<HTMLTextAreaElement>) => void; onBlur: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewText, setPreviewText] = useState(card[side]);
  useEffect(() => {
    if (!previewOpen) return;
    const timer = window.setTimeout(() => setPreviewText(card[side]), 250);
    return () => clearTimeout(timer);
  }, [card, side, previewOpen]);
  const title = side === "front" ? t("Pojęcie", "Term") : t("Definicja", "Definition");
  function wrap(left: string, right: string, placeholder = "") {
    if (!ref.current) return;
    const { selectionStart: start, selectionEnd: end } = ref.current;
    const text = card[side];
    const inside = text.slice(start, end) || placeholder;
    const next = text.slice(0, start) + left + inside + right + text.slice(end);
    if (next.length > 4000) return;
    change({ ...card, [side]: next });
    requestAnimationFrame(() => { ref.current?.focus(); ref.current?.setSelectionRange(start + left.length, start + left.length + inside.length); });
  }
  return <div className="editor-side">
    <label>{title}<textarea ref={ref} id={card.id + "-" + side} maxLength={4000} rows={3}
      value={card[side]} onChange={event => change({ ...card, [side]: event.target.value })} onBlur={onBlur} onKeyDown={onTab} /></label>
    <div className="format-tools">{tools.map(([symbol, left, right, pl, en]) =>
      <button type="button" key={symbol} title={t(pl, en)} aria-label={t(pl, en)} onMouseDown={event => event.preventDefault()}
        onClick={() => wrap(left, right)}>{symbol}</button>)}
      <button type="button" onMouseDown={event => event.preventDefault()} onClick={() => wrap("ą", "")}>ą</button>
    </div>
    <div className="format-tools" aria-label={t("Szablony wzorów", "Formula templates")}>{formulas.map(([symbol, left, right, value, pl, en]) =>
      <button type="button" key={symbol} title={t(pl, en)} aria-label={t(pl, en)} onMouseDown={event => event.preventDefault()}
        onClick={() => wrap(left, right, value)}>{symbol}</button>)}</div>
    <label>{t("Język", "Language")} <select value={card[side === "front" ? "front_language" : "back_language"] ?? ""}
      onChange={event => change({ ...card, [side === "front" ? "front_language" : "back_language"]: event.target.value || null })}>
      <option value="">{t("Z zestawu", "From set")}</option><option>pl</option><option>en</option>
    </select></label>
    <details onToggle={event => {
      setPreviewOpen(event.currentTarget.open);
      if (event.currentTarget.open) setPreviewText(card[side]);
    }}><summary>{t("Podgląd", "Preview")}</summary>
      {previewOpen && <Rich text={previewText} diagnostics={t} />}
    </details>
  </div>;
}

function conflictValue(value: unknown, t: Translate) {
  if (value === undefined) return t("Brak wartości lub usunięto", "Absent or deleted");
  if (value === null || value === "") return t("Puste", "Empty");
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function ConflictChoice({ conflict, cards, t, selected, change, disabled }: {
  conflict: MergeConflict; cards: Map<string, Card>; t: Translate;
  disabled: boolean; selected?: "local" | "server"; change: (choice: "local" | "server") => void;
}) {
  const labels: Record<string, string> = {
    title: t("Tytuł", "Title"), description: t("Opis", "Description"), language: t("Język zestawu", "Set language"),
    order: t("Kolejność fiszek", "Card order"), front: t("Pytanie", "Question"), back: t("Odpowiedź", "Answer"),
    front_language: t("Język pytania", "Question language"), back_language: t("Język odpowiedzi", "Answer language"),
    options: t("Opcje", "Options"), media: t("Załączniki", "Attachments"), assessment: t("Ocenianie", "Assessment"),
    hint: t("Wskazówka", "Hint"), explanation: t("Wyjaśnienie", "Explanation"),
    aliases: t("Aliasy", "Aliases"), distractors: t("Mylące odpowiedzi", "Distractors"),
  };
  const [scope, id, ...fields] = conflict.path;
  const name = (key: string) => labels[key] ?? key;
  const heading = scope === "card"
    ? [cards.get(id)?.front.slice(0, 100) || t("Fiszka", "Card"),
      fields.length ? fields.map(name).join(" / ") : t("Dodanie, usunięcie lub edycja fiszki", "Added, deleted or edited card")].join(" · ")
    : name(scope);
  const display = (value: unknown) => scope === "order" && Array.isArray(value) ?
    value.map((key, index) => (index + 1) + ". " + (cards.get(key)?.front.slice(0, 100) || t("Pusta fiszka", "Empty card"))).join("\n") :
    conflictValue(value, t);
  return <fieldset className="panel editor-merge-choice" disabled={disabled}>
    <legend>{heading}</legend>
    {conflict.baseKnown && <details>
      <summary>{t("Ostatnia wspólna wersja", "Last common version")}</summary><pre>{display(conflict.base)}</pre>
    </details>}
    {(["local", "server"] as const).map(choice => <div key={choice}>
      <label><input type="radio" name={conflict.key} checked={selected === choice} onChange={() => change(choice)} />
        {choice === "local" ? t("Mój szkic", "My draft") : t("Wersja z serwera", "Server version")}
      </label>
      <pre>{display(conflict[choice])}</pre>
    </div>)}
  </fieldset>;
}

function Workspace({ id, initial, settings, t, offline }: { id: string; initial: Version; settings: Settings; t: Translate; offline: boolean }) {
  const storage = "lernbetter/editor/" + settings.installation_id + "/" + id;
  const [local] = useState(() => readLocal(storage));
  const [draft, setDraft] = useState<Draft>(() => local?.draft ?? draftOf(initial));
  const [status, setStatus] = useState<"saved" | "changed" | "saving" | "error" | "conflict">(
    local && local.revision !== initial.revision ? "conflict" : local ? "changed" : "saved");
  const { hash, state } = useLocation();
  const studyReturn = typeof state?.studyReturn === "string" && /^\/(learn|flashcards)\/[a-f0-9-]{36}$/.test(state.studyReturn)
    ? state.studyReturn : undefined;
  const setReturn=setReturnLocation(state?.setReturn,settings.session_context??settings.installation_id);
  const target = /^#card-([a-f0-9-]{36})(?:-(front|back))?(?:-region-([a-f0-9-]{36}))?$/.exec(hash);
  const targetId = target?.[1];
  const targetSide = target?.[2] ?? "front";
  const targetRegion = target?.[3];
  const [page, setPage] = useState(() => Math.max(0, Math.floor(draft.rows.findIndex(card => card.id === targetId) / PAGE)));
  const [compact, setCompact] = useState(false);
  const lastField = useRef<string>(undefined);
  const addButton = useRef<HTMLButtonElement>(null);
  const [addLimit, setAddLimit] = useState(false);
  const [find, setFind] = useState("");
  const [hit, setHit] = useState<{ id: string; index: number }>();
  const [searchRows, setSearchRows] = useState(draft.rows);
  useEffect(() => {
    const timer = window.setTimeout(() => setSearchRows(draft.rows), 200);
    return () => clearTimeout(timer);
  }, [draft.rows]);
  const matches = useMemo(() => {
    const phrase = find.trim().normalize("NFC").toLowerCase();
    if (!phrase) return [];
    return searchRows.flatMap((card, index) => {
      const side = (["front", "back"] as const).find(side => card[side].normalize("NFC").toLowerCase().includes(phrase));
      return side ? [{ id: card.id, index, side }] : [];
    });
  }, [searchRows, find]);
  const activeHit = matches.find(item => item.id === hit?.id) ??
    matches.find(item => item.index >= (hit?.index ?? 0)) ?? matches[0];
  const hitPosition = activeHit ? matches.indexOf(activeHit) : -1;
  useEffect(() => {
    if (!activeHit || searchRows !== draft.rows) return;
    if (activeHit.id !== hit?.id || activeHit.index !== hit?.index) {
      setPage(Math.floor(activeHit.index / PAGE));
      setHit(activeHit);
    }
  }, [activeHit, hit?.id, hit?.index, searchRows, draft.rows]);
  function moveHit(step: number) {
    if (!matches.length || searchRows !== current.current.rows) return;
    const next = matches[(hitPosition + step + matches.length) % matches.length];
    setHit(next);
    setPage(Math.floor(next.index / PAGE));
  }
  const [chosen, setChosen] = useState<string[]>([]);
  const issueIndex=useRef<DraftIssueIndex|null>(null);
  if(!issueIndex.current)issueIndex.current=new DraftIssueIndex(draft.rows);
  const issues=issueIndex.current.issues;
  const [issuePage, setIssuePage] = useState(0);
  const [paste, setPaste] = useState<{ after: string; rows: string[][] }>();
  const [pasteError, setPasteError] = useState(false);
  const [replacement, setReplacement] = useState("");
  const [replaceScope, setReplaceScope] = useState<"front" | "back" | "both">("both");
  const [onlyChosen, setOnlyChosen] = useState(false);
  const [replacePreview, setReplacePreview] = useState<{ source: Draft; result: ReturnType<typeof replaceText<Card>> }>();
  useEffect(() => setReplacePreview(undefined), [draft, find, replacement, replaceScope, onlyChosen, chosen]);
  const [confirmed, setConfirmed] = useState(() => ({ draft: draftOf(initial), at: initial.saved_at }));
  const [comparison, setComparison] = useState<Version>();
  const [choices, setChoices] = useState<MergeChoices>({});
  const [mergeBusy, setMergeBusy] = useState(false);
  const [mergeError, setMergeError] = useState("");
  const [conflictPage, setConflictPage] = useState(0);
  const mergeRequest = useRef(false);
  const mergeBase = useRef<Draft | null>(local && local.revision !== initial.revision ? null : draftOf(initial));
  const [retryable, setRetryable] = useState(false);
  const [saveError, setSaveError] = useState<unknown>();
  const current = useRef(draft);
  const accepted = useRef(draftOf(initial));
  const metrics = useRef<DraftMetrics<Card> | null>(null);
  if (!metrics.current) { metrics.current = new DraftMetrics(accepted.current.rows); metrics.current.rebuild(draft.rows); }
  const revision = useRef(local?.revision ?? initial.revision);
  const blocked = useRef(status === "conflict");
  const inFlight = useRef(false);
  const retry = useRef<{ serialized: string; command: ReturnType<typeof envelope> } | undefined>(undefined);
  const undo = useRef<Draft[]>([]);
  const redo = useRef<Draft[]>([]);
  const query = useQueryClient();

  function adopt(value: Draft, edited?: number) {
    if (edited === undefined) { if(value.rows!==current.current.rows){metrics.current!.rebuild(value.rows);issueIndex.current!.rebuild(value.rows);} }
    else {metrics.current!.edit(value.rows[edited], edited);issueIndex.current!.edit(value.rows[edited], edited);}
    current.current = value;
    setDraft(value);
    if (blocked.current) { setChoices({}); setConflictPage(0); }
    setStatus(blocked.current ? "conflict" : "changed");
  }
  function change(next: Draft, edited?: number) {
    undo.current = [...undo.current.slice(-99), current.current]; redo.current = []; adopt(next, edited);
  }
  const save = useCallback(async () => {
    if (offline || blocked.current || inFlight.current) return;
    const previousAttempt = retry.current;
    if (!previousAttempt && !metrics.current!.count && !headerChanged(current.current, accepted.current)) {
      try { localStorage.removeItem(storage); } catch { /* Optional recovery of older drafts. */ }
      setStatus("saved");
      return;
    }
    if (!previousAttempt && !current.current.title.trim()) return;
    const attempt = previousAttempt ?? { serialized: JSON.stringify(current.current), command: envelope(settings, revision.current) };
    inFlight.current = true;
    retry.current = attempt;
    setStatus("saving");
    setSaveError(undefined);
    try {
      const sent: Draft = JSON.parse(attempt.serialized);
      const result = await api<{ revision: number; saved_at?: string }>("editor/" + id, { ...attempt.command, draft: sent });
      revision.current = result.revision;
      accepted.current = sent;
      metrics.current = new DraftMetrics(sent.rows);
      metrics.current.rebuild(current.current.rows);
      mergeBase.current = sent;
      const at = result.saved_at ?? new Date().toISOString();
      setConfirmed({ draft: sent, at });
      query.setQueryData<Version>(["editor", id], previous => previous && previous.revision > result.revision
        ? previous : { ...sent, revision: result.revision, saved_at: at });
      retry.current = undefined;
      try { localStorage.removeItem(storage); } catch { /* Optional recovery of older drafts. */ }
      setStatus(!metrics.current!.count && !headerChanged(current.current, accepted.current) ? "saved" : "changed");
      void query.invalidateQueries({ queryKey: ["library"] });
    } catch (error) {
      if (!canRetryCommand(error)) retry.current = undefined;
      blocked.current = error instanceof HttpError && error.code === "editor_revision";
      if (blocked.current) {
        setComparison(undefined);
        setChoices({});
        setMergeError("");
        setConflictPage(0);
      }
      setRetryable(canRetryCommand(error));
      setSaveError(error);
      setStatus(blocked.current ? "conflict" : "error");
    } finally { inFlight.current = false; }
  }, [id, offline, query, settings, storage]);

  useEffect(() => {
    if (offline || (status !== "changed" && !(status === "error" && retryable))) return;
    const timer = window.setTimeout(() => void save(), status === "error" ? 2500 : 500);
    return () => clearTimeout(timer);
  }, [confirmed, draft, offline, retryable, save, status]);

  const changeCount = metrics.current!.count + headerChanged(draft, confirmed.draft);
  const leaving = changeCount > 0 || status === "saving" || Boolean(retry.current);
  useUnsavedChanges(leaving, t("Część zmian może zniknąć po wyjściu. Opuścić edytor?",
    "Some changes may be lost. Leave the editor?"));

  const review = useMemo(() => comparison ? mergeEditorDraft(mergeBase.current, draft, draftOf(comparison), choices)
    : undefined, [comparison, draft, choices]);

  const compare = useCallback(async () => {
    if (offline || mergeRequest.current) return;
    mergeRequest.current = true;
    setMergeBusy(true);
    setMergeError("");
    try {
      setComparison(await api<Version>("editor/" + id));
      setChoices({});
      setConflictPage(0);
    } catch { setMergeError(t("Nie można pobrać wersji z serwera.", "Could not load the server version.")); }
    finally { mergeRequest.current = false; setMergeBusy(false); }
  }, [id, offline, t]);

  const applyComparison = useCallback(async () => {
    if (!comparison || !review || review.conflicts.length || offline || mergeRequest.current) return;
    if (review.draft.rows.length > 5000) {
      setMergeError(t("Po połączeniu zestaw przekroczy 5000 fiszek. Usuń część fiszek ze szkicu i porównaj ponownie.",
        "The merged set would exceed 5,000 cards. Remove some from your draft and compare again."));
      return;
    }
    if (!review.draft.title.trim()) {
      setMergeError(t("Wpisz tytuł zestawu i porównaj ponownie.", "Enter a set title and compare again."));
      return;
    }
    mergeRequest.current = true;
    setMergeBusy(true);
    setMergeError("");
    try {
      const latest = await api<Version>("editor/" + id);
      if (latest.revision !== comparison.revision) {
        setComparison(latest);
        setChoices({});
        setConflictPage(0);
        return;
      }
      if (current.current !== draft) return;
      const serverDraft = draftOf(latest);
      revision.current = latest.revision;
      mergeBase.current = serverDraft;
      accepted.current = serverDraft;
      metrics.current = new DraftMetrics(serverDraft.rows);
      metrics.current.rebuild(review.draft.rows);
      retry.current = undefined;
      blocked.current = false;
      setConfirmed({ draft: serverDraft, at: latest.saved_at });
      query.setQueryData<Version>(["editor", id], previous => previous && previous.revision > latest.revision ? previous : latest);
      undo.current = [serverDraft];
      redo.current = [];
      issueIndex.current!.rebuild(review.draft.rows);
      current.current = review.draft;
      setDraft(review.draft);
      setStatus("changed");
      setComparison(undefined);
    } catch { setMergeError(t("Nie można ponownie sprawdzić wersji zestawu.", "Could not recheck the set revision.")); }
    finally { mergeRequest.current = false; setMergeBusy(false); }
  }, [comparison, draft, id, offline, query, review, t]);

  useEffect(() => {
    if (status === "conflict" && !comparison && !mergeError && !mergeBusy) void compare();
  }, [compare, comparison, mergeBusy, mergeError, status]);

  useEffect(() => {
    if (status === "conflict" && review && !review.conflicts.length && !Object.keys(choices).length && !mergeError && !mergeBusy)
      void applyComparison();
  }, [applyComparison, choices, mergeBusy, mergeError, review, status]);

  const fullReview = useMemo(() => comparison ? mergeEditorDraft(mergeBase.current, draft, draftOf(comparison), {}) : undefined,
    [comparison, draft]);
  const conflictCards = comparison ?
    new Map([...(mergeBase.current?.rows ?? []), ...comparison.rows, ...draft.rows].map(card => [card.id, card])) : undefined;

  useLayoutEffect(() => {
    if (!targetId) return;
    const index = current.current.rows.findIndex(card => card.id === targetId);
    if (index < 0) return;
    setPage(Math.floor(index / PAGE));
    const frame = requestAnimationFrame(() => {
      const field = (targetRegion && document.getElementById("recall-definition-" + targetRegion)) ||
        document.getElementById(targetId + "-" + targetSide);
      field?.focus({ preventScroll: true });
      field?.scrollIntoView({ block: "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [targetId, targetSide, targetRegion]);

  const count = draft.rows.length;
  const pageCount = Math.max(1, Math.ceil(count / PAGE));
  const currentPage = Math.min(page, pageCount - 1);
  function addBlank() {
    if (current.current.rows.length >= 5000) { setAddLimit(true); return; }
    setAddLimit(false);
    const row = blank();
    const rows = [...current.current.rows, row];
    change({ ...current.current, rows });
    setPage(Math.floor((rows.length - 1) / PAGE));
    requestAnimationFrame(() => document.getElementById(row.id + "-front")?.focus());
  }
  function editCard(card: Card) {
    const index = current.current.rows.findIndex(item => item.id === card.id);
    if (index < 0) return;
    const rows = current.current.rows.slice(); rows[index] = card;
    change({ ...current.current, rows }, index);
  }
  const swap = (card: Card): Card => ({ ...card, front: card.back, back: card.front,
    front_language: card.back_language, back_language: card.front_language,
    options: { ...card.options, media: { front: card.options?.media?.back, back: card.options?.media?.front },
      assessment: { front: card.options?.assessment?.back, back: card.options?.assessment?.front } } });

  return <>
    <Link to={setReturn?.pathname==="/material/"+id?setReturn:studyReturn ?? (typeof state?.backTo === "string" ? state.backTo : "/material/" + id)}
      state={setReturn?.pathname==="/material/"+id?{setReturn:state.setReturn}:undefined}>
      {studyReturn ? t("Wróć do sesji", "Back to the session") : typeof state?.backTo === "string" ? t("← Wróć do wyników", "← Back to results") : t("← Wróć do zestawu", "← Back to set")}
    </Link>
    <h1 id="page-title" tabIndex={-1}>{t("Edytuj zestaw", "Edit set")}</h1>
    {targetId && !draft.rows.some(card => card.id === targetId) &&
      <p role="status">{t("Ta fiszka nie jest już dostępna w zestawie.", "This card is no longer available in the set.")}</p>}
    {hasFeature(settings.capabilities, "assistant") && <Link to={"/assistant?" + new URLSearchParams({ source: id, action: "definitions" })}>
      {t("Sugestie definicji, tłumaczeń i wariantów", "Suggest definitions, translations and options")}</Link>}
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
        <button className="primary" disabled={offline || status === "saving" || status === "conflict" || !draft.title.trim()} aria-busy={status==="saving"} onClick={() => void save()}>{t("Zapisz teraz", "Save now")}<BusyIndicator active={status==="saving"}/></button>
        <button disabled={!undo.current.length} onClick={() => { const before = undo.current.pop(); if (before) { redo.current.push(current.current); adopt(before); } }}>{t("Cofnij", "Undo")}</button>
        <button disabled={!redo.current.length} onClick={() => { const after = redo.current.pop(); if (after) { undo.current.push(current.current); adopt(after); } }}>{t("Ponów", "Redo")}</button>
        <SaveStatus t={t} phase={status==="saved"?"saved":status==="saving"?"sending":status==="conflict"?"conflict":status==="error"?"unknown":"memory"} error={saveError}/>
      </div>
      <p>{t("Niezapisane zmiany", "Unsaved changes")} · {changeCount}
        {confirmed.at && " · " + t("Ostatni zapis", "Last save") + " " +
          new Date(confirmed.at).toLocaleString(settings.global.language)}</p>
      {offline && leaving && <p role="alert">{t("Brak połączenia. Pozostaw tę kartę otwartą do potwierdzenia zapisu.",
        "Offline. Keep this tab open until the save is confirmed.")}</p>}
      {status === "conflict" && <section aria-label={t("Porównanie zmian", "Compare changes")}>
        {mergeBusy && <p role="status">{t("Sprawdzam wersje zestawu…", "Checking set versions…")}</p>}
        {mergeError && <p role="alert">{mergeError}</p>}
        {fullReview && conflictCards && fullReview.conflicts.length > 0 && <>
          <p>{t("Pozostało wyborów", "Choices remaining")} · {review?.conflicts.length ?? 0}</p>
          {fullReview.conflicts.slice(conflictPage * 20, (conflictPage + 1) * 20).map(conflict =>
            <ConflictChoice key={conflict.key} conflict={conflict} cards={conflictCards} t={t}
              selected={choices[conflict.key]} disabled={mergeBusy} change={choice => setChoices(previous => ({ ...previous, [conflict.key]: choice }))} />)}
          <div className="form-actions">
            {conflictPage > 0 && <button onClick={() => setConflictPage(page => page - 1)}>{t("Poprzednie różnice", "Previous differences")}</button>}
            {(conflictPage + 1) * 20 < fullReview.conflicts.length && <button onClick={() => setConflictPage(page => page + 1)}>
              {t("Następne różnice", "Next differences")}</button>}
            <button disabled={offline || mergeBusy || !!review?.conflicts.length} onClick={() => void applyComparison()}>
              {t("Połącz i zapisz", "Merge and save")}</button>
          </div>
        </>}
        {mergeError && <button disabled={offline || mergeBusy} onClick={() => void compare()}>{t("Porównaj ponownie", "Compare again")}</button>}
      </section>}
    </section>
    <ImportPanel id={id} t={t} existing={draft.rows} apply={(rows, updates, incoming) => {
      const original = current.current;
      if (original.rows.length + rows.length > 5000) return "limit";
      const existing = new Map(original.rows.map(card => [card.id, card]));
      for (const { card } of updates) {
        const latest = existing.get(card.id);
        if (!latest || latest.front !== card.front || latest.back !== card.back) return "changed";
      }
      const replacements = new Map(updates.map(({ card, back }) => [card.id, back]));
      const next = original.rows.map(card => replacements.has(card.id) ? { ...card, back: replacements.get(card.id)! } : card);
      change(incoming && !original.rows.length
        ? { ...incoming, rows } : { ...original, rows: [...next, ...rows] });
      if (rows.length) setPage(Math.floor(original.rows.length / PAGE));
    }} />
    <div className="form-actions catalog-actions">
      <button ref={addButton} className="primary" onClick={addBlank} disabled={count >= 5000}>{t("Dodaj kartę", "Add card")}</button>
      <button disabled={!chosen.length} onClick={() => change({ ...draft, rows: draft.rows.map(card => chosen.includes(card.id) ? swap(card) : card) })}>
        {t("Odwróć zaznaczone", "Swap selected")}</button>
      <button disabled={!chosen.length} onClick={() => {
        if (window.confirm(t("Usunąć zaznaczone karty ze szkicu?", "Remove the selected cards from the draft?"))) {
          const rows = draft.rows.filter(card => !chosen.includes(card.id));
          const field = lastField.current;
          const previousIndex = draft.rows.findIndex(card => field === card.id + "-front" || field === card.id + "-back");
          change({ ...draft, rows }); setChosen([]);
          if (previousIndex >= 0 && chosen.includes(draft.rows[previousIndex].id)) {
            const next = draft.rows.slice(previousIndex + 1).find(card => !chosen.includes(card.id)) ??
              draft.rows.slice(0, previousIndex).reverse().find(card => !chosen.includes(card.id));
            if (next) {
              setPage(Math.floor(rows.indexOf(next) / PAGE));
              const side = field?.endsWith("-back") ? "back" : "front";
              requestAnimationFrame(() => document.getElementById(next.id + "-" + side)?.focus());
            } else {
              lastField.current = undefined;
              requestAnimationFrame(() => addButton.current?.focus());
            }
          }
        }
      }}>{t("Usuń zaznaczone", "Remove selected")}</button>
      <button disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>←</button>
      <span>{currentPage + 1} / {pageCount} · {count} {t("kart", "cards")}</span>
      <button disabled={currentPage + 1 === pageCount} onClick={() => setPage(currentPage + 1)}>→</button>
    </div>
    <div className="form-actions editor-find">
      <label>{t("Znajdź kartę", "Find a card")} <input type="search" value={find} onChange={event => {
        setHit(undefined); setFind(event.target.value);
      }} onKeyDown={event => {
        if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
        event.preventDefault();
        moveHit(event.shiftKey ? -1 : 1);
      }} /></label>
      {find.trim() && <span role="status">{activeHit
        ? `${hitPosition + 1} ${t("z", "of")} ${matches.length}` : t("Brak trafień", "No matches")}</span>}
      <button disabled={!activeHit || searchRows !== draft.rows} onClick={() => moveHit(-1)}>{t("Poprzednie trafienie", "Previous match")}</button>
      <button disabled={!activeHit || searchRows !== draft.rows} onClick={() => moveHit(1)}>{t("Następne trafienie", "Next match")}</button>
      <button disabled={!activeHit || searchRows !== draft.rows} onClick={() => {
        if (!activeHit || searchRows !== current.current.rows) return;
        setPage(Math.floor(activeHit.index / PAGE));
        requestAnimationFrame(() => document.getElementById(activeHit.id + "-" + activeHit.side)?.focus());
      }}>{t("Edytuj wynik", "Edit match")}</button>
    </div>
    <details className="panel"><summary>{t("Problemy w szkicu", "Draft issues")} · {issues.length}</summary>
      <p>{t("Ostrzeżenia nie blokują zapisu szkicu. Niepełne fiszki nie są dostępne do nauki.", "Warnings do not block draft saving. Incomplete cards are unavailable for study.")}</p>
      {issues.slice(Math.min(issuePage, Math.max(0, Math.ceil(issues.length/20)-1))*20, (Math.min(issuePage, Math.max(0, Math.ceil(issues.length/20)-1))+1)*20).map(issue => <div key={issue.id} className="form-actions">
        <button onClick={() => { setPage(Math.floor(issue.index/PAGE)); requestAnimationFrame(() => { const field=document.getElementById(issue.id+"-"+issue.side); field?.focus(); field?.scrollIntoView({block:"center"}); }); }}>
          {issue.index+1} · {issue.kind === "missing" ? t("Brak tekstu", "Missing text") : issue.kind === "duplicate" ? t("Duplikat", "Duplicate") : t("Różne definicje pojęcia", "Different definitions for term")}</button>
      </div>)}
      <div className="form-actions"><button disabled={!issuePage} onClick={() => setIssuePage(Math.max(0,issuePage-1))}>←</button><button disabled={(issuePage+1)*20>=issues.length} onClick={() => setIssuePage(issuePage+1)}>→</button></div>
    </details>
    <details className="panel"><summary>{t("Znajdź i zamień", "Find and replace")}</summary>
      <label>{t("Zamień na", "Replace with")} <input value={replacement} onChange={event => setReplacement(event.target.value)} /></label>
      <label>{t("Zakres", "Scope")} <select value={replaceScope} onChange={event => setReplaceScope(event.target.value as typeof replaceScope)}>
        <option value="both">{t("Obie strony", "Both sides")}</option><option value="front">{t("Pojęcia", "Terms")}</option><option value="back">{t("Definicje", "Definitions")}</option></select></label>
      <label><input type="checkbox" checked={onlyChosen} onChange={event => setOnlyChosen(event.target.checked)} />{t("Tylko zaznaczone", "Selected only")}</label>
      <button disabled={!find || (onlyChosen&&!chosen.length)} onClick={() => setReplacePreview({source:draft,result:replaceText(draft.rows,find,replacement,replaceScope,onlyChosen?new Set(chosen):undefined)})}>{t("Podgląd zamiany", "Preview replacement")}</button>
      {replacePreview && <><p>{replacePreview.result.cards} {t("kart", "cards")} · {replacePreview.result.hits} {t("trafień", "matches")}. {t("Zmiana tekstu aktualizuje rewizję wiedzy.", "Changing text updates the knowledge revision.")}</p>
        {replacePreview.result.changes.slice(0,20).map(item=><p key={item.id+item.side}><del>{item.before}</del> → <ins>{item.after}</ins></p>)}
        {replacePreview.result.tooLong && <p role="alert">{t("Tekst przekroczył 4000 znaków.", "Text exceeds 4000 characters.")}</p>}
        <button disabled={!replacePreview.result.cards||replacePreview.result.tooLong||replacePreview.source!==draft} onClick={()=>{if(current.current===replacePreview.source)change({...draft,rows:replacePreview.result.rows});setReplacePreview(undefined);}}>{t("Zastosuj zamianę", "Apply replacement")}</button></>}
    </details>
    {pasteError && <p role="alert">{t("Tabela jest nieprawidłowa lub przekracza limit. Użyj formularza importu.", "Invalid table or limit exceeded. Use the import form.")}</p>}
    {paste && <section className="panel"><h2>{t("Wstaw po bieżącej karcie", "Insert after current card")}</h2><p>{paste.rows.length} {t("wierszy", "rows")} · {paste.rows.filter(row=>row.some(value=>!value.trim())).length} {t("niepełnych", "incomplete")}</p>
      {paste.rows.slice(0,5).map((row,i)=><p key={i}>{row.join(" | ")}</p>)}
      <button disabled={count+paste.rows.length>5000} onClick={()=>{const base=current.current;const index=base.rows.findIndex(card=>card.id===paste.after);if(index<0||base.rows.length+paste.rows.length>5000){setPasteError(true);setPaste(undefined);return;}const rows=[...base.rows];rows.splice(index+1,0,...paste.rows.map(([front,back])=>({id:randomUUID(),front,back})));change({...base,rows});setPage(Math.floor((index+1)/PAGE));setPaste(undefined);}}>{t("Wstaw", "Insert")}</button>
      <button onClick={()=>setPaste(undefined)}>{t("Anuluj", "Cancel")}</button></section>}
    <label>{t("Widok edytora", "Editor view")} <select value={compact ? "table" : "full"} onChange={event => {
      setCompact(event.target.value === "table");
      if (lastField.current) requestAnimationFrame(() => {
        (document.getElementById(lastField.current ?? "") ?? addButton.current)?.focus();
      });
    }}>
      <option value="full">{t("Pełny", "Full")}</option><option value="table">{t("Tabela", "Table")}</option>
    </select></label>
    {addLimit && <p role="status">{t("Limit to 5000 kart.", "The limit is 5000 cards.")}</p>}
    <div onFocusCapture={event => {
      if (event.target instanceof HTMLTextAreaElement && event.target.id) lastField.current = event.target.id;
    }}>
    {draft.rows.slice(currentPage * PAGE, (currentPage + 1) * PAGE).map((card, j) => {
      const index = currentPage * PAGE + j;
      if (compact) return <div className="panel compact-card" data-selected={chosen.includes(card.id)} data-card-id={card.id} data-find-hit={activeHit?.id === card.id || undefined} key={card.id}>
        <label className="editor-row-number"><input type="checkbox" checked={chosen.includes(card.id)} onChange={event =>
          setChosen(event.target.checked ? [...chosen, card.id] : chosen.filter(item => item !== card.id))} /> <span>{t("Karta", "Card")} {index + 1}</span></label>
        {(["front", "back"] as const).map(side => <label key={side}>
          {side === "front" ? t("Pojęcie", "Term") : t("Definicja", "Definition")}
          <textarea id={card.id + "-" + side} rows={2} maxLength={4000} value={card[side]}
            onPaste={event => {const text=event.clipboardData.getData("text/plain");if(!text.includes("\t")||!/[\r\n]/.test(text))return;const rows=parsePastedTable(text);if(rows?.length===1)return;event.preventDefault();setPaste(undefined);const invalid=!rows||!rows.length||rows.length+count>5000||rows.some(row=>row.length!==2||row.some(value=>value.length>4000));setPasteError(invalid);if(!invalid&&rows)setPaste({after:card.id,rows});}}
            onChange={event => editCard({ ...card, [side]: event.target.value })} onBlur={() => void save()}
            onKeyDown={event => {
              if (side === "back" && index === count - 1 && event.key === "Enter" &&
                  event.ctrlKey && !event.repeat && !event.nativeEvent.isComposing) {
                event.preventDefault();
                addBlank();
              }
            }} />
        </label>)}
      </div>;
      return <section className="panel editor-card" data-selected={chosen.includes(card.id)} data-card-id={card.id} data-find-hit={activeHit?.id === card.id || undefined} key={card.id}>
        <div className="form-actions">
          <label className="editor-row-number"><input type="checkbox" checked={chosen.includes(card.id)} onChange={event =>
            setChosen(event.target.checked ? [...chosen, card.id] : chosen.filter(item => item !== card.id))} /> <span>{t("Karta", "Card")} {index + 1}</span></label>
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
        {(["front", "back"] as const).map(side => <details key={side} open={targetRegion && targetId === card.id && targetSide === side ? true : undefined}><summary>{side === "front" ? t("Multimedia pojęcia", "Term media") : t("Multimedia definicji", "Definition media")}</summary>
          <MediaEditor id={id} initialRegion={targetId === card.id && side === targetSide ? targetRegion : undefined} value={card.options?.media?.[side] ?? {}} t={t} change={value => {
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
    </div>
  </>;
}

export function EditorPage({ t, settings, offline }: { t: Translate; settings: Settings; offline: boolean }) {
  const { id = "" } = useParams();
  const result = useQuery({ queryKey: ["editor", id], queryFn: () => api<Version>("editor/" + id), enabled: settings.role === "edit" });
  if (settings.role !== "edit") return <p role="alert">{t("Brak dostępu do edycji.", "Edit access is required.")}</p>;
  if (result.isPending && !result.data) return <Status t={t} variant="list"/>;
  if (!result.data) return <p role="alert">{t("Nie udało się otworzyć zestawu.", "Could not open the set.")} <button onClick={() => void result.refetch()}>{t("Ponów", "Retry")}</button></p>;
  return <Workspace key={id} id={id} initial={result.data} settings={settings} t={t} offline={offline} />;
}
