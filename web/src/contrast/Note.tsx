import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, HttpError, type Settings } from "../api";
import type { Translate } from "../i18n";
import { useSessionCommand } from "../sessionCommand";
import { useUnsavedChanges } from "../unsavedChanges";
import { contrastError, type MemoryNote, type PairDetail } from "./types";

export function Note({ id, t, settings, offline, readonly = false, copy, onDirty, copied, onCopyUsed }: {
  id: string; t: Translate; settings: Settings; offline: boolean; readonly?: boolean; copy?: (body: string) => void;
  onDirty?: (dirty: boolean) => void; copied?: string; onCopyUsed?: () => void;
}) {
  const [saved, setSaved] = useState<MemoryNote>();
  const [draft, setDraft] = useState("");
  const [conflict, setConflict] = useState<MemoryNote>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const commands = useSessionCommand();
  const cache = useQueryClient();
  const path = "contrast/pairs/" + id + "/note";
  const body = draft.replace(/\r\n?/g, "\n").normalize("NFC").trim();
  const length = Array.from(body).length;
  const dirty = Boolean(saved && body !== saved.body);
  useUnsavedChanges(dirty && !readonly, t("Opuścić niezapisaną wskazówkę?", "Leave the unsaved memory note?"), true);
  useEffect(() => { onDirty?.(dirty); return () => onDirty?.(false); }, [dirty, onDirty]);
  async function load() {
    setBusy(true);
    setMessage("");
    try {
      const current = await api<MemoryNote>(path);
      setSaved(current);
      setDraft(copied ?? current.body);
      if (copied !== undefined) onCopyUsed?.();
    } catch (error) {
      setMessage(contrastError(error, t));
    } finally { setBusy(false); }
  }
  async function save(revision: number, clear = false) {
    if (busy || offline || length > 400) return;
    if (clear && !commands.pending.current && !window.confirm(t("Usunąć zapisaną wskazówkę?", "Delete the saved memory note?"))) return;
    setBusy(true);
    setMessage("");
    try {
      const values = { body: clear ? "" : body, clear };
      const { result } = await commands.send<{ revision: number }>(settings, revision, path, "note", values, values);
      const key = ["study", "contrast", "pair", id];
      await cache.cancelQueries({ queryKey: key });
      cache.setQueryData<PairDetail>(key, previous => previous && previous.revision < result.revision ?
        { ...previous, revision: result.revision } : previous);
      setSaved({ body: values.body, revision: result.revision });
      setDraft(values.body);
      setConflict(undefined);
      setMessage(t("Zapisano.", "Saved."));
      void cache.invalidateQueries({ queryKey: ["study", "contrast"] });
    } catch (error) {
      if (error instanceof HttpError && error.status === 401) {
        setDraft(""); setSaved(undefined); setConflict(undefined);
      } else if (error instanceof HttpError && error.code === "contrast_changed") {
        try { setConflict(await api<MemoryNote>(path)); }
        catch (readError) { setMessage(contrastError(readError, t)); }
      } else setMessage(contrastError(error, t));
    } finally { setBusy(false); }
  }
  return <section className="contrast-note">
    {message && <p role="status">{message}</p>}
    {!saved ? <button type="button" disabled={busy || offline} onClick={() => void load()}>
      {readonly ? t("Pokaż wskazówkę", "Show memory note") :
        copied ? t("Otwórz skopiowaną wskazówkę", "Open the copied memory note") :
          t("Otwórz wskazówkę pamięciową", "Open memory note")}</button> :
      readonly ? <><p className="contrast-note-body">{saved.body || t("Brak zapisanej wskazówki.", "No saved memory note.")}</p>
        {saved.body && copy && <button type="button" onClick={() => copy(saved.body)}>{t("Skopiuj do nowej pary", "Copy to a new pair")}</button>}</> :
      <div className="catalog-form">
        <label>{t("Po czym je rozróżnię?", "How will I tell them apart?")}
          <textarea rows={3} value={draft} disabled={busy || !!commands.uncertain} onChange={event => setDraft(event.target.value)}
            placeholder={t("A kojarzę z …, B z …", "I associate A with … and B with …")} /></label>
        <span>{length}/400</span>
        {conflict && <div role="status">
          <p>{t("Wersja zapisana na innym urządzeniu", "Version saved on another device")}</p>
          <p className="contrast-note-body">{conflict.body || t("Pusta wskazówka", "Empty memory note")}</p>
          <div className="form-actions">
            <button type="button" disabled={busy || !!commands.uncertain} onClick={() => {
              setSaved(conflict); setDraft(conflict.body); setConflict(undefined);
            }}>{t("Pobierz zapisaną", "Use saved version")}</button>
            <button type="button" disabled={busy || offline || length > 400} onClick={() => void save(conflict.revision, !body)}>
              {commands.uncertain ? t("Ponów zapis", "Retry save") : t("Zostaw moją", "Keep mine")}</button>
          </div>
        </div>}
        {!conflict && <div className="form-actions">
          <button type="button" disabled={busy || offline || !dirty || length > 400} onClick={() => void save(saved.revision, !body)}>
            {commands.uncertain ? t("Ponów zapis", "Retry save") : t("Zapisz wskazówkę", "Save memory note")}</button>
          {saved.body && <button type="button" disabled={busy || offline || !!commands.uncertain} onClick={() => void save(saved.revision, true)}>
            {t("Wyczyść wskazówkę", "Clear memory note")}</button>}
        </div>}
      </div>}
  </section>;
}
