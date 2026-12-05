import { useState } from "react";
import type { Translate } from "./i18n";

export type AuthorRules = {
  aliases?: string[];
  required?: string[];
  required_aliases?: string[][];
  ordered?: boolean;
  choice_all?: boolean;
  formula?: boolean;
  numeric?: { value: string; unit: string; tolerance: string; relative: boolean } | null;
  cloze?: { prompt: string; answers: string[][] } | null;
  rubric?: { sample: string; criteria: { label: string; points: number }[] } | null;
};

const lines = (raw: string) => raw.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
const groups = (raw: string) => lines(raw).map(line => line.split("|").map(item => item.trim()).filter(Boolean)).filter(row => row.length);

export function AssessmentEditor({ value, t, change }: {
  value?: AuthorRules; t: Translate; change: (rules: AuthorRules) => void;
}) {
  const [message, setMessage] = useState("");
  const rules = value ?? {};
  const required = (rules.required ?? []).map((item, index) => [item, ...(rules.required_aliases?.[index] ?? [])].join(" | "));
  return <form className="catalog-form assessment-editor" onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const get = (name: string) => String(form.get(name) ?? "").trim();
    const expected = groups(get("required"));
    const cloze = groups(get("cloze_answers"));
    const criteria = lines(get("criteria")).map(row => {
      const match = /^(\d+)\s*\|\s*(.+)$/.exec(row);
      return match ? { points: Number(match[1]), label: match[2] } : { points: 0, label: row };
    });
    const aliases = lines(get("aliases"));
    const prompt = get("prompt"), sample = get("sample");
    const slots = [...prompt.matchAll(/\{\{([1-9][0-9]?)\}\}/g)].map(match => Number(match[1]));
    if ((form.has("choice_all") && !expected.length) || expected.length > 12 || aliases.length > 16 ||
        [...expected, ...cloze].some(row => row.length > 16 || row.some(item => item.length > 512)) ||
        aliases.some(item => item.length > 512) ||
        ((prompt || cloze.length) && (!cloze.length || cloze.length > 12 || slots.length !== cloze.length || slots.some((slot, i) => slot !== i + 1))) ||
        ((sample || criteria.length) && (!sample || !criteria.length || criteria.length > 12 || criteria.some(item => item.points < 1 || item.points > 20 || item.label.length > 512)))) {
      setMessage(t("Sprawdź numerację luk, liczbę odpowiedzi i zapis kryteriów.", "Check blank numbers, number of answers, and rubric format."));
      return;
    }
    const value = get("value").replace(",", ".");
    const tolerance = get("tolerance").replace(",", ".") || "0";
    if (value && (!/^[+-]?(?:\d{1,16}(?:\.\d{1,20})?|\.\d{1,20})$/.test(value) ||
        !/^\+?(?:\d{1,16}(?:\.\d{1,20})?|\.\d{1,20})$/.test(tolerance))) {
      setMessage(t("Podaj liczbę i nieujemną tolerancję.", "Enter a number and a non-negative tolerance."));
      return;
    }
    change({ aliases, required: expected.map(row => row[0]), required_aliases: expected.map(row => row.slice(1)),
      ordered: form.has("ordered"), choice_all: form.has("choice_all"), formula: form.has("formula"),
      numeric: value ? { value, unit: get("unit"), tolerance, relative: form.has("relative") } : null,
      cloze: prompt ? { prompt, answers: cloze } : null,
      rubric: sample ? { sample, criteria } : null });
    setMessage(t("Reguły dodane do szkicu.", "Rules applied to the draft."));
  }}>
    <label>{t("Aliasy strony (po jednym w wierszu)", "Side aliases (one per line)")}
      <textarea name="aliases" defaultValue={rules.aliases?.join("\n") ?? ""} /></label>
    <label>{t("Wymagane odpowiedzi (po jednej w wierszu, aliasy oddziel |)", "Required answers (one per line, separate aliases with |)")}
      <textarea name="required" defaultValue={required.join("\n")} /></label>
    <label><input type="checkbox" name="ordered" defaultChecked={rules.ordered} /> {t("Wymagaj kolejności", "Require order")}</label>
    <label><input type="checkbox" name="choice_all" defaultChecked={rules.choice_all} /> {t("Zezwól na wybór wielu wymaganych odpowiedzi", "Allow selecting multiple required answers")}</label>
    <label><input type="checkbox" name="formula" defaultChecked={rules.formula} /> {t("Sprawdzaj jako wzór, z uwzględnieniem wielkości liter", "Grade as a case-sensitive formula")}</label>
    <fieldset className="catalog-form"><legend>{t("Odpowiedź liczbowa", "Numerical answer")}</legend>
      <label>{t("Wartość (pusta wyłącza pytanie liczbowe)", "Value (leave blank to disable)")}<input name="value" maxLength={40} defaultValue={rules.numeric?.value} inputMode="decimal" /></label>
      <label>{t("Jednostka", "Unit")}<input name="unit" maxLength={40} defaultValue={rules.numeric?.unit} /></label>
      <label>{t("Tolerancja", "Tolerance")}<input name="tolerance" maxLength={40} defaultValue={rules.numeric?.tolerance} inputMode="decimal" /></label>
      <label><input type="checkbox" name="relative" defaultChecked={rules.numeric?.relative} /> {t("Względna (0,01 = 1%)", "Relative (0.01 = 1%)")}</label>
    </fieldset>
    <fieldset className="catalog-form"><legend>{t("Luki", "Blanks")}</legend>
      <label>{t("Wstaw {{1}}, {{2}} itd. w miejsce luk", "Insert {{1}}, {{2}}, etc. for blanks")}
        <textarea name="prompt" maxLength={4000} defaultValue={rules.cloze?.prompt} /></label>
      <label>{t("Odpowiedzi do luk w kolejności, aliasy oddziel |", "Blank answers in order, separate aliases with |")}
        <textarea name="cloze_answers" defaultValue={rules.cloze?.answers.map(group => group.join(" | ")).join("\n")} /></label>
    </fieldset>
    <fieldset className="catalog-form"><legend>{t("Odpowiedź otwarta", "Open answer")}</legend>
      <label>{t("Odpowiedź wzorcowa", "Model answer")}<textarea name="sample" maxLength={4000} defaultValue={rules.rubric?.sample} /></label>
      <label>{t("Kryteria, jeden wiersz w formacie: punkty | treść", "One criterion per line: points | description")}
        <textarea name="criteria" defaultValue={rules.rubric?.criteria.map(item => item.points + " | " + item.label).join("\n")} /></label>
    </fieldset>
    <button>{t("Zastosuj reguły", "Apply rules")}</button>
    {message && <span role="status">{message}</span>}
  </form>;
}
