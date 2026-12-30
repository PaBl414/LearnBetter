import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  api, canRetryCommand, envelope, errorMessage, HttpError, sessionInvalidated, sessionNotice,
  type Envelope, type Settings,
} from "../api";
import type { Translate } from "../i18n";
import { Status } from "../pageStatus";
import { useUnsavedChanges } from "../unsavedChanges";
import CalendarSettings, { parseMinutes } from "./CalendarSettings";
import { capacityKey as queryKey, capacityPath as path, previewCapacity, useCapacity,
  type Changes, type DayChange, type GoalEdit, type Profile, type Preview, type Values } from "./api";
import "./capacity.css";

type Draft = { enabled: boolean; minutes: string[]; revision: number; combined_reminder: boolean;
  dayChanges: DayChange[]; remaining: string; goalEdit?: GoalEdit };
type Submission = Values & Envelope & Changes & { token: string };
type Goals = {
  today: string;
  items: { id: string; title: string; deadline: string; minutes: number; revision: number; plan: { remaining: number } }[];
};

const maxMinutes = 720;

function duration(total: number, t: Translate) {
  const hours = Math.floor(total / 60);
  const minutes = total % 60;
  return [hours ? `${hours} ${t("godz.", "h")}` : "", minutes || !hours ? `${minutes} min` : ""]
    .filter(Boolean).join(" ");
}

