import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, envelope, HttpError, type Preferences, type Settings } from "./api";
import type { Translate } from "./i18n";

type Value = Preferences[keyof Preferences];
type Draft = Partial<Record<keyof Preferences, Value | null>>;
type Choice = [Value, string, string];
type Field = { key: keyof Preferences; pl: string; en: string; options?: Choice[]; type?: "check" | "text" | "volume" };
const numberOptions = (values: number[], unit: string): Choice[] =>
  values.map(value => [value, value + unit, value + unit]);

const groups: [string, string, Field[]][] = [
  ["Wygląd i język", "Appearance and language", [
    { key: "theme", pl: "Motyw", en: "Theme", options: [["system", "Systemowy", "System"], ["light", "Jasny", "Light"], ["dark", "Ciemny", "Dark"]] },
    { key: "language", pl: "Język", en: "Language", options: [["pl", "Polski", "Polish"], ["en", "Angielski", "English"]] },
  ]],
  ["Dostępność", "Accessibility", [
    { key: "text_size", pl: "Rozmiar tekstu", en: "Text size", options: numberOptions([100, 110, 125, 150, 175, 200], "%") },
    { key: "letter_spacing", pl: "Odstęp liter", en: "Letter spacing", options: numberOptions([0, 2, 4, 6], "%") },
    { key: "line_spacing", pl: "Odstęp wierszy", en: "Line spacing", options: numberOptions([150, 175, 200], "%") },
    { key: "reduce_motion", pl: "Ogranicz animacje", en: "Reduce motion", type: "check" },
    { key: "high_contrast", pl: "Wysoki kontrast", en: "High contrast", type: "check" },
    { key: "hide_time", pl: "Ukryj czas", en: "Hide time", type: "check" },
    { key: "hide_streak", pl: "Ukryj serie", en: "Hide streaks", type: "check" },
    { key: "letter_shortcuts", pl: "Skróty literowe", en: "Letter shortcuts", type: "check" },
  ]],
  ["Dźwięk", "Audio", [
    { key: "volume", pl: "Głośność", en: "Volume", type: "volume" },
    { key: "front_voice", pl: "Głos pojęcia", en: "Front voice", type: "text" },
    { key: "back_voice", pl: "Głos definicji", en: "Back voice", type: "text" },
    { key: "front_speed", pl: "Tempo pojęcia", en: "Front speed", options: numberOptions([75, 100, 125, 150], "%") },
    { key: "back_speed", pl: "Tempo definicji", en: "Back speed", options: numberOptions([75, 100, 125, 150], "%") },
  ]],
];
const localFields = new Set(["text_size", "letter_spacing", "line_spacing", "reduce_motion",
  "high_contrast", "hide_time", "hide_streak", "volume", "letter_shortcuts"]);

function PreferenceField({ field, value, change, clear, disabled, t }: {
  field: Field; value: Value; change: (value: Value) => void; clear?: () => void; disabled: boolean; t: Translate;
}) {
  const title = t(field.pl, field.en);
  return <div className="preference">
    <label>
      <span>{title}</span>
      {field.options ? <select disabled={disabled} value={String(value)} onChange={event => {
        const match = field.options?.find(option => String(option[0]) === event.target.value);
        if (match) change(match[0]);
      }}>{field.options.map(([key, pl, en]) => <option key={String(key)} value={String(key)}>{t(pl, en)}</option>)}</select>
        : field.type === "check" ? <input disabled={disabled} type="checkbox" checked={Boolean(value)} onChange={event => change(event.target.checked)} />
        : field.type === "volume" ? <input disabled={disabled} type="number" min="0" max="100" required value={Number(value)} onChange={event => change(event.target.valueAsNumber)} />
        : <input disabled={disabled} maxLength={80} value={String(value)} onChange={event => change(event.target.value)} />}
    </label>
    {clear && <button className="subtle" disabled={disabled} type="button" onClick={clear}>{t("Użyj globalnego", "Use global")}</button>}
  </div>;
}

