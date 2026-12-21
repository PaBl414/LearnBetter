import "./setView.css";
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, envelope, hasFeature, HttpError, sessionNotice, type Settings } from "../api";
import { SetTools } from "../catalog";
import { SetCover } from "../setCover";
import { answerSide } from "../flashcardDirection";
import { normalizeSetQuery } from "../catalogHighlight";
import type { Side } from "../cardMedia";
import type { Translate } from "../i18n";
import { Status, RefreshIndicator } from "../pageStatus";
import { OriginReview } from "../workshop/OriginReview";
import { CardList, Pagination, SearchBox } from "./CardList";
import { CardInspector } from "./CardInspector";
import type { CardResult, CardRow, PageTarget, RowsResult, SearchCriteria, SelectionResult, SetOverview } from "./types";

const remembered = new Map<string,string>();
window.addEventListener(sessionNotice,()=>remembered.clear());
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
function anchor(hash:string){
  const raw=hash.slice(1).replace(/^card-/,"").replace(/-(front|back)$/,"");
  return uuid.test(raw)?raw.toLowerCase():undefined;
}
const pathFor=(set:SetOverview)=>"catalog/set/"+set.id;

export function SetWorkspace({set,t,settings,offline,reloadOverview}:{
  set:SetOverview;t:Translate;settings:Settings;offline:boolean;reloadOverview:()=>Promise<unknown>;
}){
  const [params]=useSearchParams();
  const {hash,pathname,state}=useLocation();
  const navigate=useNavigate();
  const answer=answerSide(params.get("answer"));
  const canEdit=set.actions.includes("edit");
  const [legacyFragment,setLegacyFragment]=useState<string>();
  const fragmentAnchor=hash&&!hash.startsWith("#card-")?anchor(hash):undefined;
  return <>
    <header className="panel set-overview">
      <div className="material-heading"><SetCover id={set.id} kind={set.kind}/><div className="set-overview-title">
        <h1 id="page-title" tabIndex={-1}>{set.title}</h1>
        <p className="muted">{set.card_count} {t("fiszek","cards")}
          {set.pinned>0&&<> · {t("Przypięty","Pinned")}</>}
          {set.archived_at&&!set.trashed_at&&<> · {t("Archiwum","Archived")}</>}
          {set.trashed_at&&<> · {t("W koszu","In trash")}</>}</p>
      </div></div>
      {set.description&&<p className="set-overview-description">{set.description}</p>}
      {!set.trashed_at&&<div className="form-actions set-main-actions">
        {set.card_count>0&&<><label>{t("Kierunek nauki","Study direction")} <select value={answer} onChange={event=>{
          const next=new URLSearchParams(params);next.set("answer",event.target.value);
          navigate({pathname,search:next.toString(),hash},{replace:true,state,preventScrollReset:true});
        }}>
          <option value="front">{t("Definicja → pojęcie","Definition → term")}</option>
          <option value="back">{t("Pojęcie → definicja","Term → definition")}</option>
        </select></label>
        <Link className="primary" to={"/learn?set="+set.id+"&direction="+answer}>{t("Ucz się · cały zestaw","Learn · entire set")}</Link></>}
        {canEdit&&<Link className={!set.card_count?"primary":undefined} to={"/edit/"+set.id}>{set.card_count?t("Edytuj zestaw","Edit set"):t("Dodaj fiszkę","Add a card")}</Link>}
      </div>}
      {set.trashed_at&&<p>{t("Przywróć zestaw, aby ponownie przeglądać fiszki.","Restore this set to browse its cards again.")}</p>}
    </header>
    {!set.trashed_at&&set.card_count>0&&<SetCards set={set} t={t} settings={settings} offline={offline} answer={answer}
      reloadOverview={reloadOverview} onMissingLegacy={setLegacyFragment}/>}
    {!set.trashed_at&&!set.card_count&&<section className="panel empty"><h2>{t("Zestaw jest pusty","This set has no cards")}</h2>
      <p>{canEdit?t("Dodaj pierwszą fiszkę, aby rozpocząć naukę.","Add the first card to start learning."):t("Właściciel nie dodał jeszcze fiszek.","The owner has not added cards yet.")}</p></section>}
    <SetTools set={set} settings={settings} t={t} offline={offline}/>
    {!set.trashed_at&&set.fragment_count>0&&<SourceFragments key={set.id+hash} set={set} t={t}
      anchorId={fragmentAnchor&&(!set.card_count||legacyFragment===fragmentAnchor)?fragmentAnchor:undefined}/>}
    {!set.trashed_at&&set.kind==="set"&&settings.role==="edit"&&hasFeature(settings.capabilities,"card_workshop")&&
      <details className="panel collection-tools"><summary>{t("Źródła fiszek","Card sources")}</summary><OriginReview setId={set.id} settings={settings} t={t} offline={offline}/></details>}
  </>;
}

