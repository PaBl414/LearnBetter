import "./print.css";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api } from "./api";
import { Rich } from "./cardMedia";
import type { CatalogSet } from "./catalog";
import { duplexSlot, type PrintEdge } from "./printLayout";
import type { Translate } from "./i18n";

export function PrintPage({ t }: { t: Translate }) {
  const { id = "" } = useParams();
  const result = useQuery({ queryKey: ["library", id], queryFn: () => api<CatalogSet>("catalog/set/" + id) });
  const fix=useQuery({queryKey:["study","cards-to-fix",id,result.data?.revision],queryFn:()=>api<string[]>("progress/cards-to-fix/"+id)});
  const [filter,setFilter]=useState<"all"|"star"|"fix">("all");
  const [mode, setMode] = useState<"list" | "cards" | "worksheet">("list");
  const [edge, setEdge] = useState<PrintEdge>("long");
  const [margin, setMargin] = useState(10);
  const [offsetX, setOffsetX] = useState(0);
  const [offsetY, setOffsetY] = useState(0);
  const [calibration, setCalibration] = useState(false);
  const [overflow, setOverflow] = useState<string[]>([]);
  const section = useRef<HTMLElement>(null);

  function measure() {
    return [...(section.current?.querySelectorAll<HTMLElement>(".print-cell[data-card]") ?? [])]
      .filter(node => {
        const content = node.firstElementChild as HTMLElement | null;
        return !!content && (content.scrollHeight > content.clientHeight + 1 || content.scrollWidth > content.clientWidth + 1);
      }).map(node => node.dataset.card!);
  }

  useEffect(() => {
    if (mode !== "cards" || !section.current) return;
    let active = true;
    const update = () => { if (active) setOverflow(measure()); };
    const observer = new ResizeObserver(update);
    observer.observe(section.current);
    section.current.querySelectorAll(".print-cell-content").forEach(node => observer.observe(node));
    void document.fonts.ready.then(update);
    const frame = requestAnimationFrame(update);
    return () => { active = false; observer.disconnect(); cancelAnimationFrame(frame); };
  }, [calibration, edge, margin, mode, result.data,filter,fix.data]);

  if (result.isPending) return <p>{t("Przygotowuję podgląd…", "Preparing preview…")}</p>;
  if (result.isError) return <p role="alert">{t("Brak zestawu.", "Set unavailable.")}</p>;
  const set = result.data;
  const fixIds=new Set(fix.data??[]);
  const cards=set.cards.filter(card=>filter==="all"||filter==="star"&&card.starred||filter==="fix"&&fixIds.has(card.id));
  const sheets = calibration ? [[]] :
    Array.from({ length: Math.ceil(cards.length / 8) }, (_, index) => cards.slice(index * 8, index * 8 + 8));
  const values = { "--card-margin": margin + "mm", "--reverse-x": offsetX + "mm", "--reverse-y": offsetY + "mm" } as CSSProperties;
  async function print() {
    const latest=await result.refetch();
    if(latest.isError||latest.data?.revision!==set.revision)return;
    if(filter==="fix") {const refreshed=await fix.refetch();if(refreshed.isError||JSON.stringify(refreshed.data)!==JSON.stringify(fix.data))return;}
    if(!calibration&&!cards.length)return;
    const clipped = mode === "cards" && measure().length;
    if (clipped && !window.confirm(t("Część treści może zostać obcięta. Drukować mimo to?",
      "Some content may get clipped. Print anyway?"))) return;
    window.print();
  }

  return <section className="print-view" ref={section}>
    <div className="print-tools form-actions">
      <Link to={"/material/" + id}>{t("← Wróć", "← Back")}</Link>
      <label>{t("Układ A4", "A4 layout")} <select value={mode} onChange={event => setMode(event.target.value as typeof mode)}>
        <option value="list">{t("Lista", "List")}</option><option value="cards">{t("Fiszki dwustronne", "Duplex cards")}</option>
        <option value="worksheet">{t("Arkusz z kluczem", "Worksheet and key")}</option>
      </select></label>
      <label>{t("Zakres wydruku","Print scope")}<select value={filter} onChange={event=>setFilter(event.target.value as typeof filter)}><option value="all">{t("Wszystkie","All")} ({set.cards.length})</option><option value="star">{t("Z gwiazdką","Starred")} ({set.cards.filter(card=>card.starred).length})</option><option value="fix">{t("Do poprawy","To revisit")} ({fix.isPending?"…":set.cards.filter(card=>fixIds.has(card.id)).length})</option></select></label>
      <button onClick={()=>void print()} disabled={(!calibration&&!cards.length)||(filter==="fix"&&(fix.isPending||fix.isError))}>
        {t("Drukuj lub zapisz PDF", "Print or save PDF")}</button>
      {!cards.length&&!calibration&&<p role="status">{t("Brak fiszek w tym zakresie. Zmień filtr.","No cards in this scope. Change the filter.")}</p>}
      {mode === "cards" && <>
        <label>{t("Obrót papieru", "Paper flip")} <select value={edge} onChange={event => setEdge(event.target.value as PrintEdge)}>
          <option value="long">{t("Długa krawędź", "Long edge")}</option>
          <option value="short">{t("Krótka krawędź", "Short edge")}</option>
        </select></label>
        <label>{t("Margines (mm)", "Margin (mm)")} <select value={margin} onChange={event => setMargin(Number(event.target.value))}>
          {[8, 10, 12, 15, 20].map(value => <option key={value} value={value}>{value}</option>)}
        </select></label>
        {([[t("Rewers w poziomie (mm)", "Reverse horizontal (mm)"), offsetX, setOffsetX],
          [t("Rewers w pionie (mm)", "Reverse vertical (mm)"), offsetY, setOffsetY]] as const).map(([label, value, set]) =>
          <label key={label}>{label} <input type="number" min={-6} max={6} step={0.5} value={value} onChange={event =>
            set(Math.max(-6, Math.min(6, Number(event.target.value) || 0)))} /></label>)}
        <label><input type="checkbox" checked={calibration} onChange={event => setCalibration(event.target.checked)} />
          {t("Arkusz kalibracyjny", "Calibration sheet")}</label>
        <p>{t("Drukuj w A4, w skali 100% i z wybranym obrotem. Na rewersie dodatnie przesunięcie działa w prawo lub w dół.",
          "Print on A4 at 100% with the selected flip. Positive offsets move the reverse right or down.")}</p>
        <p>{t("Arkusze", "Sheets")} · {sheets.length} · {t("Strony", "Pages")} · {sheets.length * 2}</p>
        {!!overflow.length && !calibration && <p role="alert">{t("Treść poza polem", "Content outside the cell")} · {overflow.join(", ")}</p>}
      </>}
    </div>
    {mode === "cards" ? <div className="print-duplex-preview" style={values}>
      {sheets.flatMap((sheet, page) => (["front", "back"] as const).map(side =>
        <div className="duplex-paper" data-side={side} key={page + side}
          aria-label={side === "front" ? t("Awers", "Front") : t("Rewers", "Back")}>
          <div className="duplex-grid">
            {Array.from({ length: 8 }, (_, position) => {
              const index = duplexSlot(position, side === "back", edge);
              const card = sheet[index];
              const number = page * 8 + index + 1;
              const face = side === "front" ? t("awers", "front") : t("rewers", "back");
              return <div className="print-cell" key={position} data-slot={index + 1} data-card={card ? number + " (" + face + ")" : undefined}>
                <div className="print-cell-content">{calibration ?
                  <div className="duplex-mark"><span>+</span><span>{number} · {face}</span>
                    {index === 0 && <span className="duplex-ruler">50 mm</span>}</div> :
                  card && <Rich text={card[side]} />}</div>
              </div>;
            })}
          </div>
        </div>))}
    </div> : <>
      <div className="print-sheet">
        <h1 id="page-title" tabIndex={-1}>{set.title}</h1>
        {mode === "list" ? <ol>{cards.map(card => <li key={card.id}><Rich text={card.front} /><Rich text={card.back} /></li>)}</ol>
          : <ol>{cards.map(card => <li className="worksheet-prompt" key={card.id}><Rich text={card.front} /><div /></li>)}</ol>}
      </div>
      {mode === "worksheet" && <div className="print-sheet print-key">
        <h2>{t("Klucz odpowiedzi", "Answer key")}</h2><ol>{cards.map(card => <li key={card.id}><Rich text={card.back} /></li>)}</ol>
      </div>}
    </>}
  </section>;
}