export function SettingsPage({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [scope, setScope] = useState<"global" | "local">("global");
  const [drafts, setDrafts] = useState<Record<"global" | "local", Draft>>({ global: {}, local: {} });
  const [bases, setBases] = useState<Partial<Record<"global" | "local", number>>>({});
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<"saved" | "conflict" | "error" | undefined>();
  const [pending, setPending] = useState<{ key: string; command: ReturnType<typeof envelope> }>();
  const query = useQueryClient();
  const draft = drafts[scope];
  const readonly = scope === "global" && settings.role !== "edit";
  const revision = scope === "global" ? settings.global_revision : settings.local_revision;

  function change(key: keyof Preferences, value: Value | null) {
    setBases(previous => ({ ...previous, [scope]: previous[scope] ?? revision }));
    setDrafts(previous => ({ ...previous, [scope]: { ...previous[scope], [key]: value } }));
    setStatus(undefined);
  }
  async function save() {
    setBusy(true);
    setStatus(undefined);
    const base = status === "conflict" ? revision : bases[scope] ?? revision;
    const key = JSON.stringify([scope, base, draft]);
    const command = pending?.key === key ? pending.command : envelope(settings, base);
    setPending({ key, command });
    try {
      const updated = await api<Settings>("preferences/" + scope, { ...command, values: draft });
      query.setQueryData(["preferences"], updated);
      void query.invalidateQueries({ queryKey: ["preferences"] });
      setDrafts(previous => ({ ...previous, [scope]: {} }));
      setBases(previous => ({ ...previous, [scope]: undefined }));
      setPending(undefined);
      setStatus("saved");
    } catch (error) {
      if (error instanceof HttpError && error.status === 409) {
        setStatus("conflict");
        void query.invalidateQueries({ queryKey: ["preferences"] });
      } else setStatus("error");
    } finally { setBusy(false); }
  }

  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Ustawienia", "Settings")}</h1>
    <button type="button" onClick={async () => {
      const result = await fetch("/api/v1/auth/logout", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }).catch(() => undefined);
      if (result?.ok) window.location.replace("/");
      else setStatus("error");
    }}>{t("Wyloguj się", "Sign out")}</button>
    <div className="segmented" aria-label={t("Zakres ustawień", "Settings scope")}>
      <button aria-pressed={scope === "global"} disabled={busy} onClick={() => { setScope("global"); setStatus(undefined); }}>{t("Globalne", "Global")}</button>
      <button aria-pressed={scope === "local"} disabled={busy} onClick={() => { setScope("local"); setStatus(undefined); }}>{t("To urządzenie", "This device")}</button>
    </div>
    {readonly && <p>{t("Zmiany globalne wymagają dostępu do edycji.", "Global changes require edit access.")}</p>}
    <form onSubmit={event => { event.preventDefault(); void save(); }}>
      {groups.map(([pl, en, fields]) => {
        const visible = scope === "local" ? fields.filter(field => localFields.has(field.key)) : fields;
        return visible.length > 0 && <fieldset className="panel settings-group" key={pl}>
          <legend>{t(pl, en)}</legend>
          {visible.map(field => {
            const override = scope === "local" ? settings.local[field.key] : undefined;
            const edited = draft[field.key];
            const value = edited === null ? settings.global[field.key] : edited ?? override ?? settings.global[field.key];
            return <PreferenceField key={field.key} field={field} t={t} value={value}
              disabled={readonly || busy} change={value => change(field.key, value)}
              clear={scope === "local" && (edited !== undefined ? edited !== null : override !== undefined)
                ? () => change(field.key, null) : undefined} />;
          })}
        </fieldset>;
      })}
      <div className="form-actions">
        <button className="primary" disabled={busy || offline || readonly || !Object.keys(draft).length}>
          {busy ? t("Zapisuję…", "Saving…") : status === "conflict" ? t("Zapisz mój szkic", "Save my draft") : t("Zapisz ustawienia", "Save settings")}
        </button>
        <span role="status">{status === "saved" ? t("Zapisano.", "Saved.") : status === "conflict"
          ? t("Zmieniono ustawienia na innym urządzeniu. Twój szkic jest zachowany.", "Settings changed on another device. Your draft is intact.")
          : status === "error" ? t("Zapis się nie udał. Spróbuj ponownie.", "Could not save. Try again.") : ""}</span>
      </div>
    </form>
    <p><Link to="/notifications">{t("Powiadomienia", "Notifications")}</Link> · <a href="/diagnostics">{t("Diagnostyka dźwięku", "Audio diagnostics")}</a></p>
  </>;
}
