import { useEffect, useRef, useState } from "react";
import { CardAudio, Rich, type Side } from "../cardMedia";
import type { Settings } from "../api";
import type { Translate } from "../i18n";
import type { ComparisonCard, PairDetail } from "./types";

type Fragments = [string, string, string];

function difference(values: string[], languages: (string | null | undefined)[]): Fragments[] | undefined {
  if (typeof Intl.Segmenter !== "function" || languages[0] !== languages[1] ||
    values.some(value => Array.from(value).length > 300 || /[$*_`~\n\[\]<>\\]/.test(value))) return;
  const segmenter = new Intl.Segmenter(languages[0] ?? undefined, { granularity: "grapheme" });
  const [a, b] = values.map(value => Array.from(segmenter.segment(value), item => item.segment));
  const size = Math.min(a.length, b.length);
  let head = 0, tail = 0;
  while (head < size && a[head] === b[head]) head++;
  while (tail < size - head && a[a.length - tail - 1] === b[b.length - tail - 1]) tail++;
  if (head === a.length && head === b.length) return;
  return [a, b].map(units => [units.slice(0, head).join(""), units.slice(head, units.length - tail).join(""),
    units.slice(units.length - tail).join("")]);
}

export function Comparison({ cards, direction, evidence, focus, settings, t }: {
  cards: ComparisonCard[]; direction: Side; evidence?: PairDetail["evidence"]; focus?: string; settings: Settings; t: Translate;
}) {
  const [highlight, setHighlight] = useState(true);
  const [playing, setPlaying] = useState<number>();
  const difficult = useRef<HTMLElement>(null);
  useEffect(() => { difficult.current?.focus(); }, [focus]);
  const prompt = direction === "front" ? "back_language" : "front_language";
  const answer = direction === "front" ? "front_language" : "back_language";
  const prompts = highlight ? difference(cards.map(card => card.prompt), cards.map(card => card[prompt])) : undefined;
  const answers = highlight ? difference(cards.map(card => card.answer), cards.map(card => card[answer])) : undefined;
  function value(text: string, parts?: Fragments) {
    return parts ? <>{parts[0]}<mark>{parts[1]}</mark>{parts[2]}</> : <Rich text={text} />;
  }
  return <>
    <label className="contrast-highlight"><input type="checkbox" checked={highlight} onChange={event => setHighlight(event.target.checked)} />
      {t("Wyróżnij różnice w zapisie", "Highlight differences in spelling")}</label>
    <div className="contrast-comparison">
      {cards.map((card, index) => {
        const label = index ? "B" : "A";
        const previous = evidence?.find(item => item.from_a === !index);
        const selected = focus === card.id;
        return <section className={"contrast-card" + (selected ? " contrast-focus" : "")} key={card.id}
          ref={selected ? difficult : undefined} tabIndex={selected ? -1 : undefined} aria-label={t("Fiszka", "Card") + " " + label}>
          <div>
            <h3>{label} · {t("Pytanie", "Prompt")}</h3>
            <div lang={card[prompt] ?? undefined}>{value(card.prompt, prompts?.[index])}</div>
          </div>
          <div>
            <h3>{label} · {t("Poprawnie", "Correct answer")}</h3>
            <div lang={card[answer] ?? undefined}>{value(card.answer, answers?.[index])}</div>
          </div>
          <div>
            {previous && <><h3>{label} · {t("Pomyłka", "Mix-up")} · {index ? "B → A" : "A → B"}</h3><p>{previous.given}</p></>}
          </div>
          <div>
            <button type="button" aria-expanded={playing === index} onClick={() => setPlaying(playing === index ? undefined : index)}>
              {t("Odsłuchaj", "Listen to")} {label}</button>
            {playing === index && <CardAudio key={card.id} card={card} side={direction} t={t} settings={settings}
              defaultLanguage={card.language} autoplay={Boolean(settings.local.volume ?? settings.global.volume)}
              speakOnMount={Boolean(settings.local.volume ?? settings.global.volume)} />}
          </div>
        </section>;
      })}
    </div>
  </>;
}
