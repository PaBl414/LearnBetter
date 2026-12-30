import { useState } from "react";
import type { Translate } from "../i18n";
import type { DayChange, Exception } from "./api";

export function parseMinutes(value: string) {
  return /^\d+$/.test(value) && Number(value) <= 720 ? Number(value) : NaN;
}

function localDays(start: string, last: string, today: string) {
  if (!start || !last || start < today || last < start) return [];
  // HTML date input values denote calendar dates. UTC arithmetic here only enumerates labels.
  const first = Date.parse(start + "T00:00:00Z");
  const end = Date.parse(last + "T00:00:00Z");
  const length = (end - first) / 86400000 + 1;
  return Number.isInteger(length) && length > 0 && length <= 31
    ? Array.from({ length }, (_, index) => new Date(first + index * 86400000).toISOString().slice(0, 10)) : [];
}

export default function CalendarSettings({ today, exceptions, draft, change, t }: {
  today: string; exceptions: Exception[]; draft: DayChange[]; change: (values: DayChange[]) => void; t: Translate;
}) {
  const [first, setFirst] = useState(today);
  const [last, setLast] = useState("");
  const [action, setAction] = useState("off");
  const [minutes, setMinutes] = useState("30");
  const dates = localDays(first, last || first, today);
  const valid = dates.length > 0 && (action !== "custom" || Number.isFinite(parseMinutes(minutes)));
  return <fieldset className="capacity-calendar-settings">
    <legend>{t("Wyjątki od rozkładu tygodnia", "Exceptions to the weekly schedule")}</legend>
    {exceptions.length > 0 && <details><summary>{t("Zapisane wyjątki", "Saved exceptions")} ({exceptions.length})</summary>
      <ul>{exceptions.map(item => <li key={item.day}><button type="button" onClick={() => {
        setFirst(item.day); setLast(""); setMinutes(String(item.minutes)); setAction(item.minutes ? "custom" : "off");
      }}>{item.day}</button> · {item.minutes ? item.minutes + " min" : t("Wolne", "Off")}</li>)}</ul>
    </details>}
    <div className="capacity-quick">
      <label>{t("Pierwszy dzień", "First day")}<input type="date" min={today} value={first}
        onChange={event => { setFirst(event.target.value); setLast(""); }} /></label>
      <label>{t("Ostatni dzień (opcjonalnie)", "Last day (optional)")}<input type="date" min={first || today}
        value={last} onChange={event => setLast(event.target.value)} /></label>
      <label>{t("Ustawienie dla tych dat", "Setting for these dates")}<select value={action} onChange={event => setAction(event.target.value)}>
        <option value="off">{t("Wolne", "Off")}</option>
        <option value="custom">{t("Inna liczba minut", "Different number of minutes")}</option>
        <option value="default">{t("Wróć do typowego dnia", "Restore the usual day")}</option>
      </select></label>
      {action === "custom" && <label>{t("Minuty dziennie", "Minutes per day")}<input type="number" min={0} max={720} step={1}
        value={minutes} onChange={event => setMinutes(event.target.value)} /></label>}
    </div>
    {!valid && <p role="status">{t("Wybierz do 31 dni od dzisiaj i podaj od 0 do 720 minut.",
      "Choose up to 31 days from today and enter between 0 and 720 minutes.")}</p>}
    <div className="form-actions">
      <button type="button" disabled={!valid} onClick={() => change(dates.map(day => ({
        day, minutes: action === "default" ? null : action === "off" ? 0 : parseMinutes(minutes),
      })))}>{t("Dodaj ten zakres do podglądu", "Add this range to the preview")}</button>
      {draft.length > 0 && <button type="button" onClick={() => change([])}>{t("Usuń z podglądu", "Remove from preview")}</button>}
    </div>
    {draft.length > 0 && <p role="status">{t("Zakres do podglądu", "Range to preview")} · {draft[0].day}
      {draft.length > 1 ? " – " + draft[draft.length - 1].day : ""} · {draft[0].minutes === null ?
        t("typowy dzień", "usual day") : draft[0].minutes ? draft[0].minutes + " min" : t("wolne", "off")}</p>}
  </fieldset>;
}