function SetCards({set,t,settings,offline,answer,reloadOverview,onMissingLegacy}:{
  set:SetOverview;t:Translate;settings:Settings;offline:boolean;answer:Side;reloadOverview:()=>Promise<unknown>;
  onMissingLegacy:(id:string)=>void;
}){
  const {hash}=useLocation(),navigate=useNavigate(),client=useQueryClient();
  const memoryKey=(settings.session_context??settings.installation_id)+":"+set.id;
  const [initialAnchor]=useState(()=>anchor(hash)??remembered.get(memoryKey));
  const [target,setTarget]=useState<PageTarget>(()=>initialAnchor?{anchor_id:initialAnchor}:{page:1});
  const [active,setActive]=useState(initialAnchor);
  const [text,setText]=useState(""),[q,setQ]=useState(""),[composing,setComposing]=useState(false);
  const [side,setSide]=useState<SearchCriteria["side"]>("both"),[match,setMatch]=useState<SearchCriteria["match"]>("loose");
  const [selected,setSelected]=useState<string[]>([]),[hidden,setHidden]=useState<Side|null>(null);
  const [rangeStart,setRangeStart]=useState<{id:string;token:string}>();
  const [notice,setNotice]=useState(""),[busy,setBusy]=useState(false),[version,setVersion]=useState(0);
  const selectionRequest=useRef<AbortController|undefined>(undefined);
  const lastHash=useRef(hash),pendingFocus=useRef(anchor(hash));
  const criteria=useMemo<SearchCriteria>(()=>({q,side,match,filters:{},sort:"original",direction:answer}),[q,side,match,answer]);
  function resetResults(){
    setTarget({page:1});setActive(undefined);setRangeStart(undefined);pendingFocus.current=undefined;
  }
  function commit(value:string){
    const normalized=normalizeSetQuery(value);
    if(Array.from(normalized).length>100||normalized===q)return;
    setQ(normalized);resetResults();
  }
  useEffect(()=>{
    if(composing)return;
    const timer=window.setTimeout(()=>commit(text),200);
    return ()=>window.clearTimeout(timer);
  },[text,q,composing]);
  useEffect(()=>{
    if(lastHash.current===hash)return;
    lastHash.current=hash;
    const wanted=anchor(hash);
    if(wanted){setTarget({anchor_id:wanted});setActive(wanted);pendingFocus.current=wanted;}
  },[hash]);
  const rows=useQuery({
    queryKey:["library","set-rows",set.id,set.revision,criteria,target,version],
    queryFn:({signal})=>api<RowsResult>(pathFor(set)+"/rows",{
      ...criteria,revision:set.revision,page:target.page,anchor_id:target.anchor_id,
      view_token:target.tokenDirection===answer?target.view_token:undefined,
    },undefined,signal),
    gcTime:0,retry:false,
  });
  const result=rows.isError?undefined:rows.data;
  const row=result?.items.find(item=>item.id===active)??(target.edge==="last"?result?.items.at(-1):result?.items[0]);
  useEffect(()=>{
    if(!row)return;
    setActive(row.id);
    remembered.set(memoryKey,row.id);
    if(remembered.size>80)remembered.delete(remembered.keys().next().value!);
  },[row?.id,memoryKey]);
  useEffect(()=>{
    if(!result)return;
    const wanted=pendingFocus.current;
    if(!wanted)return;
    if(result.anchor_status==="unavailable"&&hash&&!hash.startsWith("#card-"))onMissingLegacy(wanted);
    if(result.anchor_status!=="found")return;
    pendingFocus.current=undefined;
    const frame=requestAnimationFrame(()=>{
      const element=document.getElementById("card-"+wanted);
      element?.scrollIntoView({block:"center"});element?.focus({preventScroll:true});
    });
    return ()=>cancelAnimationFrame(frame);
  },[result,hash,onMissingLegacy]);
  const card=useQuery({
    queryKey:["library","set-card",set.id,set.revision,row?.id],
    enabled:!!row,
    queryFn:({signal})=>api<CardResult>(pathFor(set)+"/cards/"+row!.id,undefined,undefined,signal),
    gcTime:0,retry:false,
  });
  const chosen=useMemo(()=>new Set(selected),[selected]);
  useEffect(()=>()=>{selectionRequest.current?.abort();},[criteria,set.revision,result?.view_token]);
  function page(number:number,edge:PageTarget["edge"]="first"){
    if(!result)return;
    setTarget({page:number,view_token:result.view_token,tokenDirection:answer,edge});setActive(undefined);
  }
  function move(step:number){
    if(!result||!row)return;
    const next=result.items.find(item=>item.result_position===row.result_position+step);
    if(next)setActive(next.id);
    else if(row.result_position+step>=1&&row.result_position+step<=result.matched)page(result.page+step,step<0?"last":"first");
  }
  async function refresh(){
    setBusy(true);
    try {
      await reloadOverview();
      const wanted=active??target.anchor_id;
      setTarget(target.page?{page:result?.page??target.page}:wanted?{anchor_id:wanted}:{page:1});setVersion(v=>v+1);
    } finally {setBusy(false);}
  }
  async function selectRange(checked:boolean,from?:string,to?:string){
    if(!result||busy)return;
    const controller=new AbortController();selectionRequest.current?.abort();selectionRequest.current=controller;
    setBusy(true);setNotice("");
    try{
      const ids:string[]=[];let offset:number|null=0;
      while(offset!==null){
        const part:SelectionResult=await api<SelectionResult>(pathFor(set)+"/selection",
          {...criteria,revision:result.revision,view_token:result.view_token,from_id:from,to_id:to,offset},undefined,controller.signal);
        if(part.view_token!==result.view_token||part.next_offset!==null&&part.next_offset<=offset)throw new Error("Selection changed");
        ids.push(...part.ids);offset=part.next_offset;
      }
      if(controller.signal.aborted)return;
      const range=new Set(ids);
      setSelected(previous=>checked?[...new Set([...previous,...ids])]:previous.filter(id=>!range.has(id)));
    }catch(error){if(!controller.signal.aborted)setNotice(t("Nie udało się zmienić wyboru. Wczytaj aktualny widok i spróbuj ponownie.","Selection could not be changed. Reload the current view and retry."));}
    finally{if(selectionRequest.current===controller){selectionRequest.current=undefined;setBusy(false);}}
  }
  function toggle(item:CardRow,checked:boolean,shift:boolean){
    if(!result)return;
    if(shift&&rangeStart?.token===result.view_token){void selectRange(checked,rangeStart.id,item.id);return;}
    setSelected(previous=>checked?[...new Set([...previous,item.id])]:previous.filter(id=>id!==item.id));
    setRangeStart({id:item.id,token:result.view_token});
  }
  async function command(action:"study"|"star"|"unstar",whole=false){
    if(busy||offline||(!whole&&(!selected.length||selected.length>100)))return;
    setBusy(true);setNotice("");
    try {
      if(action==="study"){
        const response=await api<{id:string}>("catalog/study",{...envelope(settings,set.revision),ids:[set.id],selected:whole?null:selected});
        navigate("/study/"+response.id+"?answer="+answer);
      }else{
        await api(pathFor(set)+"/stars",{...envelope(settings,set.revision),cards:selected,starred:action==="star"});
        // The metadata state participates in the view token, including when a star was changed here.
        setTarget({page:result?.page??1});setVersion(v=>v+1);
        await client.invalidateQueries({queryKey:["library"]});
        setNotice(t("Zapisano gwiazdki.","Stars saved."));
      }
    }catch{setNotice(t("Nie zapisano. Wczytaj aktualny zestaw i spróbuj ponownie.","Could not save. Reload the set and try again."));}
    finally{setBusy(false);}
  }
  const conflict=rows.error instanceof HttpError&&rows.error.status===409;
  const changing=normalizeSetQuery(text)!==q;
  return <section className="set-reader" aria-label={t("Czytnik zestawu","Set reader")}>
    <div className="panel">
      <SearchBox t={t} value={text} criteria={criteria} onValue={setText} onQuery={commit} onComposition={setComposing} composing={composing}
        onSide={value=>{if(value!==side){setSide(value);resetResults();}}} onMatch={value=>{if(value!==match){setMatch(value);resetResults();}}}/>
      {changing&&!composing&&Array.from(normalizeSetQuery(text)).length<=100&&<p className="muted">{t("Aktualizuję wyniki…","Updating results…")}</p>}
      {notice&&<p role="status">{notice}</p>}
      <div className="form-actions set-selection">
        <button disabled={busy||!result?.matched} onClick={()=>void selectRange(true)}>{t("Zaznacz wszystkie wyniki","Select all results")}{result?" ("+result.matched+")":""}</button>
        {!!selected.length&&<button disabled={busy} onClick={()=>{setSelected([]);setRangeStart(undefined);}}>{t("Wyczyść wybór","Clear selection")} ({selected.length})</button>}
        <label>{t("Ukryj stronę listy","Hide list side")} <select value={hidden??""} onChange={event=>setHidden((event.target.value||null) as Side|null)}>
          <option value="">{t("Żadna","None")}</option><option value="front">{t("Pojęcie","Term")}</option><option value="back">{t("Definicja","Definition")}</option>
        </select></label>
      </div>
      <div className="form-actions set-selection">
        {selected.length>0?<><button disabled={busy||offline||selected.length>100} onClick={()=>void command("study")}>{t("Przeglądaj wybrane","Browse selected")} · {selected.length}</button>
          <button disabled={busy||offline||selected.length>100} onClick={()=>void command("star")}>{t("Dodaj gwiazdki","Star selected")}</button>
          <button disabled={busy||offline||selected.length>100} onClick={()=>void command("unstar")}>{t("Usuń gwiazdki","Unstar selected")}</button></>:
          <button disabled={busy||offline} onClick={()=>void command("study",true)}>{t("Przeglądaj cały zestaw","Browse entire set")}</button>}
      </div>
      {selected.length>100&&<p role="status">{t("Jedna operacja obejmuje najwyżej 100 fiszek. Zawęź wybór.","One operation accepts at most 100 cards. Narrow the selection.")}</p>}
    </div>
    <RefreshIndicator t={t} active={rows.isFetching&&!rows.isPending}/>
    {rows.isError?<Status t={t} error={rows.error} retry={()=>void (conflict?refresh():rows.refetch())}/>:
      !result?<Status t={t} variant="list"/>:<>
      {result.anchor_status==="outside_filter"&&<p role="status">{t("Wskazana fiszka nie pasuje do wyszukiwania.","The requested card is outside the search results.")}</p>}
      {result.anchor_status==="unavailable"&&(!hash||hash.startsWith("#card-")||!set.fragment_count)&&<p role="status">{t("Wskazana fiszka jest niedostępna.","The requested card is unavailable.")}</p>}
      <div className="set-workspace">
        <CardList result={result} active={row?.id} selected={chosen} hidden={hidden} t={t}
          onOpen={item=>setActive(item.id)} onSelect={toggle} onPage={page} disabled={busy}/>
        {row&&<div className="set-inspector-slot">{card.isError?<Status t={t} error={card.error} retry={()=>void refresh()}/>:
          !card.data?<Status t={t} variant="card"/>:card.data.revision!==result.revision?
            <Status t={t} error={new HttpError(409,undefined,undefined,"set_view_changed")} retry={()=>void refresh()}/>:
          <CardInspector key={row.id+answer} set={set} row={row} card={card.data.card} matched={result.matched} answer={answer} go={move} t={t} settings={settings}/>}</div>}
      </div>
    </>}
  </section>;
}

