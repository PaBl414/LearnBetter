import { ImportSample } from "./importSample";
import { lineRange } from "./draftIssues";
import { randomUUID } from "./uuid";
import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "./api";
import type { Translate } from "./i18n";
import { fileBase64, type Card, type Draft } from "./cardMedia";

type Profile = "columns" | "numbered";
type PreviewRow = { front: string; back: string; line?:number; front_without_number?: string };
type SetMatch = { id: string; title: string };
type LibraryMatches = Record<string, { exact: Record<string, SetMatch>; examples: Record<string, SetMatch> }>;
export type ImportUpdate = { card: Card; back: string };
type ImportResult = { rows?: (PreviewRow & {line: number})[];
  issues?: {line: number; kind: string; text?: string}[]; delimiter?: string; needs_delimiter?: boolean;
  library_matches?: LibraryMatches; sheets?: string[]; set?: Draft; media_count?: number; estimated_bytes?: number };
type ImportRequest = {
  kind: string; profile: Profile; content: string; delimiter: string; records: string | null; encoding: string; sheet: string | null;
  front: number; back: number; header: boolean; scan_library: boolean;
};

export function ImportPanel({ id, t, existing, apply }: {
  id: string; t: Translate; existing: Card[];
  apply: (rows: Card[], updates: ImportUpdate[], set?: Draft) => "limit" | "changed" | undefined;
}) {
  const [file, setFile] = useState<File>();
  const [kind, setKind] = useState("text");
  const [profile, setProfile] = useState<Profile>("columns");
  const [removeNumbers, setRemoveNumbers] = useState(false);
  const [choices, setChoices] = useState<Record<number, string>>({});
  const [visibleMatches, setVisibleMatches] = useState(20);
  const [issuePage,setIssuePage]=useState(0);
  const pastedInput=useRef<HTMLTextAreaElement>(null);
  function fixLine(line:number) {const field=pastedInput.current;if(!field)return;field.focus();if(profile==="numbered"){const [start,end]=lineRange(field.value,line);field.setSelectionRange(start,end);} }
  const [sheet, setSheet] = useState("");
  const [request, setRequest] = useState<ImportRequest>();
  const [preview, setPreview] = useState<ImportResult>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputRevision = useRef(0);
  function invalidated() {
    inputRevision.current += 1;
    setPreview(undefined);
    setRequest(undefined);
    setRemoveNumbers(false);
    setChoices({});
    setVisibleMatches(20);
    setIssuePage(0);
    setError("");
  }
  async function inspect(form: HTMLFormElement) {
    const data = new FormData(form);
    const pasted = String(data.get("paste") ?? "");
    const source = file ?? new Blob([pasted], { type: "text/plain;charset=utf-8" });
    if (!source.size || source.size > 48 * 1024 * 1024) { setError(t("Wybierz dane do 48 MiB.", "Provide data up to 48 MiB.")); return; }
    setBusy(true); invalidated();
    const revision = inputRevision.current;
    try {
      const current = {
        kind, profile, content: await fileBase64(source), delimiter: String(data.get("delimiter") ?? "\t"),
        records: String(data.get("records") ?? "") || null, encoding: file ? String(data.get("encoding") ?? "utf-8-sig") : "utf-8-sig",
        sheet: sheet || null, front: Number(data.get("front") ?? 1) - 1, back: Number(data.get("back") ?? 2) - 1,
        header: data.get("header") === "on", scan_library: data.get("scan_library") === "on",
      };
      const result = await api<ImportResult>("editor/" + id + "/import", current);
      if (revision === inputRevision.current) {
        setRequest(current);
        setPreview(result);
      }
    } catch {
      if (revision === inputRevision.current)
        setError(t("Nie udało się odczytać danych. Sprawdź format i ustawienia.", "Could not read the data. Check the format and options."));
    }
    finally { setBusy(false); }
  }
  const target = useMemo(() => {
    const groups = new Map<string, Card[]>();
    for (const card of existing) {
      if (!groups.has(card.front)) groups.set(card.front, []);
      groups.get(card.front)!.push(card);
    }
    return groups;
  }, [existing]);

  const numbered = profile === "numbered";
  const canRemoveNumbers = Boolean(preview?.rows?.some(row => row.front_without_number !== undefined));
  const previewRows: PreviewRow[] = preview?.set?.rows ?? preview?.rows ?? [];
  const seen = new Map<string, Set<string>>();
  const entries = previewRows.map((row, index) => {
    const front = (removeNumbers ? row.front_without_number : undefined) ?? row.front;
    const complete = !!(front.trim() && row.back.trim());
    const answers = seen.get(front);
    const batch = complete && !!answers?.has(row.back);
    const batchOther = complete && (answers?.size ?? 0) > Number(batch);
    if (complete) {
      if (answers) answers.add(row.back);
      else seen.set(front, new Set([row.back]));
    }
    const candidates = front.trim() && row.back.trim() ? target.get(front) ?? [] : [];
    const exact = candidates.some(card => card.back === row.back);
    const matches = preview?.library_matches;
    const library = matches && Object.hasOwn(matches, front) ? matches[front] : undefined;
    const libraryExact = library && Object.hasOwn(library.exact, row.back) ? library.exact[row.back] : undefined;
    const libraryOther = library && Object.entries(library.examples).find(([answer]) => answer !== row.back);
    const action = choices[index] ?? (batch || exact || libraryExact ? "skip" : "add");
    return { row, index, front, batch, batchOther, candidates, exact, libraryExact, libraryOther, action };
  });
  const conflicts = entries.filter(entry => entry.candidates.length || entry.batch || entry.batchOther || entry.libraryExact || entry.libraryOther || choices[entry.index]);
  const additions = entries.filter(entry => entry.action === "add");
  const replacements = entries.filter(entry => entry.action !== "add" && entry.action !== "skip");

  async function add() {
    if (!request || !preview || busy || !(additions.length || replacements.length)) return;
    const updates: ImportUpdate[] = [];
    const selected = new Set<string>();
    for (const entry of replacements) {
      const card = entry.candidates.find(item => item.id === entry.action);
      if (!card || selected.has(card.id)) {
        setError(t("Wybierz każdą aktualizowaną fiszkę tylko raz spośród aktualnych dopasowań.",
          "Choose each card to update only once from the current matches."));
        return;
      }
      selected.add(card.id);
      updates.push({ card, back: entry.row.back });
    }
    if (existing.length + additions.length > 5000) {
      setError(t("Łączny limit to 5000 kart.", "The total limit is 5000 cards."));
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (preview.set && preview.media_count && additions.length) {
        await api<ImportResult>("editor/" + id + "/import", { ...request, apply: true,
          selected_rows: additions.map(entry => entry.index) });
      }
      const rows = additions.map(({ index, front, row }) => preview.set?.rows[index] ??
        { id: randomUUID(), front, back: row.back });
      const failure = apply(rows, updates, preview.set);
      if (!failure) { invalidated(); setFile(undefined); }
      else setError(failure === "changed" ? t("Docelowa fiszka zmieniła się. Sprawdź dopasowania ponownie.",
        "A target card changed. Review the matches again.") : t("Łączny limit to 5000 kart.", "The total limit is 5000 cards."));
    } catch (error) { setError(errorMessage(error, t, true) ?? t("Nie udało się dodać danych.", "Could not add the data.")); }
    finally { setBusy(false); }
  }

  return <details className="panel"><summary>{t("Importuj karty", "Import cards")}</summary>
    <form className="catalog-form" onChange={invalidated} onSubmit={event => { event.preventDefault(); void inspect(event.currentTarget); }}>
      <label>{t("Plik CSV, TSV, TXT, XLSX lub LBSET", "CSV, TSV, TXT, XLSX or LBSET file")}
        <input type="file" key={file ? "selected" : "empty"} accept=".csv,.tsv,.txt,.xlsx,.lbset" onChange={event => {
          const selected = event.target.files?.[0];
          setFile(selected); setSheet("");
          setKind(selected?.name.toLowerCase().endsWith(".xlsx") ? "xlsx" : selected?.name.toLowerCase().endsWith(".lbset") ? "lbset" : "text");
        }} /></label>
      {file && <span>{file.name} <button type="button" onClick={() => { setFile(undefined); setKind("text"); setSheet(""); invalidated(); }}>{t("Usuń plik", "Clear file")}</button></span>}
      {!file && <label>{t("Wklej pary lub tekst z eksportu Quizleta", "Paste pairs or your Quizlet text export")}<textarea ref={pastedInput} name="paste" rows={6} /></label>}
      {kind !== "lbset" && <label>{t("Format importu", "Import format")}
        <select value={profile} onChange={event => setProfile(event.target.value as Profile)}>
          <option value="columns">{t("Kolumny", "Columns")}</option>
          <option value="numbered">{t("1. pytanie | odpowiedź", "1. question | answer")}</option>
        </select>
      </label>}
      {kind === "text" && <>
        <label>{t("Separator pól", "Field delimiter")}<select name="delimiter" key={profile + (file?.name ?? "")}
          defaultValue={numbered ? "auto" : file?.name.toLowerCase().endsWith(".csv") ? "," : "\t"}>
          {numbered && <option value="auto">{t("Wykryj z próbki", "Detect from sample")}</option>}
          <option value={"\t"}>{t("Tabulator", "Tab")}</option><option value=",">{t("Przecinek", "Comma")}</option>
          <option value=";">{t("Średnik", "Semicolon")}</option><option value="|">|</option>
        </select></label>
        {numbered
          ? <p>{t('Wpisz jedną fiszkę w wierszu. Jeśli separator występuje w treści, użyj cudzysłowu, np. 1. "A | B" | odpowiedź.',
            'Enter one card per line. Quote text that contains the separator, e.g. 1. "A | B" | answer.')}</p>
          : <label>{t("Własny separator rekordów (opcjonalnie)", "Custom record separator (optional)")}<input name="records" maxLength={8} /></label>}
        {file && <label>{t("Kodowanie", "Encoding")}<select name="encoding">
          <option value="utf-8-sig">UTF-8</option><option value="cp1250">Windows-1250</option>
          <option value="utf-16">UTF-16</option><option value="iso8859-2">ISO-8859-2</option>
        </select></label>}
      </>}
      {kind !== "lbset" && <div className="form-actions">
        {(!numbered || kind === "xlsx") && <>
          <label>{t("Kolumna pojęcia", "Term column")}<input name="front" type="number" min="1" max="256" defaultValue="1" required /></label>
          <label>{t("Kolumna definicji", "Definition column")}<input name="back" type="number" min="1" max="256" defaultValue="2" required /></label>
        </>}
        <label><input type="checkbox" name="header" /> {t("Pomiń nagłówek", "Skip header")}</label>
      </div>}
      {kind === "xlsx" && <label>{t("Arkusz (puste pole = pierwszy)", "Worksheet (blank = first)")}
        <input value={sheet} onChange={event => setSheet(event.target.value)} list="sheet-names" /><datalist id="sheet-names">
          {preview?.sheets?.map(item => <option value={item} key={item} />)}
        </datalist>
      </label>}
      <label><input type="checkbox" name="scan_library" /> {t("Sprawdź też pozostałe zestawy w bibliotece",
        "Also check the rest of the library")}</label>
      <button disabled={busy}>{t("Sprawdź i pokaż podgląd", "Check and preview")}</button>
    </form>
    {preview && <section>
      {preview.needs_delimiter && <p role="status">{t("Nie udało się rozpoznać separatora. Wybierz go ręcznie i ponów podgląd.",
        "The separator could not be detected. Select it manually and preview again.")}</p>}
      {canRemoveNumbers && <label><input type="checkbox" checked={removeNumbers}
        onChange={event => { setRemoveNumbers(event.target.checked); setChoices({}); }} /> {t("Usuń numerację przy dodawaniu", "Remove numbering when adding")}</label>}
      <p>{preview.set?.rows.length ?? preview.rows?.length ?? 0} {t("wierszy", "rows")}</p>
      {preview.estimated_bytes !== undefined && <p>{t("Szacowany przyrost", "Estimated growth")} · {preview.estimated_bytes.toLocaleString()} B</p>}
      {preview.sheets?.length ? <p>{t("Arkusze", "Worksheets")}: {preview.sheets.join(", ")}</p> : null}
      {!!preview.issues?.length && <ul className="import-issues">{preview.issues.slice(issuePage*20,issuePage*20+20).map((item, index) => <li key={index}>
        {t("Wiersz", "Row")} {item.line} · {item.kind === "length" ? t("za długi, pominięty", "too long, skipped")
          : item.kind === "duplicate" ? t("powtórzenie", "duplicate")
          : item.kind === "ambiguous" ? t("popraw podział na pytanie i odpowiedź. Wiersz zostanie pominięty",
            "fix the split between question and answer. This row will be skipped")
          : t("niepełna karta, trafi do szkicu", "incomplete card, kept as a draft")}
        {item.text && <div><code>{item.text}</code></div>}{!file&&<button type="button" onClick={()=>fixLine(item.line)}>{t("Popraw dane", "Fix input")}</button>}</li>)}</ul>}
      {(preview.issues?.length??0)>20&&<div className="form-actions"><button type="button" disabled={issuePage===0} onClick={()=>setIssuePage(page=>page-1)}>{t("Poprzednie błędy", "Previous issues")}</button><span>{issuePage+1}/{Math.ceil(preview.issues!.length/20)}</span><button type="button" disabled={(issuePage+1)*20>=preview.issues!.length} onClick={()=>setIssuePage(page=>page+1)}>{t("Następne błędy", "Next issues")}</button></div>}
      <ImportSample rows={previewRows.slice(0,5).map(row=>({...row,front:(removeNumbers?row.front_without_number:undefined)??row.front}))} total={previewRows.length}
        delimiter={preview.delimiter??(request?.kind==="text"?request.delimiter:null)} lineKind={request?.kind==="text"&&request.profile==="columns"?"record":"line"} t={t}/>
      {conflicts.length > 0 && <section>
        <h3>{t("Powtórzenia i wspólne pytania", "Duplicates and shared questions")}</h3>
        <p>{t("Aktualizacja zmienia odpowiedź wybranej fiszki w tym zestawie.", "Updating changes the answer of the selected card in this set.")}</p>
        <ol>{conflicts.slice(0, visibleMatches).map(entry => <li key={entry.index}>
          <div>{entry.front} — {entry.row.back}</div>
          {entry.batchOther && <div>{t("To samo pytanie, inna odpowiedź w imporcie", "Same question, different answer in the import")}</div>}
          {entry.batch && <div>{t("Identyczna para w imporcie", "Identical pair in the import")}</div>}
          {entry.exact && <div>{t("Identyczna para w tym zestawie", "Identical pair in this set")}</div>}
          {entry.candidates.some(card => card.back !== entry.row.back) &&
            <div>{t("To samo pytanie, inna odpowiedź w tym zestawie", "Same question, different answer in this set")}</div>}
          {entry.libraryExact && <div>{t("Identyczna para w zestawie", "Identical pair in set")} · {
            <Link to={"/material/" + entry.libraryExact.id}>{entry.libraryExact.title}</Link>}</div>}
          {entry.libraryOther && <div>{t("Inna odpowiedź w zestawie", "Different answer in set")} · {
            <Link to={"/material/" + entry.libraryOther[1].id}>{entry.libraryOther[1].title}</Link>} · {entry.libraryOther[0]}</div>}
          <label>{t("Co zrobić z tą fiszką?", "What should happen to this card?")}
            <select value={entry.action} disabled={busy} onChange={event => {
              const action = event.target.value;
              setChoices(previous => ({ ...previous, [entry.index]: action }));
            }}>
              <option value="skip">{t("Pomiń", "Skip")}</option>
              <option value="add">{t("Dodaj osobną fiszkę", "Add as a separate card")}</option>
              {replacements.some(item => item.index === entry.index) && !entry.candidates.some(card => card.id === entry.action) &&
                <option value={entry.action} disabled>{t("Wybrana fiszka się zmieniła", "Selected card changed")}</option>}
              {entry.candidates.map((card, index) => <option key={card.id} value={card.id}>
                {t("Zaktualizuj odpowiedź", "Update the answer")} · {index + 1} · {card.back.slice(0, 100)}
              </option>)}
            </select>
          </label>
        </li>)}</ol>
        {visibleMatches < conflicts.length && <button type="button" onClick={() => setVisibleMatches(count => count + 20)}>
          {t("Pokaż więcej dopasowań", "Show more matches")}
        </button>}
      </section>}
      <p role="status">{t("Nowe", "New")} · {additions.length} · {t("Aktualizowane", "Updated")} · {replacements.length} · {
        t("Pomijane", "Skipped")} · {entries.length - additions.length - replacements.length}</p>
      <div className="form-actions"><button className="primary" disabled={busy || !(additions.length || replacements.length)} onClick={() => void add()}>{t("Dodaj do szkicu", "Add to draft")}</button>
        <button disabled={busy} onClick={invalidated}>{t("Anuluj", "Cancel")}</button></div>
    </section>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
