import "./setView.css";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type RefObject } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useNavigationType, useSearchParams } from "react-router-dom";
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
import { SetFilters } from "./SetFilters";
import { SelectionBar } from "./SelectionBar";
import { StudyBatches } from "./StudyBatches";
import { StarChanges, type StarRequest } from "./StarChanges";
import { randomUUID } from "../uuid";
import { lastSetMemory, positionSetAnchor, readSetMemory, rememberSet, setPosition, type SetMemory } from "../viewMemory";
import type { StudyPlan } from "./setStudy";
import { pageSize, resultIds, unavailableIds, updateSelection } from "./selection";
import type { CardResult, CardRow, Filter, PageTarget, RowsResult, SearchCriteria, SelectedRows, SetOverview } from "./types";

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
  const navigationType=useNavigationType();
  const answer=answerSide(params.get("answer"));
  const canEdit=set.actions.includes("edit");
  const returnFromReader=useRef<(()=>string)|undefined>(undefined);
  const [practice,setPractice]=useState(false);
  const [legacyFragment,setLegacyFragment]=useState<string>();
  const fragmentAnchor=hash&&!hash.startsWith("#card-")?anchor(hash):undefined;
  useLayoutEffect(()=>{
    if(hash||state?.setReturn||navigationType==="POP")return;
    window.scrollTo(0,0);
    document.getElementById("page-title")?.focus({preventScroll:true});
  },[]);
  function fromHeader(event:MouseEvent<HTMLAnchorElement>){
    if(!returnFromReader.current||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    event.preventDefault();
    navigate(event.currentTarget.pathname+event.currentTarget.search+event.currentTarget.hash,
      {state:{setReturn:returnFromReader.current()}});
  }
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
        {!set.archived_at&&<Link className="primary" onClick={fromHeader} to={"/learn?set="+set.id+"&direction="+answer}>{t("Ucz się · cały zestaw","Learn · entire set")}</Link>}</>}
        {canEdit&&<Link className={!set.card_count?"primary":undefined} onClick={fromHeader} to={"/edit/"+set.id}>{set.card_count?t("Edytuj zestaw","Edit set"):t("Dodaj fiszkę","Add a card")}</Link>}
      </div>}
      {set.trashed_at&&<p>{t("Przywróć zestaw, aby ponownie przeglądać fiszki.","Restore this set to browse its cards again.")}</p>}
    </header>
    {!set.trashed_at&&set.card_count>0&&<SetCards set={set} t={t} settings={settings} offline={offline} answer={answer}
      reloadOverview={reloadOverview} onMissingLegacy={setLegacyFragment} practice={practice} onPractice={setPractice} returnFromReader={returnFromReader}/>}
    {!set.trashed_at&&!set.card_count&&<section className="panel empty"><h2>{t("Zestaw jest pusty","This set has no cards")}</h2>
      <p>{canEdit?t("Dodaj pierwszą fiszkę, aby rozpocząć naukę.","Add the first card to start learning."):t("Właściciel nie dodał jeszcze fiszek.","The owner has not added cards yet.")}</p></section>}
    <SetTools set={set} settings={settings} t={t} offline={offline}/>
    {!practice&&!set.trashed_at&&set.fragment_count>0&&<SourceFragments key={set.id+hash} set={set} t={t}
      anchorId={fragmentAnchor&&(!set.card_count||legacyFragment===fragmentAnchor)?fragmentAnchor:undefined}/>}
    {!practice&&!set.trashed_at&&set.kind==="set"&&settings.role==="edit"&&hasFeature(settings.capabilities,"card_workshop")&&
      <details className="panel collection-tools"><summary>{t("Źródła fiszek","Card sources")}</summary><OriginReview setId={set.id} settings={settings} t={t} offline={offline}/></details>}
  </>;
}

