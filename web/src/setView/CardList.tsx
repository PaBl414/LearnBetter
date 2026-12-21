import { useState, type FormEvent, type ReactNode } from "react";
import type { Side } from "../cardMedia";
import type { Translate } from "../i18n";
import type { RowsResult, CardRow, Segment, SearchCriteria } from "./types";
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

export function CardList({ result, active, selected, hidden, t, onOpen, onSelect, onPage, disabled, controls }:{
  result:RowsResult;active?:string;selected:Set<string>;hidden:Side|null;t:Translate;onOpen:(row:CardRow)=>void;
  onSelect:(row:CardRow,checked:boolean,shift:boolean)=>void;onPage:(page:number)=>void;disabled:boolean;controls?:ReactNode;
}){
  return <section className="panel set-list" aria-labelledby="set-list-title">
    <div className="set-list-heading"><h2 id="set-list-title">{t("Fiszki","Cards")}</h2><span role="status">{result.matched} {t("z","of")} {result.total}</span></div>
    {controls}
    {!result.items.length ? <p>{t("Brak fiszek pasujących do wyszukiwania.","No cards match your search.")}</p> : <>
      <ul className="set-rows">{result.items.map(row=><li key={row.id} id={"card-"+row.id} tabIndex={-1} data-active={active===row.id}>
        <label className="set-row-select"><input type="checkbox" checked={selected.has(row.id)} disabled={disabled}
          aria-label={t("Zaznacz fiszkę","Select card")+" "+row.number}
          onChange={event=>onSelect(row,event.target.checked,event.nativeEvent instanceof MouseEvent&&event.nativeEvent.shiftKey)}/></label>
        <button type="button" className="set-row-open" aria-current={active===row.id?"true":undefined} onClick={()=>onOpen(row)}>
          <span className="set-row-number">{row.number}</span>
          <span className="set-row-words">
            {hidden!=="front"&&<span className="set-term"><Snippet segments={row.front}/></span>}
            {hidden!=="back"&&<span className="set-definition"><Snippet segments={row.back}/></span>}
          </span>
          <span className="set-row-markers">{row.starred&&<span title={t("Z gwiazdką","Starred")}>★<span className="sr-only">{t("Z gwiazdką","Starred")}</span></span>}
            {row.has_image&&<span title={t("Obraz","Image")}>▧<span className="sr-only">{t("Obraz","Image")}</span></span>}
            {row.has_audio&&<span title={t("Nagranie","Recording")}>♫<span className="sr-only">{t("Nagranie","Recording")}</span></span>}</span>
        </button>
      </li>)}</ul>
      <Pagination key={result.page} page={result.page} count={result.page_count} t={t} onPage={onPage} disabled={disabled}/>
    </>}
  </section>;
}
