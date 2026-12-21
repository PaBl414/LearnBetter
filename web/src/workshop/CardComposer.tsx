import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Translate } from "../i18n";
import { newItem,type Item,type Reference,type Resolution,type Fields } from "./workshopDraft";
export type Match={id:string;kind:string;scope:"draft"|"target"|"other";revision:number|null;fingerprint:string;row:Pick<Item,"front"|"back"|"front_language"|"back_language"|"options">;title?:string;set_id?:string};
export function Composer({item,items,t,noteRef,replace,change}:{item:Item;items:Item[];t:Translate;noteRef?:Reference;replace:(changes:Partial<Item>,group?:string)=>void;change:(items:Item[])=>void}){
  const [notice,setNotice]=useState("");
  function move(step:number){const next=[...items],i=next.indexOf(item),to=i+step;if(to<0||to>=next.length)return;[next[i],next[to]]=[next[to],next[i]];change(next);}
  function split(){
    const chars=Array.from(item.back);
    const position=Number(window.prompt(t("Po którym znaku odpowiedzi podzielić kartę?","Split answer after which character?"),String(Math.floor(chars.length/2))));
    if(!Number.isInteger(position)||position<=0||position>=chars.length)return;
    const first={...item,back:chars.slice(0,position).join("").trim(),decision:"pending" as const,resolution:null};
    const second={...newItem("",chars.slice(position).join("").trim(),item.references),front_language:item.front_language,back_language:item.back_language};
    change(items.flatMap(i=>i===item?[first,second]:[i]));setNotice(t("Uzupełnij nowe pytanie i sprawdź reguły oceny.","Complete the new question and review grading rules."));
  }
  function mergeNext(){
    const other=items[items.indexOf(item)+1];if(!other)return;
    const refs=[...new Map([...item.references,...other.references].map(r=>[JSON.stringify(r),r])).values()];
    if(refs.length>2){setNotice(t("Odłącz zbędne cytaty przed połączeniem (maks. 2).","Detach extra citations before merging (max 2)."));return;}
    const front=window.prompt(t("Wspólne pytanie","Shared question"),item.front);
    if(front===null)return;
    const back=item.back+"\n"+other.back;if(front.length>4000||back.length>4000){setNotice(t("Połączona fiszka jest za długa.","Merged card is too long."));return;}
    change(items.filter(i=>i!==other).map(i=>i===item?{...i,front,back,references:refs,decision:"pending",resolution:null}:i));setNotice(t("Sprawdź połączone reguły i odpowiedź.","Review merged rules and answer."));
  }
  function swap(){
    if((item.options.aliases?.length||item.options.assessment?.front||item.options.assessment?.back)&&!window.confirm(t("Sprawdź aliasy i reguły oceny po zamianie stron. Kontynuować?","Review aliases and grading rules after swapping. Continue?")))return;
    const assessment=item.options.assessment;
    replace({front:item.back,back:item.front,front_language:item.back_language,back_language:item.front_language,
      options:{...item.options,assessment:assessment?Object.fromEntries(Object.entries(assessment).map(([k,v])=>[k==="front"?"back":"front",v])):undefined},decision:"pending"});
  }
  return <><label>{t("Pojęcie / pytanie","Term / question")}<textarea rows={4} maxLength={4000} value={item.front} onChange={e=>replace({front:e.target.value},item.draft_item_id+"front")}/></label>
    <label>{t("Definicja / odpowiedź","Definition / answer")}<textarea rows={5} maxLength={4000} value={item.back} onChange={e=>replace({back:e.target.value},item.draft_item_id+"back")}/></label>
    <div className="workshop-diff">{(["front_language","back_language"] as const).map((field,index)=><label key={field}>{index===0?t("Język pytania","Question language"):t("Język odpowiedzi","Answer language")}<select value={item[field]??""} onChange={e=>replace({[field]:e.target.value||null})}><option value="">{t("Domyślny","Default")}</option><option>pl</option><option>en</option></select></label>)}</div>
    <label>{t("Decyzja","Decision")}<select value={item.decision} onChange={e=>replace({decision:e.target.value as Item["decision"],resolution:null})}><option value="pending">{t("Do sprawdzenia","Pending")}</option><option value="include">{t("Uwzględnij","Include")}</option><option value="skip">{t("Pomiń","Skip")}</option></select></label>
    {item.references.map((r,index)=><div key={index} className="form-actions"><Link to={"/documents/"+r.document_id+"#"+r.fragment_id}>{t("Cytat","Quote")} {index+1}</Link><button onClick={()=>replace({references:item.references.filter((_,i)=>i!==index)})}>{t("Odłącz","Detach")}</button></div>)}
    {noteRef&&item.references.length<2&&!item.references.some(r=>r.digest===noteRef.digest&&r.fragment_id===noteRef.fragment_id)&&<button onClick={()=>replace({references:[...item.references,noteRef]})}>{t("Dołącz wybrany cytat","Attach selected quote")}</button>}
    <div className="form-actions">{[-1,1].map(step=><button key={step} onClick={()=>move(step)}>{step<0?t("Wyżej","Up"):t("Niżej","Down")}</button>)}<button onClick={swap}>{t("Zamień strony","Swap sides")}</button><button disabled={items.length>=50} onClick={split}>{t("Podziel","Split")}</button><button disabled={items.indexOf(item)===items.length-1} onClick={mergeNext}>{t("Połącz z następną","Merge with next")}</button><button onClick={()=>change(items.filter(i=>i!==item))}>{t("Usuń propozycję","Remove proposal")}</button></div>{notice&&<p role="status">{notice}</p>}
  </>;
}
export function CardDiff({match,item,t,save}:{match:Match;item:Item;t:Translate;save:(value:Resolution)=>void}){
  const [fields,setFields]=useState<Fields[]>([]),[rules,setRules]=useState<Resolution["rules"]>(null);
  function confirm(action:Resolution["action"]){save({action,match_id:match.id,match_revision:match.revision,fingerprint:match.fingerprint,fields,rules});}
  return <section className="workshop-diff-panel"><h3>{t("Porównaj fiszki","Compare flashcards")}</h3>
    <div className="workshop-diff"><strong>{t("Teraz","Current")}</strong><strong>{t("Propozycja","Proposed")}</strong></div>
    {(["front","back","front_language","back_language"] as const).map(field=><div key={field}><label className="workshop-check"><input type="checkbox" checked={fields.includes(field)} disabled={match.scope!=="target"} onChange={e=>setFields(e.target.checked?[...fields,field]:fields.filter(f=>f!==field))}/>{field}</label><div className="workshop-diff"><pre>{match.row[field]??"—"}</pre><pre>{item[field]??"—"}</pre></div></div>)}
    {match.scope==="target"&&<><details><summary>{t("Reguły, wskazówki i multimedia","Rules, hints and media")}</summary><div className="workshop-diff"><pre>{JSON.stringify(match.row.options,null,2)}</pre><pre>{JSON.stringify(item.options,null,2)}</pre></div>
      {(["hint","explanation","aliases","distractors","assessment"] as const).map(field=><label key={field} className="workshop-check"><input type="checkbox" checked={fields.includes(field)} onChange={e=>setFields(e.target.checked?[...fields,field]:fields.filter(x=>x!==field))}/>{field}</label>)}</details>
      <label>{t("Reguły po zmianie odpowiedzi","Rules after answer change")}<select value={rules??""} onChange={e=>setRules((e.target.value||null) as Resolution["rules"])}><option value="">{t("Wybierz","Choose")}</option><option value="keep">{t("Zachowaj istniejące","Keep existing")}</option><option value="replace">{t("Zastąp regułami propozycji","Replace with proposal rules")}</option></select></label></>}
    <div className="form-actions">{match.scope==="other"?<Link to={"/material/"+match.set_id}>{t("Otwórz zestaw","Open set")}</Link>:<>
      <button onClick={()=>confirm("add")}>{t("Zachowaj osobno","Keep separately")}</button><button onClick={()=>confirm("skip")}>{t("Pomiń","Skip")}</button>
      {match.scope==="target"&&<><button disabled={match.kind!=="exact"||!item.references.length} onClick={()=>confirm("attach_only")}>{t("Dopisz tylko cytat","Attach quote only")}</button><button disabled={!fields.length} onClick={()=>confirm("update")}>{t("Popraw wybrane pola","Update selected fields")}</button></>}</>}</div>
  </section>;
}
type Question={prompt:string;type:string;fields?:number;choices?:{id:string;label:string}[];multiple?:boolean};
export function Rehearsal({path,item,flush,t}:{path:string;item:Item;flush:()=>Promise<number>;t:Translate}){
  const [kind,setKind]=useState(item.options.assessment?.back?.cloze?"cloze":"written"),[direction,setDirection]=useState("back");
  const [question,setQuestion]=useState<Question>(),[token,setToken]=useState(""),[revision,setRevision]=useState(0);
  const [answer,setAnswer]=useState<string[]>([]),[grade,setGrade]=useState<{grade:{points:number;maximum:number;correct:boolean};model:string;explanation:string;hint:string}>();
  const [error,setError]=useState(""),[busy,setBusy]=useState(false);
  async function start(){setBusy(true);setError("");setGrade(undefined);setQuestion(undefined);
    try{const rev=await flush();const r=await api<{question?:Question;token?:string;unavailable?:boolean}>(path+"/rehearse",{revision:rev,item_id:item.draft_item_id,kind,direction,mode:"question"});if(!r.question||!r.token){setError(t("Ta forma jest niedostępna dla tej karty.","This question type is unavailable."));return;}setQuestion(r.question);setToken(r.token);setRevision(rev);setAnswer(Array(r.question.fields??1).fill(""));}
    catch{setError(t("Nie udało się przygotować pytania.","Could not prepare question."));}finally{setBusy(false);}}
  async function evaluate(){setBusy(true);try{const result=await api<typeof grade>(path+"/rehearse",{revision,item_id:item.draft_item_id,kind,direction,mode:"evaluate",token,answer:question?.choices||kind==="cloze"||answer.length>1?answer:answer[0]});setGrade(result);}catch{setError(t("Fiszka się zmieniła. Rozpocznij nową próbę.","Card changed. Start a new rehearsal."));setQuestion(undefined);}finally{setBusy(false);}}
  return <section className="workshop-rehearsal"><h3>{t("Próba bez zapisu postępów","Practice without saving progress")}</h3>
    <div className="form-actions"><select aria-label={t("Typ pytania","Question type")} value={kind} onChange={e=>{setKind(e.target.value);setQuestion(undefined);}}>{["written","cloze","choice","truth","number","formula","open"].map(k=><option key={k}>{k}</option>)}</select>
      <select aria-label={t("Kierunek","Direction")} value={direction} onChange={e=>{setDirection(e.target.value);setQuestion(undefined);}}><option value="back">{t("Pojęcie → definicja","Term → definition")}</option><option value="front">{t("Definicja → pojęcie","Definition → term")}</option></select><button disabled={busy} onClick={()=>void start()}>{t("Rozpocznij","Start")}</button></div>
    {question&&<><p>{question.prompt}</p>{question.choices?question.choices.map(c=><label className="workshop-check" key={c.id}><input type={question.multiple?"checkbox":"radio"} name="practice-choice" checked={answer.includes(c.id)} onChange={()=>setAnswer(question.multiple?(answer.includes(c.id)?answer.filter(x=>x!==c.id):[...answer.filter(Boolean),c.id]):[c.id])}/>{c.label}</label>):answer.map((a,i)=><input key={i} aria-label={t("Odpowiedź","Answer")+" "+(i+1)} value={a} onChange={e=>setAnswer(answer.map((x,j)=>i===j?e.target.value:x))}/>)}
      <button disabled={busy} onClick={()=>void evaluate()}>{t("Sprawdź","Check answer")}</button></>}
    {grade&&<div role="status"><strong>{grade.grade.points}/{grade.grade.maximum}</strong><p>{grade.model}</p>{grade.explanation&&<p>{grade.explanation}</p>}{grade.hint&&<p>{grade.hint}</p>}</div>}
    {error&&<p role="alert">{error}</p>}
  </section>;
}