function SetCards({set,t,settings,offline,answer,reloadOverview,onMissingLegacy,practice,onPractice,returnFromReader}:{
  set:SetOverview;t:Translate;settings:Settings;offline:boolean;answer:Side;reloadOverview:()=>Promise<unknown>;
  onMissingLegacy:(id:string)=>void;practice:boolean;onPractice:(enabled:boolean)=>void;
  returnFromReader:RefObject<(()=>string)|undefined>;
}){
  const {hash,pathname,search,state}=useLocation(),navigate=useNavigate(),client=useQueryClient();
  const navigationType=useNavigationType();
  const account=settings.session_context??settings.installation_id;
  const memoryKey=account+":"+set.id;
  const [origin]=useState(()=>readSetMemory(state?.setReturn,account,set.id)??(navigationType==="POP"?lastSetMemory(account,set.id):undefined));
  const [expired]=useState(()=>typeof state?.setReturn==="string"&&!origin);
  const returnKey=useRef<string>(typeof state?.setReturn==="string"?state.setReturn:"");
  const [initialAnchor]=useState(()=>anchor(hash)??origin?.position?.id??remembered.get(memoryKey));
  const [target,setTarget]=useState<PageTarget>(()=>initialAnchor?{anchor_id:initialAnchor,
    anchor_number:origin?.position?.id===initialAnchor?origin.position.number:undefined}:{page:1});
  const [active,setActive]=useState(initialAnchor);
  const [text,setText]=useState(origin?.criteria.q??""),[q,setQ]=useState(origin?.criteria.q??""),[composing,setComposing]=useState(false);
  const [side,setSide]=useState<SearchCriteria["side"]>(origin?.criteria.side??"both"),[match,setMatch]=useState<SearchCriteria["match"]>(origin?.criteria.match??"loose");
  const [filters,setFilters]=useState<SearchCriteria["filters"]>(origin?.criteria.filters??{});
  const [sort,setSort]=useState<SearchCriteria["sort"]>(origin?.criteria.sort??"original");
  const [selected,setSelected]=useState<string[]>(origin?.selected??[]);
  const [checkedRevision,setCheckedRevision]=useState(origin?.selectionRevision??set.revision);
  const [plan,setPlan]=useState<StudyPlan|undefined>(origin?.plan);
  const [stars,setStars]=useState<StarRequest>();
  const [showingSelected,setShowingSelected]=useState(false),[selectedPage,setSelectedPage]=useState(1);
  const [selectedEdge,setSelectedEdge]=useState<PageTarget["edge"]>("first");
  const [phonePreview,setPhonePreview]=useState(false);
  const [phoneNarrow,setPhoneNarrow]=useState(false);
  const container=useRef<HTMLElement>(null);
  const [reveal,setReveal]=useState<{id:string;criteria:SearchCriteria;view:string}>();
  const [seen,setSeen]=useState<string[]>([]);
  const [tabHidden,setTabHidden]=useState(document.hidden);
  const [rangeStart,setRangeStart]=useState<{id:string;token:string}>();
  const [notice,setNotice]=useState(""),[busy,setBusy]=useState(false),[version,setVersion]=useState(0);
  const [selecting,setSelecting]=useState(false);
  const selectionRequest=useRef<AbortController|undefined>(undefined);
  const lastHash=useRef(hash),pendingFocus=useRef(anchor(hash)??origin?.position?.id);
  const inspector=useRef<HTMLDivElement>(null),previewFocus=useRef(false),rowFocus=useRef(false);
  const relocationPage=useRef<number|undefined>(undefined);
  const syncAnchor=useRef(false);
  const starFocus=useRef<{id:string;number:number}|undefined>(undefined);
  const memoryValid=useRef(true);
  const criteria=useMemo<SearchCriteria>(()=>({q,side,match,filters,sort,direction:answer}),[q,side,match,filters,sort,answer]);
  const path=pathFor(set);
  const selectedMode=showingSelected&&selected.length>0;
  const phoneOnly=phonePreview&&phoneNarrow;
  const chosen=useMemo(()=>new Set(selected),[selected]);
  const selectionPages=Math.ceil(selected.length/pageSize);
  const selectionPage=Math.min(selectedPage,Math.max(1,selectionPages));
  const pageIds=useMemo(()=>selected.slice((selectionPage-1)*pageSize,selectionPage*pageSize),[selected,selectionPage]);
  function resetResults(){
    setTarget({page:1});setActive(undefined);setRangeStart(undefined);setReveal(undefined);
    setPhonePreview(false);pendingFocus.current=undefined;relocationPage.current=undefined;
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
    if(wanted){
      setShowingSelected(false);setTarget({anchor_id:wanted});setActive(wanted);
      setReveal(undefined);pendingFocus.current=wanted;relocationPage.current=undefined;
    }
  },[hash]);
  const rows=useQuery({
    queryKey:["library","set-rows",set.id,set.revision,criteria,target,version],
    queryFn:({signal})=>api<RowsResult>(path+"/rows",{
      ...criteria,revision:set.revision,page:target.page,anchor_id:target.anchor_id,anchor_number:target.anchor_number,
    },undefined,signal),
    gcTime:0,retry:false,
  });
  const result=rows.isError?undefined:rows.data;
  useEffect(()=>{
    if(!result?.refresh_after_ms||offline)return;
    const timer=window.setTimeout(()=>void rows.refetch(),result.refresh_after_ms);
    return ()=>window.clearTimeout(timer);
  },[rows.dataUpdatedAt,result?.refresh_after_ms,offline]);
  const selectedRows=useQuery({
    queryKey:["library","set-selected-rows",set.id,set.revision,pageIds],
    enabled:selectedMode,gcTime:0,retry:false,
    queryFn:({signal})=>api<SelectedRows>(path+"/selected-rows",{revision:set.revision,ids:pageIds},undefined,signal),
  });
  const availableItems=selectedMode?selectedRows.data?.items:result?.items;
  const items=useMemo(()=>selectedMode?availableItems?.map(item=>({...item,result_position:(selectionPage-1)*pageSize+item.result_position})):
    availableItems,[availableItems,selectedMode,selectionPage]);
  const priorResult=useRef<{target:PageTarget;criteria:SearchCriteria;token:string}|undefined>(undefined);
  const relocate=!selectedMode&&active&&result&&target.page===result.page&&priorResult.current?.target===target&&
    priorResult.current.criteria===criteria&&priorResult.current.token!==result.view_token&&
    !result.items.some(item=>item.id===active);
  const locationLost=relocationPage.current!==undefined&&target.anchor_id&&result?.anchor_status&&result.anchor_status!=="found";
  const row=items?.find(item=>item.id===active)??items?.find(item=>item.id===result?.nearest_id)??(relocate||locationLost?undefined:
    (selectedMode?selectedEdge:target.edge)==="last"?items?.at(-1):items?.[0]);
  useEffect(()=>{
    if(result)priorResult.current={target,criteria,token:result.view_token};
    if(relocate&&active&&result){
      relocationPage.current=result.page;
      setReveal(undefined);setTarget({anchor_id:active,anchor_number:priorNumber.current});
    }else if(target.anchor_id&&result?.anchor_status&&relocationPage.current!==undefined){
      const previousPage=relocationPage.current;
      relocationPage.current=undefined;
      if(locationLost)setTarget({page:previousPage});
    }
  },[result,target,criteria,relocate,locationLost,active]);
  const priorNumber=useRef(origin?.position?.number);
  const viewportPosition=useRef(origin?.position);
  function writeAnchor(id:string){
    const next="#card-"+id;
    if(next===hash)return;
    lastHash.current=next;
    navigate({pathname,search,hash:next},{replace:true,state,preventScrollReset:true});
  }
  useEffect(()=>{
    if(!row)return;
    setActive(row.id);
    priorNumber.current=row.number;
    if(syncAnchor.current){syncAnchor.current=false;writeAnchor(row.id);}
    remembered.set(memoryKey,row.id);
    if(remembered.size>80)remembered.delete(remembered.keys().next().value!);
  },[row?.id,memoryKey]);
  useEffect(()=>{
    if(!result)return;
    const wanted=pendingFocus.current;
    if(!wanted)return;
    if(result.anchor_status==="unavailable"&&hash&&!hash.startsWith("#card-"))onMissingLegacy(wanted);
    const focusId=result.anchor_status==="found"?wanted:result.nearest_id;
    if(!focusId){
      if(result.anchor_status)pendingFocus.current=undefined;
      return;
    }
    pendingFocus.current=undefined;
    const frame=requestAnimationFrame(()=>{
      if(cancelled)return;
      positionSetAnchor(focusId,viewportPosition.current);
      viewportPosition.current=undefined;
      if(focusId!==wanted)writeAnchor(focusId);
    });
    let cancelled=false;
    const cancel=()=>{cancelled=true;};
    for(const type of ["wheel","touchmove","pointerdown","focusin","keydown"])window.addEventListener(type,cancel,{capture:true,once:true});
    return ()=>{
      cancelAnimationFrame(frame);
      for(const type of ["wheel","touchmove","pointerdown","focusin","keydown"])window.removeEventListener(type,cancel,true);
    };
  },[result,hash,onMissingLegacy]);
  useEffect(()=>{
    const cancel=()=>{pendingFocus.current=undefined;viewportPosition.current=undefined;};
    for(const type of ["wheel","touchmove","pointerdown","keydown"])window.addEventListener(type,cancel,{capture:true});
    return ()=>{for(const type of ["wheel","touchmove","pointerdown","keydown"])window.removeEventListener(type,cancel,true);};
  },[]);
  useLayoutEffect(()=>{
    const node=container.current;
    if(!node)return;
    const measure=()=>setPhoneNarrow(node.getBoundingClientRect().width<680);
    measure();
    const observer=new ResizeObserver(measure);
    observer.observe(node);
    return ()=>observer.disconnect();
  },[]);
  const card=useQuery({
    queryKey:["library","set-card",set.id,set.revision,row?.id],
    enabled:!!row,
    queryFn:({signal})=>api<CardResult>(path+"/cards/"+row!.id,undefined,undefined,signal),
    gcTime:0,retry:false,
  });
  const cardReady=!!card.data&&card.data.card.id===row?.id&&card.data.revision===set.revision;
  const viewKey=selectedMode?"selected:"+selectionPage+":"+set.revision:
    (result?.view_token??"")+":"+(result?.page??0);
  const revealed=!tabHidden&&reveal&&reveal.criteria===criteria&&reveal.view===viewKey&&reveal.id===row?.id?reveal.id:undefined;
  useLayoutEffect(()=>{
    if(!cardReady||!previewFocus.current)return;
    previewFocus.current=false;
    inspector.current?.querySelector<HTMLButtonElement>(".flashcard")?.focus();
  },[cardReady,row?.id,phonePreview]);
  useLayoutEffect(()=>{
    if(!row||!rowFocus.current)return;
    rowFocus.current=false;
    document.getElementById("card-"+row.id)?.querySelector<HTMLButtonElement>(".set-row-practice button")?.focus();
  },[row?.id]);
  useEffect(()=>{
    const visible=()=>{
      setTabHidden(document.hidden);
      if(document.hidden)setReveal(undefined);
    };
    document.addEventListener("visibilitychange", visible);
    return ()=>document.removeEventListener("visibilitychange", visible);
  },[]);
  useEffect(()=>{
    const reset=()=>{
      memoryValid.current=false;
      selectionRequest.current?.abort();
      setSelected([]);setRangeStart(undefined);setReveal(undefined);setSeen([]);setText("");setQ("");
    };
    window.addEventListener(sessionNotice, reset);
    return ()=>{window.removeEventListener(sessionNotice, reset);selectionRequest.current?.abort();};
  },[]);
  useEffect(()=>()=>{selectionRequest.current?.abort();},[criteria,set.revision,result?.view_token]);
  const scope=useQuery({
    queryKey:["library","set-result-ids",set.id,result?.view_token,!!selected.length],
    enabled:!!result&&selected.length>0,gcTime:0,retry:false,
    queryFn:({signal})=>resultIds(path,criteria,result!,signal),
  });
  const inScope=useMemo(()=>scope.data&&!scope.isFetching&&!scope.isError?new Set(scope.data):undefined,
    [scope.data,scope.isFetching,scope.isError]);
  const checkingRevision=selected.length>0&&checkedRevision!==set.revision;
  const review=useQuery({
    queryKey:["library","set-selection-review",set.id,set.revision,selected],
    enabled:checkingRevision,gcTime:0,retry:false,
    queryFn:({signal})=>unavailableIds(path,selected,set.revision,signal),
  });
  const missing=useMemo(()=>new Set(checkingRevision?review.data:undefined),[checkingRevision,review.data]);
  const outside=inScope?selected.filter(id=>!inScope.has(id)&&!missing.has(id)).length:undefined;
  useEffect(()=>{
    if(checkingRevision&&review.data?.length===0)setCheckedRevision(set.revision);
  },[checkingRevision,review.data,set.revision]);
  useEffect(()=>{
    if(!selected.length){setShowingSelected(false);setSelectedPage(1);}
  },[selected.length]);
  function choose(ids:string[],checked:boolean){
    if(!selected.length&&checked)setCheckedRevision(set.revision);
    setSelected(previous=>updateSelection(previous,ids,checked));
  }
  function clearSelection(){
    setSelected([]);setRangeStart(undefined);setShowingSelected(false);setSelectedPage(1);
  }
  function page(number:number,edge:PageTarget["edge"]="first"){
    setReveal(undefined);setActive(undefined);relocationPage.current=undefined;
    if(selectedMode){setSelectedEdge(edge);setSelectedPage(number);}
    else setTarget({page:number,edge});
  }
  const total=selectedMode?selected.length:result?.total??0;
  const matched=selectedMode?selected.length:result?.matched??0;
  const previousRow=items?.reduce<CardRow|undefined>((previous,item)=>
    row&&item.result_position<row.result_position?item:previous,undefined);
  const nextRow=items?.find(item=>!!row&&item.result_position>row.result_position);
  const pageNumber=selectedMode?selectionPage:result?.page??1;
  const pageCount=selectedMode?selectionPages:result?.page_count??0;
  function move(step:number,fromRow=false){
    const next=step<0?previousRow:nextRow;
    const targetPage=pageNumber+step;
    if(!next&&(targetPage<1||targetPage>pageCount))return;
    setReveal(undefined);previewFocus.current=!!inspector.current?.contains(document.activeElement);
    rowFocus.current=fromRow;
    syncAnchor.current=true;
    if(next)setActive(next.id);
    else page(targetPage,step<0?"last":"first");
  }
  function open(item:CardRow){
    setReveal(undefined);setActive(item.id);setPhonePreview(true);
    writeAnchor(item.id);
    if(row?.id===item.id&&cardReady){
      requestAnimationFrame(()=>inspector.current?.querySelector<HTMLButtonElement>(".flashcard")?.focus());
    }else previewFocus.current=true;
  }
  function backToList(){
    setPhonePreview(false);setReveal(undefined);
    requestAnimationFrame(()=>{
      const opener=document.getElementById("card-"+row?.id)?.querySelector<HTMLButtonElement>(".set-row-open");
      (opener??document.getElementById("set-list-title"))?.focus();
    });
  }
  function toggleReveal(item:CardRow){
    if(tabHidden)return;
    if(revealed===item.id){setReveal(undefined);return;}
    setActive(item.id);
    setReveal({id:item.id,criteria,view:viewKey});
    setSeen(previous=>updateSelection(previous,[item.id],true));
  }
  function changeFilters(value:SearchCriteria["filters"]){
    setFilters(value);setSeen([]);resetResults();
  }
  const snapshot=useRef<SetMemory|undefined>(undefined);
  snapshot.current={account,setId:set.id,position:row?{id:row.id,number:row.number,offset:20}:origin?.position,
    direction:answer,criteria,selected,selectionRevision:checkedRevision,plan};
  useLayoutEffect(()=>{
    returnFromReader.current=saveReturn;
    return ()=>{
      returnFromReader.current=undefined;
      if(memoryValid.current&&snapshot.current)saveReturn();
    };
  },[]);
  function saveReturn(){
    const view=snapshot.current!;
    if(view.position)view.position=setPosition(view.position.id,view.position.number);
    returnKey.current=rememberSet({...view},returnKey.current);
    return returnKey.current;
  }
  function editActive(){
    if(!row)return;
    const side=answer==="front"?"back":"front";
    navigate("/edit/"+set.id+"#card-"+row.id+"-"+side,{state:{setReturn:saveReturn()}});
  }
  function showUnfiltered(){
    const wanted=target.anchor_id??active;
    setText("");setQ("");setFilters({});setSeen([]);setReveal(undefined);setRangeStart(undefined);
    setActive(wanted);pendingFocus.current=wanted;
    setTarget(wanted?{anchor_id:wanted,anchor_number:target.anchor_number}:{page:1});
  }
  function openPlan(){
    setPlan({id:randomUUID(),ids:[...selected],direction:answer,mode:"browse",part:0,states:{}});
  }
  const planCurrent=plan&&plan.direction===answer&&plan.ids.length===selected.length&&
    plan.ids.every((id,index)=>id===selected[index])&&!checkingRevision;
  function requestStars(ids:string[],starred:boolean){
    if(offline||stars||!ids.length)return;
    const item=ids.length===1?items?.find(card=>card.id===ids[0]):undefined;
    if(item)starFocus.current={id:item.id,number:item.number};
    setStars({ids,starred});
  }
  function closeStars(){
    setStars(undefined);
    const before=starFocus.current;
    starFocus.current=undefined;
    if(!before)return;
    requestAnimationFrame(()=>{
      const closest=items?.reduce<CardRow|undefined>((best,item)=>!best||
        Math.abs(item.number-before.number)<Math.abs(best.number-before.number)?item:best,undefined);
      const focusId=document.getElementById("card-"+before.id)?before.id:closest?.id;
      if(focusId)positionSetAnchor(focusId);
      else document.getElementById("set-list-title")?.focus();
    });
  }
  async function refresh(){
    setBusy(true);
    try {
      await reloadOverview();
      const wanted=active??target.anchor_id;
      setReveal(undefined);setTarget(wanted?{anchor_id:wanted}:{page:result?.page??target.page??1});setVersion(v=>v+1);
      await client.invalidateQueries({queryKey:["library","set-selection-review",set.id]});
    } finally {setBusy(false);}
  }
  async function selectRange(checked:boolean,from?:string,to?:string){
    if(!result||busy||selecting)return;
    const controller=new AbortController();selectionRequest.current?.abort();selectionRequest.current=controller;
    setSelecting(true);setNotice("");
    try{
      const ids=await resultIds(path,criteria,result,controller.signal,from,to);
      if(controller.signal.aborted)return;
      choose(ids,checked);
    }catch(error){
      if(controller.signal.aborted)return;
      if(error instanceof HttpError&&error.status===409){
        setNotice(t("Wynik się zmienił. Sprawdź odświeżony zakres i ponów zaznaczanie.","Results changed. Check the refreshed scope and select again."));
        void refresh();
      }else setNotice(t("Nie udało się zmienić wyboru. Spróbuj ponownie.","Selection could not be changed. Try again."));
    }
    finally{if(selectionRequest.current===controller){selectionRequest.current=undefined;setSelecting(false);}}
  }
  function toggle(item:CardRow,checked:boolean,shift:boolean){
    if(selectedMode){choose([item.id],checked);return;}
    if(!result)return;
    if(shift&&rangeStart?.token===result.view_token){void selectRange(checked,rangeStart.id,item.id);return;}
    choose([item.id],checked);
    setRangeStart({id:item.id,token:result.view_token});
  }
  async function browseWhole(){
    if(busy||selecting||offline)return;
    setBusy(true);setNotice("");
    try {
      const response=await api<{id:string}>("catalog/study",{...envelope(settings,set.revision),ids:[set.id],selected:null});
      navigate("/study/"+response.id+"?answer="+answer,{state:{setReturn:saveReturn()}});
    }catch{setNotice(t("Nie zapisano. Wczytaj aktualny zestaw i spróbuj ponownie.","Could not save. Reload the set and try again."));}
    finally{setBusy(false);}
  }
  const listQuery=selectedMode?selectedRows:rows;
  const conflict=listQuery.error instanceof HttpError&&listQuery.error.status===409;
  const disabled=busy||selecting;
  const changing=normalizeSetQuery(text)!==q;
  return <section className="set-reader" ref={container} aria-label={t("Czytnik zestawu","Set reader")}>
    {expired&&<p role="status">{t("Roboczy wybór wygasł. Możesz ponownie zaznaczyć fiszki.","The temporary selection expired. You can select your cards again.")}</p>}
    <div className="panel">
      <SearchBox t={t} value={text} criteria={criteria} onValue={setText} onQuery={commit} onComposition={setComposing} composing={composing}
        onSide={value=>{if(value!==side){setSide(value);resetResults();}}} onMatch={value=>{if(value!==match){setMatch(value);resetResults();}}}/>
      <SetFilters criteria={criteria} facets={result?.facets} t={t} onClear={()=>changeFilters({})}
        onFilter={(filter:Filter)=>changeFilters({...filters,[filter]:!filters[filter]})}
        onSort={value=>{setSort(value);resetResults();}}/>
      {changing&&!composing&&Array.from(normalizeSetQuery(text)).length<=100&&<p className="muted">{t("Aktualizuję wyniki…","Updating results…")}</p>}
      {notice&&<p role="status">{notice}</p>}
      <div className="form-actions set-selection">
        <button type="button" aria-pressed={practice} onClick={()=>{setReveal(undefined);setSeen([]);onPractice(!practice);}}>
          {t("Sprawdź się tutaj","Quiz yourself here")}
        </button>
        {practice&&<span role="status">{t("Odsłonięte fiszki","Cards revealed")}: {seen.length} · {t("Samokontrola nie zmienia postępów.","Self-check does not change progress.")}</span>}
      </div>
      <SelectionBar t={t} count={selected.length} selected={chosen} outside={outside} outsideFailed={scope.isError}
        checking={checkingRevision&&review.isPending} missing={missing.size}
        reviewFailed={checkingRevision&&review.isError} reviewRequired={checkingRevision} showingSelected={selectedMode}
        pageIds={result?.items.map(item=>item.id)??[]} matched={result?.matched??0} disabled={disabled}
        onPage={checked=>choose(result?.items.map(item=>item.id)??[],checked)} onAll={()=>void selectRange(true)}
        onShow={()=>{setShowingSelected(!selectedMode);setSelectedPage(1);setSelectedEdge("first");setActive(undefined);setReveal(undefined);setPhonePreview(false);setRangeStart(undefined);}}
        onClear={clearSelection} onRemoveOutside={()=>{if(inScope&&!checkingRevision)setSelected(previous=>previous.filter(id=>inScope.has(id)));}}
        onAccept={()=>{if(review.data){choose(review.data,false);setCheckedRevision(set.revision);}}}
        onRetry={()=>void (scope.error instanceof HttpError&&scope.error.status===409?refresh():scope.refetch())}
        onRefresh={()=>void refresh()} selecting={selecting}
        onCancel={()=>selectionRequest.current?.abort()}/>
      <div className="form-actions set-selection">
        {selected.length>0?<><button disabled={disabled||offline||checkingRevision||!!stars} onClick={()=>requestStars(selected,true)}>{t("Dodaj gwiazdki","Star selected")}</button>
          <button disabled={disabled||offline||checkingRevision||!!stars} onClick={()=>requestStars(selected,false)}>{t("Usuń gwiazdki","Unstar selected")}</button></>:
          <button disabled={disabled||offline} onClick={()=>void browseWhole()}>{t("Przeglądaj cały zestaw","Browse entire set")}</button>}
      </div>
    </div>
    {stars&&<StarChanges request={stars} path={path} revision={set.revision} settings={settings} offline={offline} t={t}
      onClose={closeStars} onChanged={()=>setReveal(undefined)}/>}
    <RefreshIndicator t={t} active={listQuery.isFetching&&!listQuery.isPending}/>
    {listQuery.isError?<Status t={t} error={listQuery.error} retry={()=>void (conflict?refresh():listQuery.refetch())}/>:
      !items?<Status t={t} variant="list"/>:<>
      {!selectedMode&&result?.anchor_status==="outside_filter"&&<p role="status">{t("Wskazana fiszka nie pasuje do wyszukiwania.","The requested card is outside the search results.")}
        {" "}<button onClick={showUnfiltered}>{t("Pokaż bez filtrów","Show without filters")}</button></p>}
      {!selectedMode&&result?.anchor_status==="unavailable"&&(!hash||hash.startsWith("#card-")||!set.fragment_count)&&<p role="status">{t("Wskazana fiszka jest niedostępna.","The requested card is unavailable.")}</p>}
      <div className="set-workspace" data-phone-preview={phonePreview&&!!row}>
        {(!phoneOnly||!row)&&<CardList items={items} page={pageNumber} pages={pageCount} matched={matched} total={total}
          active={row?.id} selected={chosen} practice={practice} answer={answer} revealed={revealed} filters={filters} t={t} showingSelected={selectedMode}
          onOpen={open} onSelect={toggle} onPage={page} disabled={disabled} starsDisabled={disabled||offline||!!stars}
          onStar={item=>requestStars([item.id],!item.starred)}
          onReveal={toggleReveal} onNext={()=>move(1,true)} onReview={item=>choose([item.id],true)}
          controls={selectedMode&&selectedRows.data?.unavailable.map(id=><p key={id} className="muted">
            {t("Fiszka niedostępna","Card unavailable")} · {(selectionPage-1)*pageSize+pageIds.indexOf(id)+1}
          </p>)}/>}
        {row&&<div className="set-inspector-slot" ref={inspector} tabIndex={-1}
          id={phoneOnly?"card-"+row.id:undefined}
          style={{order:items.indexOf(row)*2+3}}>
          <button type="button" className="set-back-list" onClick={backToList}>{t("Wróć do listy","Back to list")}</button>
          {!practice&&set.actions.includes("edit")&&<button type="button" onClick={editActive}>{t("Edytuj fiszkę","Edit card")}</button>}
          {card.isError?<Status t={t} error={card.error} retry={()=>void refresh()}/>:
          !card.data?<Status t={t} variant="card"/>:!cardReady?
            <Status t={t} error={new HttpError(409,undefined,undefined,"set_view_changed")} retry={()=>void refresh()}/>:
          <CardInspector key={row.id+answer+String(practice)} set={set} row={row} card={card.data.card}
            matched={matched} answer={answer} go={move} t={t} settings={settings} practice={practice} revealed={revealed===row.id}
            previous={!!previousRow||pageNumber>1} next={!!nextRow||pageNumber<pageCount}
            onReveal={()=>toggleReveal(row)} onReview={()=>choose([row.id],true)} reviewDisabled={disabled||chosen.has(row.id)}
            mediaEnabled={!tabHidden}/>}</div>}
      </div>
    </>}
    {planCurrent&&<StudyBatches key={plan.id} plan={plan} setId={set.id} revision={set.revision} archived={!!set.archived_at}
      settings={settings} t={t} offline={offline} saveReturn={saveReturn} onClose={()=>setPlan(undefined)}/>}
    {selected.length>0&&!planCurrent&&<div className="panel set-study-dock form-actions">
      <span>{selected.length} {t("wybranych fiszek","selected cards")} · {answer==="front"?t("Definicja → pojęcie","Definition → term"):t("Pojęcie → definicja","Term → definition")}</span>
      {selected.length===2&&!checkingRevision&&!set.archived_at&&!set.trashed_at&&set.kind==="set"&&
        hasFeature(settings.capabilities,"contrast_practice")&&<Link to={"/progress/contrast?"+new URLSearchParams({
          set:set.id,cards:selected.join(","),answer
        })}>{t("Porównaj te dwie","Compare these two")}</Link>}
      <button className="primary" disabled={offline||disabled||checkingRevision} onClick={openPlan}>{t("Ćwicz wybrane","Practice selected")}</button>
    </div>}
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
