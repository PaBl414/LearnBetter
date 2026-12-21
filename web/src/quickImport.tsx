import { putIncoming } from "./workshop/workshopDraft";
import { ImportSample, type SampleRow } from "./importSample";
import { BusyIndicator } from "./pageStatus";
import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { Modal, useModal } from "./accessibility";
import { api, canRetryCommand, envelope, errorMessage, hasFeature, type Settings } from "./api";
import type { Translate } from "./i18n";
import { lineRange } from "./draftIssues";

type Preview = { count: number; rows: SampleRow[]; sample?:SampleRow[]; sample_total?:number; delimiter?:string|null;
  issues: { line?: number; kind: string }[]; needs_delimiter: boolean };

export function QuickImport({ modal, settings, offline, t }: {
  modal: ReturnType<typeof useModal>; settings: Settings; offline: boolean; t: Translate;
}) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [delimiter, setDelimiter] = useState("auto");
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState<unknown>();
  const [checking, setChecking] = useState(false);
  const [creating, setCreating] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const [issueIndex,setIssueIndex]=useState(0);
  function focusIssue(line?:number) { if(!line||!input.current)return;const [start,end]=lineRange(text,line);input.current.focus();input.current.setSelectionRange(start,end); }
  const revision = useRef(0);
  const checkingRequest = useRef<number | null>(null);
  const attempt = useRef<ReturnType<typeof envelope>>(undefined);
  const saving = useRef(false);
  const query = useQueryClient();
  const navigate = useNavigate();

  function invalidate() {
    revision.current++;
    checkingRequest.current = null;
    attempt.current = undefined;
    setChecking(false);
    setPreview(undefined);
    setIssueIndex(0);
    setError(undefined);
  }
  async function inspect() {
    if (checkingRequest.current!==null || saving.current || offline || !text.trim()) return;
    const request = ++revision.current;
    checkingRequest.current=request;
    setChecking(true);
    setPreview(undefined);
    setError(undefined);
    try {
      const result = await api<Preview>("editor/import-text/preview", { text, delimiter });
      if (request === revision.current) setPreview(result);
    } catch (failure) {
      if (request === revision.current) setError(failure);
    } finally {
      if (request === revision.current) { checkingRequest.current=null; setChecking(false); }
    }
  }
  const ready = Boolean(preview?.count && !preview.issues.length && !preview.needs_delimiter);
  async function save() {
    if (!ready || !title.trim() || saving.current || offline) return;
    saving.current = true;
    setCreating(true);
    setError(undefined);
    const command = attempt.current ??= envelope(settings);
    try {
      const result = await api<{ id: string }>("editor/import-text/create", { ...command, title, text, delimiter });
      void query.invalidateQueries({ queryKey: ["library"] });
      void query.invalidateQueries({ queryKey: ["study", "today"] });
      modal.close();
      navigate("/material/" + result.id);
    } catch (failure) {
      if (!canRetryCommand(failure)) attempt.current = undefined;
      setError(failure);
    } finally {
      saving.current = false;
      setCreating(false);
    }
  }
  return <Modal modal={modal} aria-labelledby="paste-title" onCancel={event => {
    if (saving.current) event.preventDefault();
  }} onClose={() => {
    invalidate();
    setText("");
    setTitle("");
    setDelimiter("auto");
  }}>
    <h2 id="paste-title">{t("Wklej fiszki", "Paste flashcards")}</h2>
    <form className="catalog-form" onSubmit={event => { event.preventDefault(); void save(); }}>
      <label>{t("Tytuł", "Title")}<input data-dialog-focus required maxLength={120} value={title} disabled={creating}
        onChange={event => { attempt.current = undefined; setTitle(event.target.value); }} /></label>
      <label>{t("Fiszki", "Flashcards")}<textarea ref={input} rows={7} maxLength={1000000} value={text} disabled={creating}
        placeholder={t("stolica Polski | Warszawa", "capital of Poland | Warsaw")}
        onChange={event => { invalidate(); setText(event.target.value); }} /></label>
      <label>{t("Separator", "Delimiter")}<select value={delimiter} disabled={creating}
        onChange={event => { invalidate(); setDelimiter(event.target.value); }}>
        <option value="auto">{t("Automatycznie", "Automatic")}</option><option value="|">|</option>
        <option value={"\t"}>{t("Tabulator", "Tab")}</option><option value=";">;</option><option value=",">,</option>
      </select></label>
      <button type="button" disabled={!text.trim() || offline || checking || creating} aria-busy={checking} onClick={() => void inspect()}>
        {t("Podgląd", "Preview")}<BusyIndicator active={checking}/>
      </button>
      {preview && <section aria-label={t("Podgląd importu", "Import preview")}>
        <p role="status">{t("Liczba fiszek", "Flashcard count")}: {preview.count}</p>
        {preview.needs_delimiter && <p role="alert">{t("Wybierz separator ręcznie.", "Choose a delimiter manually.")}</p>}
        {!!preview.issues.length && <ul aria-label={t("Błędy importu", "Import issues")}>
          {preview.issues.slice(Math.floor(issueIndex/20)*20,Math.floor(issueIndex/20)*20+20).map((issue, index) => <li key={index}>{issue.kind === "too_many"
            ? t("Limit to 5000 fiszek.", "The limit is 5000 flashcards.")
            : <button type="button" onClick={()=>focusIssue(issue.line)}>{t("Popraw wiersz", "Fix line")} {issue.line} · {issue.kind}</button>}</li>)}
          {preview.issues.length > 20 && <li>{t("Pozostałe błędy", "Remaining issues")}: {preview.issues.length - 20}</li>}
        </ul>}
        {preview.issues.length>1&&<div className="form-actions">{[-1,1].map(step=><button type="button" key={step} onClick={()=>{const next=(issueIndex+step+preview.issues.length)%preview.issues.length;setIssueIndex(next);focusIssue(preview.issues[next].line);}}>{step<0?t("Poprzedni błąd","Previous issue"):t("Następny błąd","Next issue")}</button>)}</div>}
        <ImportSample rows={preview.sample??preview.rows} total={preview.sample_total??preview.count} delimiter={preview.delimiter??(delimiter!=="auto"?delimiter:null)} t={t}/>
      </section>}
      {error != null && <p role="alert">{errorMessage(error, t, true) ?? t("Import się nie powiódł.", "Import failed.")}</p>}
      {hasFeature(settings.capabilities,"card_workshop") && <button type="button" disabled={!text.trim()||creating} onClick={()=>{putIncoming({text,title});setText("");invalidate();modal.close();navigate("/workshop");}}>{t("Przenieś do warsztatu","Move to workshop")}</button>}
      <div className="form-actions"><button className="primary" disabled={!ready || creating || offline || !title.trim()} aria-busy={creating}>
        {t("Utwórz zestaw", "Create set")}<BusyIndicator active={creating}/></button>
        <button type="button" disabled={creating} onClick={() => modal.close()}>{t("Anuluj", "Cancel")}</button></div>
    </form>
  </Modal>;
}
