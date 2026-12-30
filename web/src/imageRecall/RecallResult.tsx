import { useState } from "react";
import { Link } from "react-router-dom";
import type { Translate } from "../i18n";
import RecallMap from "./RecallMap";
import { setupLink, type RecallSession } from "./model";

export default function RecallResult({ session, t }: { session: RecallSession; t: Translate }) {
  const [hardOnly, setHardOnly] = useState(false);
  const [selected, setSelected] = useState<string>();
  const [showRequest, setShowRequest] = useState(0);
  const scores = (session.results ?? []).slice().sort((a, b) => a.number - b.number);
  const statuses = Object.fromEntries(scores.map(result => [result.id, result.first.correct && !result.first.helped
    ? "correct" : result.retry?.correct && !result.retry.helped ? "repaired" : "hard"]));
  const hard = scores.filter(item => statuses[item.id] !== "correct").map(item => item.id);
  const labels = { correct: t("Samodzielnie", "Independent"), repaired: t("Poprawione", "Repaired"), hard: t("Nadal trudne", "Still difficult") };
  const totals = session.totals;

  return <section className="panel">
    <h1 id="page-title" tabIndex={-1}>{t("Wynik rundy", "Round results")}</h1>
    <p>{t("Pierwsze próby", "First attempts")} {totals.first_hits}/{totals.first_total} · {totals.retry_total
      ? t("Poprawione", "Repaired") + " " + totals.retry_hits + "/" + totals.retry_total : t("Bez poprawek", "No retries")}</p>
    <div className="recall-columns">
      {session.image && session.geometry && <RecallMap image={session.image} frame={session.frame} regions={session.geometry}
        selected={selected} t={t} statuses={statuses} showRequest={showRequest} />}
      <div>
        <label><input type="checkbox" checked={hardOnly} onChange={event => setHardOnly(event.target.checked)} />
          {t("Tylko trudne", "Needs work only")}</label>
        <ul className="recall-region-list recall-results">
          {scores.filter(result => !hardOnly || hard.includes(result.id)).map(result => <li key={result.id}>
            <button type="button" aria-pressed={selected === result.id}
              onClick={() => { setSelected(result.id); setShowRequest(number => number + 1); }}>
              {result.number} · {result.label}
            </button>
            <p>{labels[statuses[result.id] as keyof typeof labels]}{result.streak >= 2 &&
              " · " + t("Dwa razy samodzielnie", "Twice independently")}</p>
            <p>{t("Pierwsza próba", "First attempt")} · {result.first.helped ? t("Z pomocą", "With help") :
              result.first.correct ? t("Trafienie", "Correct") : t("Brak trafienia", "Miss")}
              {result.retry && " · " + t("Poprawka", "Retry") + " · " + (result.retry.helped ? t("Z pomocą", "With help") :
                result.retry.correct ? t("Trafienie", "Correct") : t("Brak trafienia", "Miss"))}</p>
            {result.definition && <details><summary>{t("Opis", "Description")}</summary><p>{result.definition}</p></details>}
          </li>)}
        </ul>
      </div>
    </div>
    <div className="recall-actions">
      {hard.length > 0 && <Link className="button primary"
        to={setupLink(session.card_id, session.side, { mode: session.mode, frame: session.frame_option, diacritics: session.diacritics, region_ids: hard })}>
        {t("Powtórz miejsca", "Retry regions")} · {hard.length}</Link>}
      <Link to={session.material_id ? "/material/" + session.material_id : "/library"}>{t("Zakończ", "Done")}</Link>
    </div>
  </section>;
}