function SourceFragments({set,t,anchorId}:{set:SetOverview;t:Translate;anchorId?:string}){
  const [open,setOpen]=useState(!!anchorId),[page,setPage]=useState(1),[wanted,setWanted]=useState(anchorId);
  useEffect(()=>{if(anchorId){setOpen(true);setWanted(anchorId);}},[anchorId]);
  const result=useQuery({
    queryKey:["library","set-fragments",set.id,set.revision,page,wanted],
    enabled:open,gcTime:0,
    queryFn:({signal})=>api<{page:number;page_count:number;items:{id:string;text:string}[]}>(
      pathFor(set)+"/fragments?"+new URLSearchParams(wanted?{anchor_id:wanted}:{page:String(page)}),undefined,undefined,signal),
  });
  useEffect(()=>{
    if(!wanted||!result.data)return;
    const frame=requestAnimationFrame(()=>{const element=document.getElementById(wanted);element?.scrollIntoView({block:"center"});element?.focus({preventScroll:true});});
    return ()=>cancelAnimationFrame(frame);
  },[wanted,result.data]);
  return <details className="panel collection-tools" open={open} onToggle={event=>setOpen(event.currentTarget.open)}>
    <summary>{t("Fragmenty źródłowe","Source fragments")} ({set.fragment_count})</summary>
    {open&&(result.isError?<Status t={t} error={result.error} retry={()=>void result.refetch()}/>:!result.data?<Status t={t} variant="list"/>:<>
      {result.data.items.map(fragment=><article className="set-source-fragment" key={fragment.id} id={fragment.id} tabIndex={-1}><p>{fragment.text}</p></article>)}
      <Pagination key={result.data.page} page={result.data.page} count={result.data.page_count} t={t} onPage={value=>{setWanted(undefined);setPage(value);}}/>
    </>)}
  </details>;
}
