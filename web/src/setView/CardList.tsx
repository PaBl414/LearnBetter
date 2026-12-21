import { useRef, useState, type FormEvent, type ReactNode } from "react";
import type { Side } from "../cardMedia";
import type { Translate } from "../i18n";
import type { CardRow, Segment, SearchCriteria } from "./types";
import { normalizeSetQuery } from "../catalogHighlight";

export function Snippet({ segments }: { segments: Segment[] }) {
  return <>{segments.map((segment, i) => segment.hit ? <mark key={i}>{segment.text}</mark> : <span key={i}>{segment.text}</span>)}</>;
}

export function SearchBox({ value, criteria, t, onValue, onQuery, onSide, onMatch, onComposition, composing }:{
  value:string; criteria:SearchCriteria; t:Translate; onValue:(value:string)=>void; onQuery:(value:string)=>void;
  onSide:(side:SearchCriteria["side"])=>void; onMatch:(match:SearchCriteria["match"])=>void;
  onComposition:(composing:boolean)=>void; composing:boolean;
}){
  const valid = Array.from(normalizeSetQuery(value)).length <= 100;
  return <form className="set-search" role="search" onSubmit={event=>{
    event.preventDefault();
    if(valid&&!composing)onQuery(value);
  }}>
    <label className="set-search-input">{t("Szukaj w zestawie","Search this set")}
      <div className="set-search-field"><input type="search" value={value}
        aria-invalid={!valid} aria-describedby={!valid?"set-search-limit":undefined}
        onChange={event=>onValue(event.target.value)} onCompositionStart={()=>onComposition(true)}
        onCompositionEnd={event=>{onValue(event.currentTarget.value);onComposition(false);}} />
        <button type="button" disabled={!value} onClick={()=>{onValue("");onQuery("");}}>{t("Wyczyść","Clear")}</button></div>
    </label>
    <label>{t("Szukaj w","Search in")} <select value={criteria.side} onChange={event=>onSide(event.target.value as SearchCriteria["side"])}>
      <option value="both">{t("Obie strony","Both sides")}</option>
      <option value="front">{t("Pojęcie","Term")}</option>
      <option value="back">{t("Definicja","Definition")}</option>
    </select></label>
    <label className="set-literal"><input type="checkbox" checked={criteria.match==="literal"}
      onChange={event=>onMatch(event.target.checked?"literal":"loose")}/>{t("Dokładna pisownia","Exact spelling")}</label>
    {!valid&&<p id="set-search-limit" role="alert">{t("Zapytanie może mieć najwyżej 100 znaków po usunięciu zbędnych odstępów.","Search may contain at most 100 characters after collapsing spaces.")}</p>}
  </form>;
}

export function Pagination({ page, count, t, onPage, disabled = false }:{
  page:number;count:number;t:Translate;onPage:(page:number)=>void;disabled?:boolean;
}){
  const [entry,setEntry]=useState(String(page));
  function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    const number=Number(entry);
    if(Number.isInteger(number)&&number>=1&&number<=count)onPage(number);
  }
  if(count===0)return null;
  return <nav className="set-pagination" aria-label={t("Strony fiszek","Card pages")}>
    <button disabled={disabled||page<=1} onClick={()=>onPage(page-1)}>{t("Poprzednia","Previous")}</button>
    <span aria-live="polite">{page} {t("z","of")} {count}</span>
    <button disabled={disabled||page>=count} onClick={()=>onPage(page+1)}>{t("Następna","Next")}</button>
    {count>1&&<form onSubmit={submit}><label>{t("Przejdź do","Go to")} <input type="number" min={1} max={count} step={1} required value={entry}
      disabled={disabled} onChange={event=>setEntry(event.target.value)}/></label>
      <button disabled={disabled}>{t("Idź","Go")}</button></form>}
  </nav>;
}

