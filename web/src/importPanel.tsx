import { randomUUID } from "./uuid";
import { useState } from "react";
import { api } from "./api";
import type { Translate } from "./i18n";
import { fileBase64, type Card, type Draft } from "./cardMedia";

type ImportResult = { rows?: {line: number; front: string; back: string}[]; issues?: {line: number; kind: string}[];
  sheets?: string[]; set?: Draft; media_count?: number };
type ImportRequest = {
  kind: string; content: string; delimiter: string; records: string | null; encoding: string; sheet: string | null;
  front: number; back: number; header: boolean; apply?: boolean;
};

export function ImportPanel({ id, t, apply }: { id: string; t: Translate; apply: (rows: Card[], set?: Draft) => boolean }) {
  const [file, setFile] = useState<File>();
  const [kind, setKind] = useState("text");
  const [sheet, setSheet] = useState("");
  const [request, setRequest] = useState<ImportRequest>();
  const [preview, setPreview] = useState<ImportResult>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function invalidated() { setPreview(undefined); setRequest(undefined); setError(""); }
  async function inspect(form: HTMLFormElement) {
    const data = new FormData(form);
    const pasted = String(data.get("paste") ?? "");
    const source = file ?? new Blob([pasted], { type: "text/plain;charset=utf-8" });
    if (!source.size || source.size > 48 * 1024 * 1024) { setError(t("Wybierz dane do 48 MiB.", "Provide data up to 48 MiB.")); return; }
    setBusy(true); setError(""); setPreview(undefined);
    try {
      const current = {
        kind, content: await fileBase64(source), delimiter: String(data.get("delimiter") ?? "\t"),
        records: String(data.get("records") ?? "") || null, encoding: file ? String(data.get("encoding") ?? "utf-8-sig") : "utf-8-sig",
        sheet: sheet || null, front: Number(data.get("front") ?? 1) - 1, back: Number(data.get("back") ?? 2) - 1,
        header: data.get("header") === "on",
      };
      const result = await api<ImportResult>("editor/" + id + "/import", current);
      setRequest(current); setPreview(result);
    } catch { setError(t("Nie udało się odczytać danych. Sprawdź format i ustawienia.", "Could not read the data. Check the format and options.")); }
    finally { setBusy(false); }
  }
  async function add() {
    if (!request || !preview) return;
    setBusy(true);
    try {
      const content = preview.set && preview.media_count
        ? await api<ImportResult>("editor/" + id + "/import", { ...request, apply: true }) : preview;
      const rows = content.set?.rows ?? content.rows?.map(row => ({ id: randomUUID(), front: row.front, back: row.back })) ?? [];
      if (apply(rows, content.set)) { invalidated(); setFile(undefined); }
      else setError(t("Łączny limit to 5000 kart.", "The total limit is 5000 cards."));
    } catch { setError(t("Nie udało się dodać danych.", "Could not add the data.")); }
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
      {!file && <label>{t("Wklej pary lub tekst z eksportu Quizleta", "Paste pairs or your Quizlet text export")}<textarea name="paste" rows={6} /></label>}
      {kind === "text" && <>
        <label>{t("Separator pól", "Field delimiter")}<select name="delimiter" key={file?.name} defaultValue={file?.name.toLowerCase().endsWith(".csv") ? "," : "\t"}>
          <option value="\t">{t("Tabulator", "Tab")}</option><option value=",">{t("Przecinek", "Comma")}</option>
          <option value=";">{t("Średnik", "Semicolon")}</option><option value="|">|</option>
        </select></label>
        <label>{t("Własny separator rekordów (opcjonalnie)", "Custom record separator (optional)")}<input name="records" maxLength={8} /></label>
        {file && <label>{t("Kodowanie", "Encoding")}<select name="encoding">
          <option value="utf-8-sig">UTF-8</option><option value="cp1250">Windows-1250</option>
          <option value="utf-16">UTF-16</option><option value="iso8859-2">ISO-8859-2</option>
        </select></label>}
      </>}
      {kind !== "lbset" && <div className="form-actions">
        <label>{t("Kolumna pojęcia", "Term column")}<input name="front" type="number" min="1" max="256" defaultValue="1" required /></label>
        <label>{t("Kolumna definicji", "Definition column")}<input name="back" type="number" min="1" max="256" defaultValue="2" required /></label>
        <label><input type="checkbox" name="header" /> {t("Pomiń nagłówek", "Skip header")}</label>
      </div>}
      {kind === "xlsx" && <label>{t("Arkusz (puste pole = pierwszy)", "Worksheet (blank = first)")}
        <input value={sheet} onChange={event => setSheet(event.target.value)} list="sheet-names" /><datalist id="sheet-names">
          {preview?.sheets?.map(item => <option value={item} key={item} />)}
        </datalist>
      </label>}
      <button disabled={busy}>{t("Sprawdź i pokaż podgląd", "Check and preview")}</button>
    </form>
    {preview && <section>
      <p>{preview.set?.rows.length ?? preview.rows?.length ?? 0} {t("wierszy", "rows")}</p>
      {preview.sheets?.length ? <p>{t("Arkusze", "Worksheets")}: {preview.sheets.join(", ")}</p> : null}
      {!!preview.issues?.length && <ul className="import-issues">{preview.issues.map((item, index) => <li key={index}>
        {t("Wiersz", "Row")} {item.line} · {item.kind === "length" ? t("za długi, pominięty", "too long, skipped")
          : item.kind === "duplicate" ? t("powtórzenie", "duplicate") : t("niepełna karta, trafi do szkicu", "incomplete card, kept as a draft")}</li>)}</ul>}
      <ol>{(preview.set?.rows ?? preview.rows ?? []).slice(0, 12).map((row, index) => <li key={index}>{row.front} — {row.back}</li>)}</ol>
      <div className="form-actions"><button className="primary" disabled={busy} onClick={() => void add()}>{t("Dodaj do szkicu", "Add to draft")}</button>
        <button disabled={busy} onClick={invalidated}>{t("Anuluj", "Cancel")}</button></div>
    </section>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
