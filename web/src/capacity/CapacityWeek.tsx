import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Settings } from "../api";
import type { Translate } from "../i18n";
import type { CalendarDay, Profile } from "./api";
import CapacityStart from "./CapacityStart";
import "./capacity.css";

const minutes = (milliseconds: number) => Math.floor(milliseconds / 60000) + " min";
const dateLabel = (value: string, language: string) => new Date(value + "T12:00:00Z").toLocaleDateString(language, {
  weekday: "short", day: "numeric", month: "short", timeZone: "UTC",
});

export default function CapacityWeek({ profile, settings, offline, t }: {
  profile: Profile; settings: Settings; offline: boolean; t: Translate;
}) {
  const plan = profile.projection;
  const [selected, setSelected] = useState("");
  const [week, setWeek] = useState(0);
  const [showTime, setShowTime] = useState(false);
  const [names, setNames] = useState(false);
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  if (!plan) return null;
  const days = plan.days.slice(week * 7, week * 7 + 7);
  const day = days.find(item => item.day === selected) ?? days[0];
  const hideTime = (settings.local.hide_time ?? settings.global.hide_time) && !showTime;
  const language = settings.local.language ?? settings.global.language;
  const next = Object.values(plan.goals).map(goal => goal.deadline).sort()[0];
  const count = Object.values(plan.unplaced).reduce((sum, value) => sum + value, 0);
  const shortReasons: Record<string, string> = {
    insufficient_time: t("Za mało czasu", "Insufficient time"),
    beyond_horizon: t("Poza okresem prognozy", "Beyond the forecast"),
    no_common_day: t("Brak wspólnego dnia", "No shared day"),
    deferred: t("Odłożone", "Deferred"),
  };
  const questionKinds: Record<string, string> = {
    written: t("pisanie", "written"), choice: t("wybór", "choice"), cloze: t("luki", "cloze"),
    number: t("liczby", "numbers"), formula: t("wzory", "formulae"),
    image: t("obraz", "image"), diagram: t("diagram", "diagram"),
  };
  function choose(candidate: CalendarDay, focus = false) {
    setSelected(candidate.day);
    if (focus) buttons.current.get(candidate.day)?.focus();
  }
  return <section className="panel capacity-week">
    <div className="title-row"><h2>{t("Mój tydzień", "My week")}</h2>
      <p>{t("Dzisiaj", "Today")} · {dateLabel(plan.today, language)}
        {!hideTime && " · " + t("Wolny czas", "Free time") + " " + minutes(plan.days[0].free_ms)}
        {next && " · " + t("Najbliższy termin", "Next deadline") + " " + next}</p></div>
    <div className="form-actions">
      <button disabled={week === 0} onClick={() => setWeek(week - 1)}>{t("Poprzedni tydzień", "Previous week")}</button>
      <button onClick={() => { setWeek(0); setSelected(plan.today); }}>{t("Dzisiaj", "Today")}</button>
      <button disabled={week >= 3} onClick={() => setWeek(week + 1)}>{t("Następny tydzień", "Next week")}</button>
      {hideTime && <button onClick={() => setShowTime(true)}>{t("Pokaż minuty", "Show minutes")}</button>}
    </div>
    <div className="capacity-week-grid" aria-label={t("Dni tygodnia", "Week days")}>{days.map((item, index) =>
      <button key={item.day} type="button" aria-pressed={day.day === item.day}
        aria-current={item.day === plan.today ? "date" : undefined} onClick={() => choose(item)}
        ref={node => { if (node) buttons.current.set(item.day, node); else buttons.current.delete(item.day); }}
        onKeyDown={event => {
          const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 :
            event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
          if (!step || !days[index + step]) return;
          event.preventDefault(); choose(days[index + step], true);
        }}>
        <strong>{dateLabel(item.day, language)}</strong>
        <span>{item.day === plan.today ? t("Dzisiaj", "Today") + " · " : ""}
          {item.cap_ms === 0 ? t("Wolne", "Off") : hideTime ? item.blocks.length + " " + t("bloków", "blocks") : minutes(item.planned_ms)}</span>
        {!hideTime && <meter aria-hidden="true" min={0} max={Math.max(1, ...days.map(value => Math.max(value.cap_ms, value.active_ms)))}
          value={item.planned_ms + item.active_ms + item.reserved_ms} />}
      </button>)}</div>
    <section aria-label={dateLabel(day.day, language)}>
      <h3>{dateLabel(day.day, language)}</h3>
      {day.deadlines.length > 0 && <p>{t("Terminy", "Deadlines")} · {day.deadlines.map(id => plan.goals[id]?.title).filter(Boolean).join(", ")}</p>}
      <p>{hideTime ? day.blocks.length + " " + t("zaplanowanych bloków", "planned blocks") :
        [minutes(day.active_ms) + " " + t("nauki", "studied"), minutes(day.planned_ms) + " " + t("w planie", "planned"),
          minutes(day.free_ms) + " " + t("wolne", "free")].join(" · ")}</p>
      {!hideTime && day.over_ms > 0 && <p>{t("O tyle dłużej", "Over budget by")} · {minutes(day.over_ms)}</p>}
      {!hideTime && day.reserved_ms > 0 && <p>{t("Czas zarezerwowany na trwającą lekcję", "Time reserved for the current lesson")}
        {" · " + minutes(day.reserved_ms)}</p>}
      {day.blocks.length > 0 ? <ol>{day.blocks.map(block => <li key={block.id}>
        <details><summary>{hideTime ? "" : block.minutes + " min · "}{block.planned_questions} {t("pytań", "questions")}
          {block.goal_ids.length > 0 && " · " + block.goal_ids.map(id => plan.goals[id]?.title).filter(Boolean).join(", ")}
          {block.shared_count > 0 && " · " + block.shared_count + " " + t("wspólnych", "shared")}</summary>
          <p>{t("Dlaczego teraz?", "Why now?")} {block.lead && plan.goals[block.lead]
            ? plan.goals[block.lead].title + " · " + plan.goals[block.lead].deadline : t("Powtórki", "Reviews")}</p>
          {block.lead && block.last_chance_goals.includes(block.lead) &&
            <p>{t("Ostatni dostępny dzień", "Last available day")}</p>}
          <p>{block.repair_count ? block.repair_count + " " + t("pytań do poprawy", "questions to repair") :
            Object.entries(block.by_kind).map(([kind, total]) => total + " × " + (questionKinds[kind] ?? kind)).join(" · ")}</p>
          <p>{block.estimate_source === "own" ? t("Szacunek z Twoich pomiarów", "Estimate from your activity") :
            block.estimate_source === "mixed" ? t("Szacunek mieszany", "Mixed timing estimate") : t("Szacunek domyślny", "Default timing estimate")}</p>
          {!hideTime && <p>{t("Zapas w bloku", "Time left in the block")} · {block.spare_seconds} s</p>}
          {block.strengthen_count > 0 && <p>{t("Dalsze utrwalenie", "Further practice")} · {block.strengthen_count}</p>}
          {block.available_after && block.day !== plan.today && <p>{t("Po", "After")} {
            new Date(block.available_after).toLocaleString(language, { timeZone: plan.timezone })}</p>}
        </details>
      </li>)}</ol> : day.free_ms > 0 && day.free_ms < 300000 &&
        <p><Link to="/flashcards">{t("Zrób krótki przegląd fiszek", "Do a short flashcard review")}</Link></p>}
      {day.day === plan.today && <CapacityStart block={day.blocks[0] ?? null} resumable={plan.resumable_id}
        revision={profile.revision} settings={settings} offline={offline} t={t} />}
    </section>
    {count > 0 && <details id="capacity-shortfall"><summary>{t("W tym planie brakuje miejsca na", "This plan leaves out")}{" "}{count} {t("pozycji", "items")}</summary>
      <ul>{Object.entries(plan.unplaced).map(([reason, total]) => <li key={reason}>{shortReasons[reason] ?? reason} · {total}</li>)}</ul>
    </details>}
    {plan.excluded.unsupported > 0 && <p>{t("Pominięta niedostępna treść", "Unavailable content excluded")} · {plan.excluded.unsupported}</p>}
    {plan.expired_goals.length > 0 && <details><summary>{t("Cele po terminie", "Goals past the deadline")}</summary>
      <ul>{plan.expired_goals.map(goal => <li key={goal.id}>{goal.title} · {goal.deadline}</li>)}</ul></details>}
    {plan.remaining_reviews > 0 && <p><Link to="/flashcards?review=1">{t("Pozostałe powtórki FSRS", "Other FSRS reviews")}
      {" · " + plan.remaining_reviews}</Link></p>}
    <div className="form-actions">
      <label className="capacity-toggle"><input type="checkbox" checked={names} onChange={event => setNames(event.target.checked)} />
        {t("Dodaj nazwy celów do pliku", "Include goal names in the file")}</label>
      <a href={"/api/v1/progress/capacity/calendar.ics?language=" + language + (names ? "&include_titles=true" : "")}>
        {t("Pobierz kalendarz ICS", "Download ICS calendar")}</a>
    </div>
    <p>{t("Pobrany kalendarz jest kopią planu z tej chwili.", "The downloaded calendar is a copy of the current plan.")}</p>
  </section>;
}
