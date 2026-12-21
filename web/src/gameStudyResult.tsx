import { useState } from "react";
import { Link } from "react-router-dom";
import { Rich } from "./cardMedia";
import type { GameState } from "./games";
import type { Translate } from "./i18n";

export type GameStudy = { correct: number; answered: number; cards: number };
export type StudyResult = Pick<GameState, "study_summary" | "errors" | "orbit">;

export function GameStudyResult({ result, pairs, direction, t }: {
  result: StudyResult; pairs: boolean; direction?: "front" | "back"; t: Translate;
}) {
  const [index, setIndex] = useState<number | null>(null);
  const [flipped, setFlipped] = useState(false);
  const errors = [...new Map((result.errors ?? []).map(error => [
    pairs ? JSON.stringify([error.prompt, error.given, error.expected]) :
      error.card ?? JSON.stringify([error.prompt, error.expected]), error,
  ])).values()];
  const review = index === null ? undefined : errors[index];
  const cards = errors.flatMap(error => error.card ? [error.card] : []).slice(0, 100);
  const stats = result.study_summary;
  const accuracy = stats?.answered ? Math.round(stats.correct * 100 / stats.answered) : null;
  function showCard(next: number | null) {
    setIndex(next);
    setFlipped(false);
  }
  return <section className="panel game-study-result">
    <h2>{t("Podsumowanie nauki", "Study summary")}</h2>
    {stats && <dl className="orbit-stats">
      <div><dt>{t("Unikalne fiszki", "Unique cards")}</dt><dd>{stats.cards}</dd></div>
      <div><dt>{pairs ? t("Trafione pary", "Matched pairs") : t("Poprawne odpowiedzi", "Correct answers")}</dt>
        <dd>{stats.correct} / {stats.answered}</dd></div>
      {accuracy !== null && <div><dt>{t("Poprawność", "Accuracy")}</dt><dd>{accuracy}%</dd></div>}
      {result.orbit && <div><dt>{t("Najlepsza seria", "Best streak")}</dt><dd>{result.orbit.best}</dd></div>}
    </dl>}
    {stats?.answered === 0 && <p>{pairs ? t("Brak prób dopasowania.", "No matching attempts.") :
      t("Brak odpowiedzi w tej grze.", "No answers in this game.")}</p>}
    {!!errors.length && <>
      <details>
        <summary>{pairs ? t("Pomylone skojarzenia", "Mixed-up associations") : t("Przegląd błędów", "Review mistakes")}</summary>
        <ul className="study-card-list">{errors.map((error, row) => <li key={row}>
          <Rich text={error.prompt} />
          <p>{pairs ? t("Wybrane skojarzenie", "Chosen match") : t("Twoja odpowiedź", "Your answer")} · {
            error.given || t("brak", "empty")}</p>
          <p>{t("Oczekiwana odpowiedź", "Expected answer")} · <strong>{error.expected}</strong></p>
          {error.explanation && <Rich text={error.explanation} />}
        </li>)}</ul>
      </details>
      <div className="form-actions">
        {index === null && <button type="button" onClick={() => showCard(0)}>
          {pairs ? t("Przećwicz skojarzenia", "Practice associations") : t("Powtórz błędy", "Practice mistakes")}
        </button>}
        {!pairs && direction && cards.length > 0 && <Link to={"/flashcards?" + new URLSearchParams({
          answer: direction, cards: cards.join(","),
        })}>{t("Otwórz te fiszki", "Open these flashcards")}</Link>}
      </div>
    </>}
    {review && index !== null && <div className="flashcards">
      <p>{index + 1} / {errors.length}</p>
      <button className="flashcard" type="button" onClick={() => setFlipped(!flipped)}
        aria-label={flipped ? t("Pokaż pytanie", "Show question") : t("Pokaż odpowiedź", "Show answer")}>
        <span className="card-face"><Rich text={flipped ? review.expected : review.prompt} /></span>
      </button>
      {flipped && review.explanation && <Rich text={review.explanation} />}
      <div className="form-actions">
        <button type="button" disabled={index === 0} onClick={() => showCard(index - 1)}>{t("Poprzednia", "Previous")}</button>
        <button type="button" onClick={() => showCard(index + 1 < errors.length ? index + 1 : null)}>
          {index + 1 < errors.length ? t("Następna", "Next") : t("Zakończ powtórkę", "Finish review")}
        </button>
      </div>
    </div>}
  </section>;
}