export function CardList({ items, page, pages, matched, total, active, selected, practice, answer, revealed, filters,
  t, onOpen, onSelect, onPage, onStar, onReveal, onNext, onReview, disabled, starsDisabled, showingSelected, controls }:{
  items:CardRow[];page:number;pages:number;matched:number;total:number;active?:string;selected:Set<string>;
  practice:boolean;answer:Side;revealed?:string;t:Translate;onOpen:(row:CardRow)=>void;
  filters:SearchCriteria["filters"];
  onSelect:(row:CardRow,checked:boolean,shift:boolean)=>void;onPage:(page:number)=>void;onStar:(row:CardRow)=>void;
  onReveal:(row:CardRow)=>void;onNext:()=>void;onReview:(row:CardRow)=>void;
  disabled:boolean;starsDisabled:boolean;showingSelected:boolean;controls?:ReactNode;
}){
  const shift = useRef(false);
  return <section className="panel set-list" aria-labelledby="set-list-title">
    <div className="set-list-heading"><h2 id="set-list-title" tabIndex={-1}>{showingSelected?t("Zaznaczone fiszki","Selected cards"):t("Fiszki","Cards")}</h2>
      <span role="status">{matched} {t("z","of")} {total}</span></div>
    {controls}
    {!items.length && <p>{showingSelected?t("Brak dostępnych fiszek na tej stronie.","No selected cards are available on this page."):
      t("Brak fiszek pasujących do kryteriów.","No cards match your criteria.")}</p>}
    {items.length > 0 && <ul className="set-rows" role="list">{items.map((row,index)=>{
      const concealed = practice && revealed !== row.id;
      return <li key={row.id} id={"card-"+row.id} tabIndex={-1} data-active={active===row.id}
        data-selected={selected.has(row.id)} style={{order: index * 2 + 2}}>
        <label className="set-row-select" onPointerDown={event=>{shift.current=event.shiftKey;}}
          onClickCapture={event=>{if(event.shiftKey)shift.current=true;}}>
          <input type="checkbox" checked={selected.has(row.id)} disabled={disabled}
          aria-label={t("Zaznacz fiszkę do sesji","Select card for study")+" "+row.number}
          onKeyDown={event=>{if(event.key===" ")shift.current=event.shiftKey;}}
          onChange={event=>{onSelect(row,event.target.checked,shift.current);shift.current=false;}}/></label>
        <button type="button" className="set-row-open" aria-current={active===row.id?"true":undefined}
          aria-label={practice?t("Otwórz fiszkę","Open card")+" "+row.number:undefined}
          aria-describedby={practice?"visible-card-"+row.id:undefined} onClick={()=>onOpen(row)}>
          <span className="set-row-number">{row.number}</span>
          <span className="set-row-words" id={"visible-card-"+row.id}>
            {(!concealed||answer!=="front")&&<span className="set-term"><Snippet segments={row.front}/></span>}
            {(!concealed||answer!=="back")&&<span className="set-definition"><Snippet segments={row.back}/></span>}
            {concealed&&row[answer].some(segment=>segment.hit)&&<span className="muted">{t("Trafienie po drugiej stronie","Match on the hidden side")}</span>}
            {filters.without_written&&row.reasons.includes("without_written")&&<small>{t("Brak poprawnej odpowiedzi pisemnej w tym kierunku","No correct independent written answer in this direction")}</small>}
            {filters.new&&row.reasons.includes("new")&&<small>{t("Nowa", "New")}</small>}
            {row.due_state&&<small>{row.due_state==="ready"?t("Powtórka już dostępna","Review available now"):t("Powtórka później dziś","Review later today")}</small>}
            {row.reasons.includes("errors")&&<small>{t("Do poprawy","Needs practice")} · {row.error_count} {t("błędów w ostatnich próbach","errors in recent attempts")}</small>}
          </span>
          {!practice&&<span className="set-row-markers">{row.has_image&&<span title={t("Obraz","Image")}>▧<span className="sr-only">{t("Obraz","Image")}</span></span>}
            {row.has_audio&&<span title={t("Nagranie","Recording")}>♫<span className="sr-only">{t("Nagranie","Recording")}</span></span>}</span>}
        </button>
        <button type="button" className="set-row-star" aria-pressed={row.starred} disabled={starsDisabled} onClick={()=>onStar(row)}
          aria-label={t("Gwiazdka fiszki","Star card")+" "+row.number}>{row.starred?"★":"☆"}</button>
        {practice&&<div className="set-row-practice form-actions">
          <button type="button" aria-label={(concealed?t("Odsłoń fiszkę","Reveal card"):t("Ukryj fiszkę","Hide card"))+" "+row.number}
            onClick={()=>onReveal(row)}>{concealed?t("Odsłoń","Reveal"):t("Ukryj","Hide")}</button>
          {!concealed&&<>
            <button type="button" disabled={row.result_position>=matched} onClick={onNext}>{t("Dalej","Next")}</button>
            <button type="button" disabled={disabled||selected.has(row.id)} onClick={()=>onReview(row)}>{t("Dodaj do powtórki","Add for review")}</button>
          </>}
        </div>}
      </li>;
    })}</ul>}
    <Pagination key={page} page={page} count={pages} t={t} onPage={onPage} disabled={disabled}/>
  </section>;
}
