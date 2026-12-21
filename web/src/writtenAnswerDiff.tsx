import type { Translate } from "./i18n";

export type AnswerDiffPart = { kind: string; given: string; expected: string };

export function WrittenAnswerDiff({ parts, t }: { parts: AnswerDiffPart[]; t: Translate }) {
  const given = parts.map(part => part.given).join("");
  const expected = parts.map(part => part.expected).join("");
  const comparison = <dl className="written-answer-diff">
    <dt>{t("Twoja odpowiedź", "Your answer")}</dt>
    <dd>{given ? parts.map((part, index) => part.kind === "equal"
      ? <span key={index}>{part.given}</span> : part.given && <del key={index}>{part.given}</del>)
      : t("Brak odpowiedzi", "No answer")}</dd>
    <dt>{t("Oceniany wzorzec", "Graded model answer")}</dt>
    <dd>{parts.map((part, index) => part.kind === "equal"
      ? <span key={index}>{part.expected}</span> : part.expected && <ins key={index}>{part.expected}</ins>)}</dd>
  </dl>;
  return Math.max(given.length, expected.length) > 400
    ? <details><summary>{t("Pokaż różnice", "Show differences")}</summary>{comparison}</details>
    : comparison;
}
