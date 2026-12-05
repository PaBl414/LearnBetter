import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api } from "./api";
import { Rich } from "./cardMedia";
import type { CatalogSet } from "./catalog";
import type { Translate } from "./i18n";

export function PrintPage({ t }: { t: Translate }) {
  const { id = "" } = useParams();
  const result = useQuery({ queryKey: ["library", id], queryFn: () => api<CatalogSet>("catalog/set/" + id) });
  const [mode, setMode] = useState<"list" | "cards" | "worksheet">("list");
  if (result.isPending) return <p>{t("Przygotowuję podgląd…", "Preparing preview…")}</p>;
  if (result.isError) return <p role="alert">{t("Brak zestawu.", "Set unavailable.")}</p>;
  const set = result.data;
  const sheets = Array.from({ length: Math.ceil(set.cards.length / 8) }, (_, index) => set.cards.slice(index * 8, index * 8 + 8));

  return <section className="print-view">
    <div className="print-tools form-actions">
      <Link to={"/material/" + id}>{t("← Wróć", "← Back")}</Link>
      <label>{t("Układ A4", "A4 layout")} <select value={mode} onChange={event => setMode(event.target.value as typeof mode)}>
        <option value="list">{t("Lista", "List")}</option><option value="cards">{t("Fiszki dwustronne", "Duplex cards")}</option>
        <option value="worksheet">{t("Arkusz z kluczem", "Worksheet and key")}</option>
      </select></label>
      <button onClick={() => window.print()}>{t("Drukuj lub zapisz PDF", "Print or save PDF")}</button>
      {mode === "cards" && <span>{t("Kartka A4, dwustronnie wzdłuż długiej krawędzi, skala 100%.", "A4, double-sided on the long edge, 100% scale.")}</span>}
    </div>
    {mode === "cards" ? sheets.flatMap((sheet, page) => (["front", "back"] as const).map(side =>
      <div className="print-sheet print-grid" key={page + side} aria-label={side === "front" ? t("Awers", "Front") : t("Rewers", "Back")}>
        {Array.from({ length: 8 }, (_, position) => {
          const index = side === "front" ? position : position ^ 1;
          const card = sheet[index];
          return <div className="print-cell" key={position} data-slot={index + 1}>{card && <Rich text={card[side]} />}</div>;
        })}
      </div>
    )) : <>
      <div className="print-sheet">
        <h1 id="page-title" tabIndex={-1}>{set.title}</h1>
        {mode === "list" ? <ol>{set.cards.map(card => <li key={card.id}><Rich text={card.front} /><Rich text={card.back} /></li>)}</ol>
          : <ol>{set.cards.map(card => <li className="worksheet-prompt" key={card.id}><Rich text={card.front} /><div /></li>)}</ol>}
      </div>
      {mode === "worksheet" && <div className="print-sheet print-key">
        <h2>{t("Klucz odpowiedzi", "Answer key")}</h2><ol>{set.cards.map(card => <li key={card.id}><Rich text={card.back} /></li>)}</ol>
      </div>}
    </>}
  </section>;
}
