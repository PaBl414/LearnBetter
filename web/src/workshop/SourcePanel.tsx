import { useRef,useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Translate } from "../i18n";
import { codePointOffset,newItem,type Item,type Reference,type Options } from "./workshopDraft";
import { randomUUID } from "../uuid";
type Parsed={front:string;back:string;start:number;end:number;line:number;section:string;status:"pair"|"review"|"unparsed";reason:string|null;excerpt:string};
type Props={t:Translate;offline:boolean;frozen:boolean;note:string;noteRef?:Reference;returnTo?:string;full:boolean;fullText?:string;count:number;onNote:(value:string)=>void;onRetain:(sources:{id:string;text:string}[])=>void;add:(row:Item)=>void};
export function SourcePanel({t,offline,frozen,note,noteRef,returnTo,full,count,onNote,onRetain,add}:Props){
  const [mode,setMode]=useState("auto"),[parsed,setParsed]=useState<Parsed[]>([]),[cursor,setCursor]=useState<string|null>(null);
  const [ranges,setRanges]=useState<[number,number][]>([]),[notice,setNotice]=useState(""),[busy,setBusy]=useState(false);
  const area=useRef<HTMLTextAreaElement>(null);
  function change(value:string){onNote(value);setRanges([]);setParsed([]);setCursor(null);setNotice("");}
  async function parse(more=false){
    setBusy(true);setNotice("");
    try{const result=await api<{items:Parsed[];cursor:string|null}>("workshops/parse",{text:note,mode,cursor:more?cursor:null});setParsed(result.items);setCursor(result.cursor);}
    catch{setNotice(t("Nie udało się rozpoznać tekstu.","Could not parse text."));}finally{setBusy(false);}
  }
  function selectRange(){
    if(!area.current)return;
    const a=codePointOffset(note,area.current.selectionStart),b=codePointOffset(note,area.current.selectionEnd);
    if(a>=b||ranges.some(r=>a<r[1]&&b>r[0])||ranges.length>=12){setNotice(t("Zaznacz niepusty, niepokrywający się zakres.","Select a nonempty, nonoverlapping range."));return;}
    setRanges([...ranges,[a,b] as [number,number]].sort((x,y)=>x[0]-y[0]));setNotice("");
  }
  async function cloze(){
    setBusy(true);setNotice("");
    try{const result=await api<{front:string;back:string;options:Options;warnings:string[]}>("workshops/cloze",{text:note,ranges});
      add({...newItem(result.front,result.back,noteRef?[noteRef]:[]),options:result.options});setNotice(result.warnings.length?t("Odpowiedź nadal występuje w pytaniu: ","Answer remains visible: ")+result.warnings.join(", "):"");}
    catch{setNotice(t("Nieprawidłowe luki lub zbyt długa karta.","Invalid blanks or card too long."));}finally{setBusy(false);}
  }
  return <fieldset className="panel catalog-form" disabled={frozen||busy}>
    <legend>{t("Materiał źródłowy","Source material")}</legend>
    {returnTo&&<Link to={returnTo}>{t("Wróć do dokumentu","Return to document")}</Link>}
    {noteRef&&<p role="status">{t("Cytat zweryfikowany przez serwer","Server-verified quote")}</p>}
    <textarea ref={area} aria-label={t("Notatka","Note")} rows={8} maxLength={100000} value={note} onChange={e=>change(e.target.value)}/>
    <small>{Array.from(note).length.toLocaleString()} / 100 000 · {Math.round(new TextEncoder().encode(note).length/1024)} / 512 KiB</small>
    <label className="workshop-check"><input type="checkbox" checked={full} onChange={e=>onRetain(e.target.checked&&note?[{id:randomUUID(),text:note}]:[])}/>{t("Zachowaj tekst w szkicu","Save source text in draft")}</label>
    <label>{t("Rozdzielanie","Parsing")}<select value={mode} onChange={e=>{setMode(e.target.value);setParsed([]);setCursor(null);}}><option value="auto">{t("Automatycznie","Automatic")}</option><option value="colon">{t("Hasło: opis","Term: description")}</option><option value="tab">TSV</option><option value="pipe">|</option><option value="dash">–</option></select></label>
    <div className="form-actions"><button disabled={!note.trim()||offline} onClick={()=>void parse()}>{t("Rozpoznaj pary","Find pairs")}</button><button disabled={!note.trim()||note.length>4000||count>=50} onClick={()=>add(newItem("",note,noteRef?[noteRef]:[]))}>{t("Dodaj jako odpowiedź","Add as answer")}</button></div>
    {parsed.length>0&&<div className="workshop-list">{parsed.map(r=><article key={r.start} className="workshop-parse"><small>{r.section} · {t("Wiersz","Line")} {r.line} · {r.status==="pair"?t("Para","Pair"):r.status==="review"?t("Do sprawdzenia","Review"):t("Nierozpoznane","Unparsed")}</small><strong>{r.front}</strong>{r.back&&<p>{r.back}</p>}<button disabled={count>=50} onClick={()=>add(newItem(r.front,r.back,noteRef?[noteRef]:[]))}>{t("Dodaj propozycję","Add proposal")}</button></article>)}</div>}
    {cursor&&<button onClick={()=>void parse(true)}>{t("Następna porcja","Next page")}</button>}
    <details><summary>{t("Pytanie z luką","Cloze question")}</summary><p>{t("Zaznacz odpowiedź w notatce, a następnie ukryj ją. Możesz dodać do 12 luk.","Select answers in the note and hide them. Up to 12 blanks.")}</p>
      <button onMouseDown={e=>e.preventDefault()} onClick={selectRange}>{t("Ukryj odpowiedź","Hide answer")}</button>
      <ol>{ranges.map((r,index)=><li key={r.join(":")}>{Array.from(note).slice(r[0],r[1]).join("")} <button onClick={()=>setRanges(ranges.filter((_,i)=>i!==index))}>{t("Usuń lukę","Remove blank")}</button></li>)}</ol>
      <button disabled={offline||!ranges.length||count>=50} onClick={()=>void cloze()}>{t("Dodaj fiszkę z luką","Add cloze card")}</button>
    </details>{notice&&<p role="status">{notice}</p>}
  </fieldset>;
}