export default function CapacityProfile({ settings, t, offline, goals, editToday = false }: {
  settings: Settings; t: Translate; offline: boolean; goals?: Goals; editToday?: boolean;
}) {
  const client = useQueryClient();
  const profile = useCapacity();
  const [draft, setDraft] = useState<Draft>();
  const [preview, setPreview] = useState<Preview>();
  const [attempt, setAttempt] = useState<Submission>();
  const [reloadRequired, setReloadRequired] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [saved, setSaved] = useState(false);
  const [weekday, setWeekday] = useState("20");
  const [weekend, setWeekend] = useState("10");
  const openButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const restoreFocus = useRef(false);
  const openedToday = useRef(false);
  const editing = draft !== undefined;
  const confirming = preview !== undefined;
  const minutes = draft?.minutes.map(parseMinutes);
  const valid = Boolean(minutes?.every(Number.isFinite) &&
    (!draft?.remaining || Number.isFinite(parseMinutes(draft.remaining))) &&
    (!draft?.goalEdit || draft.goalEdit.deadline && Number.isInteger(draft.goalEdit.minutes) &&
      draft.goalEdit.minutes >= 1 && draft.goalEdit.minutes <= 720));
  const activeGoals = goals?.items.filter(goal => goal.deadline >= goals.today);
  const pendingGoals = activeGoals?.filter(goal => goal.plan.remaining > 0);
  const days = [
    t("Poniedziałek", "Monday"), t("Wtorek", "Tuesday"), t("Środa", "Wednesday"),
    t("Czwartek", "Thursday"), t("Piątek", "Friday"), t("Sobota", "Saturday"), t("Niedziela", "Sunday"),
  ];

  useUnsavedChanges(editing, t("Opuścić ustawienia budżetu?", "Leave the budget settings?"), true);
  useEffect(() => {
    if (editing) heading.current?.focus();
    else if (restoreFocus.current) {
      openButton.current?.focus();
      restoreFocus.current = false;
    }
  }, [editing, confirming]);
  useEffect(() => {
    const clear = () => {
      setDraft(undefined);
      setPreview(undefined);
      setAttempt(undefined);
      setReloadRequired(false);
    };
    window.addEventListener(sessionNotice, clear);
    return () => window.removeEventListener(sessionNotice, clear);
  }, []);
  useEffect(() => {
    if (editToday && profile.data && !openedToday.current) {
      openedToday.current = true;
      open(profile.data);
    }
  }, [editToday, profile.data]);

  function open(current: Profile) {
    setSaved(false);
    setError(undefined);
    setWeekday(String(current.minutes[0]));
    setWeekend(String(current.minutes[5]));
    setDraft({ enabled: current.source === "template" || current.enabled,
      minutes: current.minutes.map(String), revision: current.revision,
      combined_reminder: current.combined_reminder, dayChanges: [], remaining: "" });
  }

  function close(wasSaved = false) {
    restoreFocus.current = true;
    setDraft(undefined);
    setPreview(undefined);
    setAttempt(undefined);
    setReloadRequired(false);
    setError(undefined);
    setSaved(wasSaved);
  }

  function handleError(failure: unknown) {
    if (sessionInvalidated) return;
    setError(failure);
    if (failure instanceof HttpError && failure.status === 409) {
      setPreview(undefined);
      setAttempt(undefined);
      setReloadRequired(true);
    } else if (failure instanceof HttpError && failure.status === 422) {
      setPreview(undefined);
      setAttempt(undefined);
      void profile.refetch();
    }
  }

  function changes(values: Draft): Changes {
    return { day_changes: values.remaining ? [] : values.dayChanges, goal_edit: values.goalEdit,
      remaining_minutes: values.remaining ? parseMinutes(values.remaining) : undefined };
  }

  async function review() {
    if (!draft || !minutes || !valid || busy || offline) return;
    setBusy(true);
    setError(undefined);
    try {
      let updated = draft;
      if (reloadRequired) {
        const latest = await profile.refetch({ throwOnError: true });
        if (!latest.data) return;
        updated = { ...updated, revision: latest.data.revision };
        if (updated.goalEdit) {
          const listing = await client.fetchQuery({ queryKey: ["study", "goals"], queryFn: () => api<Goals>("progress/goals") });
          const recent = listing.items.find(goal => goal.id === updated.goalEdit?.goal_id);
          if (recent) updated = { ...updated, goalEdit: { ...updated.goalEdit, goal_revision: recent.revision } };
        }
      }
      const result = await previewCapacity({ enabled: updated.enabled, minutes, revision: updated.revision,
        combined_reminder: updated.combined_reminder }, changes(updated));
      if (sessionInvalidated) return;
      setDraft(updated);
      setReloadRequired(false);
      setPreview(result);
    } catch (failure) { handleError(failure); }
    finally { setBusy(false); }
  }

  async function save() {
    if (!preview || !draft || busy || offline) return;
    const command = attempt ?? { ...envelope(settings, preview.current.revision),
      ...preview.proposed, ...changes(draft), token: preview.token };
    setBusy(true);
    setError(undefined);
    setAttempt(command);
    try {
      const { revision } = await api<{ revision: number }>(path, command);
      if (sessionInvalidated) return;
      client.setQueryData<Profile>(queryKey, cached => !cached || cached.revision > revision ? cached : {
        ...cached, ...preview.proposed, revision, source: "saved",
      });
      await client.invalidateQueries({ queryKey });
      void client.invalidateQueries({ queryKey: ["study", "goals"] });
      void client.invalidateQueries({ queryKey: ["study", "today"] });
      void client.invalidateQueries({ queryKey: ["study", "week"] });
      if (!sessionInvalidated) close(true);
    } catch (failure) {
      if (!canRetryCommand(failure)) setAttempt(undefined);
      handleError(failure);
    } finally { setBusy(false); }
  }

  const current = profile.data;
  if (!current) return <Status t={t} error={profile.error} retry={profile.isError ? () => void profile.refetch() : undefined} />;
  const allFree = current.enabled && current.minutes.every(value => value === 0);
  const goalTitles = Object.fromEntries((goals?.items ?? []).map(goal => [goal.id, goal.title]));
  return <section className="capacity-profile" aria-label={t("Wspólny budżet nauki", "Shared study budget")}>
    {!draft ? <>
      <h3>{t("Wspólny budżet nauki", "Shared study budget")}</h3>
      <p>{t("Jedna pula czasu dla całej nauki mierzonej przez aplikację.",
        "One shared budget for all study time measured by the app.")}</p>
      <p>{current.enabled ? t("Budżet tygodnia", "Weekly budget") + " · " +
        duration(current.minutes.reduce((sum, value) => sum + value, 0), t) : t("Profil wyłączony", "Profile off")}</p>
      {allFree && <>
        <p>{t("Cały tydzień wolny", "The whole week is off")}</p>
        {pendingGoals && pendingGoals.length > 0 && <>
          <h4>{t("Oczekujące cele", "Pending goals")}</h4>
          <ul>{pendingGoals.map(goal => <li key={goal.id}>{goal.title}</li>)}</ul>
        </>}
      </>}
      {saved && <p role="status">{t("Zapisano budżet.", "Budget saved.")}</p>}
      <button ref={openButton} onClick={() => open(current)}>
        {current.source === "template" ? t("Połącz plany", "Combine plans") : t("Ustawienia budżetu", "Budget settings")}
      </button>
    </> : <>
      <h3 ref={heading} tabIndex={-1}>{preview
        ? t("Sprawdź budżet przed zapisem", "Review the budget before saving")
        : t("Ustaw wspólny budżet", "Set a shared budget")}</h3>
      {offline && <p role="status">{t("Podgląd i zapis wymagają połączenia z serwerem.",
        "Preview and save require a connection to the server.")}</p>}
      {error != null && <p role="alert">{errorMessage(error, t) ??
        t("Nie udało się wykonać operacji. Spróbuj ponownie.", "The operation failed. Try again.")}</p>}
      {preview ? <>
        <p>{preview.proposed.enabled
          ? t("Wspólny budżet będzie włączony.", "The shared budget will be on.")
          : t("Wspólny budżet będzie wyłączony. Minuty pozostaną zapisane.", "The shared budget will be off. The minutes will remain saved.")}</p>
        <table className="capacity-review"><thead><tr>
          <th scope="col">{t("Dzień", "Day")}</th><th scope="col">{t("Dotychczas", "Before")}</th>
          <th scope="col">{t("Po zapisie", "After saving")}</th>
        </tr></thead><tbody>{days.map((day, index) => <tr key={day}>
          <th scope="row">{day}</th>
          <td>{preview.current.source === "template" ? "—" : duration(preview.current.minutes[index], t)}</td>
          <td>{preview.proposed.minutes[index] ? duration(preview.proposed.minutes[index], t) : t("Wolne", "Off")}</td>
        </tr>)}</tbody></table>
        <p>{t("Suma tygodnia", "Weekly total")} · {duration(preview.weekly_minutes, t)}</p>
        {preview.day_changes.length > 0 && <ul>{preview.day_changes.map(item => <li key={item.day}>
          {item.day} · {item.before} → {item.after} min {item.override ? "" : t("· typowy dzień", "· usual day")}
          {item.exact_cap_ms !== null && " · " + t("dokładny limit", "exact limit") + " " +
            Math.floor(item.exact_cap_ms / 60000) + ":" + String(Math.floor(item.exact_cap_ms / 1000) % 60).padStart(2, "0")}
        </li>)}</ul>}
        {Object.keys(preview.goal_changes).length > 0 && <ul>{Object.entries(preview.goal_changes).map(([id, pair]) => <li key={id}>
          {goalTitles[id]} · {t("Ostatni dostępny dzień", "Last available day")} · {pair.before.last_day ?? "—"} → {
            pair.after.last_day ?? t("brak wspólnego dnia", "no shared day")}
        </li>)}</ul>}
        {preview.simulation && <section>
          <h4>{t("Wpływ na plan", "Effect on the plan")}</h4>
          <p>{t("Przeniesiono", "Moved")} {preview.simulation.moved} · {t("Dodano", "Added")} {preview.simulation.added} · {
            t("Poza planem", "Unplaced")} {preview.simulation.unplaced}</p>
          {preview.simulation.first_overloaded_day && <p>{t("Najbliższy termin z niedoborem", "Next deadline with a shortfall")}
            {" · " + preview.simulation.first_overloaded_day}</p>}
          <ul>{Object.entries(preview.simulation.goals).map(([id, impact]) => <li key={id}>
            {goalTitles[id]} · {t("pozycje poza planem", "unplaced items")} · {impact.before} → {impact.after}
          </li>)}</ul>
          {preview.variants?.map((variant, index) => <button key={index} type="button" disabled={busy}
            onClick={() => {
              const next = variant.day_change;
              const days = next ? [...draft.dayChanges.filter(item => item.day !== next.day), next]
                .sort((one, two) => one.day.localeCompare(two.day)) : draft.dayChanges;
              setDraft({ ...draft, remaining: next ? "" : draft.remaining,
                dayChanges: days, goalEdit: variant.goal_edit ?? draft.goalEdit });
              setPreview(undefined); setAttempt(undefined); setError(undefined);
            }}>{variant.day_change ? variant.day_change.day + " · " + variant.day_change.minutes + " min" :
              variant.goal_edit && draft.goalEdit && variant.goal_edit.deadline !== draft.goalEdit.deadline
                ? t("Porównaj kolejny termin", "Compare a later deadline") + " · " + variant.goal_edit.deadline
                : t("Zwiększ limit celu", "Increase the goal limit")} · {t("W symulacji mieści się dodatkowo", "Extra time covered in the simulation")}
            {" " + variant.gain_seconds + " s"}</button>)}
          {preview.simulation.unplaced > 0 && !preview.variants?.length && <p>{t(
            "Sprawdź, czy ogranicza Cię limit celu, dzień wolny lub termin.",
            "Check whether a goal limit, a day off or a deadline is limiting the plan.")}</p>}
        </section>}
        <div className="form-actions">
          <button className="primary" disabled={busy || offline} onClick={() => void save()}>{busy
            ? t("Zapisywanie…", "Saving…") : attempt ? t("Ponów zapis", "Retry save") : t("Potwierdź i zapisz", "Confirm and save")}</button>
          <button disabled={busy} onClick={() => { setPreview(undefined); setAttempt(undefined); setError(undefined); }}>
            {t("Wróć do edycji", "Back to editing")}
          </button>
          <button disabled={busy} onClick={() => close()}>{t("Anuluj", "Cancel")}</button>
        </div>
      </> : <form noValidate onSubmit={event => { event.preventDefault(); void review(); }}>
        <p>{t("Minuty dotyczą całej nauki mierzonej przez aplikację. Wartość 0 oznacza dzień wolny.",
          "The minutes cover all study time measured by the app. A value of 0 means a day off.")}</p>
        {activeGoals && <p>{t("Suma dziennych limitów obecnych celów", "Sum of daily limits for current goals")} · {
          duration(activeGoals.reduce((sum, goal) => sum + goal.minutes, 0), t)}</p>}
        <fieldset disabled={busy}>
          <label className="capacity-toggle"><input type="checkbox" checked={draft.enabled}
            onChange={event => setDraft({ ...draft, enabled: event.target.checked })} />
            {t("Włącz wspólny budżet", "Enable the shared budget")}
          </label>
          <label className="capacity-toggle"><input type="checkbox" checked={draft.combined_reminder}
            onChange={event => setDraft({ ...draft, combined_reminder: event.target.checked })} />
            {t("Jedno przypomnienie o wspólnym planie", "One reminder for the shared plan")}
          </label>
          <div className="capacity-quick">
            {[{ title: t("Poniedziałek–piątek", "Monday–Friday"), value: weekday, change: setWeekday, first: 0, last: 5 },
              { title: t("Sobota i niedziela", "Saturday and Sunday"), value: weekend, change: setWeekend, first: 5, last: 7 }]
              .map(({ title, value, change, first, last }) => <div key={first}>
                <label>{title}<input type="number" min={0} max={maxMinutes} step={1} value={value}
                  onChange={event => change(event.target.value)} /></label>
                <button type="button" disabled={!Number.isFinite(parseMinutes(value))}
                  onClick={() => setDraft({ ...draft, minutes: draft.minutes.map((day, index) =>
                    index >= first && index < last ? value : day) })}>
                  {first === 0 ? t("Ustaw dni robocze", "Set weekdays") : t("Ustaw weekend", "Set weekend")}
                </button>
              </div>)}
          </div>
          <div className="capacity-days">{days.map((day, index) => <fieldset key={day}>
            <legend>{day}</legend>
            <input type="range" min={0} max={maxMinutes} step={1} value={parseMinutes(draft.minutes[index]) || 0}
              aria-label={day + " · " + t("minuty, suwak", "minutes, slider")}
              onChange={event => setDraft({ ...draft, minutes: draft.minutes.map((value, i) => i === index ? event.target.value : value) })} />
            <label>{t("Minuty", "Minutes")}<input type="number" min={0} max={maxMinutes} step={1} required
              aria-label={day + " · " + t("minuty", "minutes")} aria-invalid={!Number.isFinite(parseMinutes(draft.minutes[index]))}
              value={draft.minutes[index]}
              onChange={event => setDraft({ ...draft, minutes: draft.minutes.map((value, i) => i === index ? event.target.value : value) })} /></label>
          </fieldset>)}</div>
          <CalendarSettings today={current.today} exceptions={current.exceptions} draft={draft.dayChanges}
            change={dayChanges => setDraft({ ...draft, dayChanges, remaining: "" })} t={t} />
          <label>{t("Dzisiaj zostało mi tyle minut (opcjonalnie)", "Minutes I still have today (optional)")}
            <input id="capacity-today-remaining" autoFocus={editToday} type="number" min={0} max={720} step={1} value={draft.remaining}
              onChange={event => setDraft({ ...draft, remaining: event.target.value, dayChanges: [] })} />
          </label>
          {!!goals?.items.length && <fieldset className="capacity-calendar-settings">
            <legend>{t("Sprawdź zmianę terminu lub limitu celu", "Simulate a change to a goal deadline or limit")}</legend>
            <label>{t("Cel do symulacji", "Goal to simulate")}<select value={draft.goalEdit?.goal_id ?? ""}
              onChange={event => {
                const goal = goals.items.find(item => item.id === event.target.value);
                setDraft({ ...draft, goalEdit: goal ? { goal_id: goal.id, goal_revision: goal.revision,
                  deadline: goal.deadline, minutes: goal.minutes } : undefined });
              }}><option value="">{t("Zachowaj ustawienia celów", "Keep goal settings")}</option>
              {goals.items.map(goal => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
            </select></label>
            {draft.goalEdit && <div className="capacity-quick">
              <label>{t("Proponowany termin", "Proposed deadline")}<input type="date" min={current.today} value={draft.goalEdit.deadline}
                onChange={event => draft.goalEdit && setDraft({ ...draft, goalEdit: { ...draft.goalEdit, deadline: event.target.value } })} /></label>
              <label>{t("Dzienny limit celu", "Daily goal limit")}<input type="number" min={1} max={720} step={1}
                value={Number.isNaN(draft.goalEdit.minutes) ? "" : draft.goalEdit.minutes}
                onChange={event => draft.goalEdit && setDraft({ ...draft, goalEdit: { ...draft.goalEdit, minutes: event.target.valueAsNumber } })} /></label>
            </div>}
          </fieldset>}
        </fieldset>
        {!valid && <p role="status">{t("Podaj liczbę całkowitą od 0 do 720 dla każdego dnia.",
          "Enter a whole number from 0 to 720 for each day.")}</p>}
        <p>{t("Suma tygodnia", "Weekly total")} · {minutes && valid ? duration(minutes.reduce((sum, value) => sum + value, 0), t) : "—"}</p>
        <div className="form-actions">
          <button className="primary" type="submit" disabled={!valid || busy || offline}>
            {busy ? t("Odczytywanie…", "Loading…") : t("Sprawdź podgląd", "Review budget")}
          </button>
          <button disabled={busy} type="button" onClick={() => close()}>{t("Anuluj", "Cancel")}</button>
        </div>
      </form>}
    </>}
  </section>;
}
