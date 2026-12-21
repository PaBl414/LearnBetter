import { useEffect,useRef,useState } from "react";
import { useQuery,useQueryClient } from "@tanstack/react-query";
import { Link,useNavigate,useParams,useSearchParams } from "react-router-dom";
import { api,envelope,canRetryCommand,errorMessage,type Settings,type Material } from "../api";
import type { Translate } from "../i18n";
import { useUnsavedChanges } from "../unsavedChanges";
import { newPayload,newItem,peekIncoming,clearIncoming,putIncoming,type Draft,type DraftState,type Reference,type Item,type Target } from "./workshopDraft";
import { useWorkshopDraft } from "./useWorkshopDraft";
import { SourcePanel } from "./SourcePanel";
import { Composer,CardDiff,Rehearsal,type Match } from "./CardComposer";
import "./workshop.css";

type Props={settings:Settings;t:Translate;offline:boolean};
type Matches=Record<string,{count:number;matches:Match[]}>;
type Preview={can_publish:boolean;counts:Record<string,number>;blockers:{code:string;draft_item_id:string|null}[];warnings:{code:string;draft_item_id:string|null}[];estimated_delta_bytes:number;quota_limit:number|null;target_title:string;preview_token:string};
type Publication={set_id:string;revision:number;added_ids:string[];updated_ids:string[];attached_count:number;skipped_count:number};
export function WorkshopPage(props:Props){
  const {id}=useParams();
  if(props.settings.role!=="edit")return <p role="alert">{props.t("Wymagany dostęp do edycji.","Editing access required.")}</p>;
  return id?<Loader key={id} id={id} {...props}/>:<WorkshopList {...props}/>;
}
function WorkshopList({settings,t,offline}:Props){
  const navigate=useNavigate(),query=useQueryClient(),[params]=useSearchParams();
  const [incoming]=useState(peekIncoming),[title,setTitle]=useState(incoming?.title||t("Notatki","Notes"));
  const [page,setPage]=useState(1),[busy,setBusy]=useState(false),[error,setError]=useState<unknown>();
  const pending=useRef<{key:string;command:ReturnType<typeof envelope>}|undefined>(undefined);
  const list=useQuery({queryKey:["workshop",page],queryFn:()=>api<{items:(Omit<Draft,"payload">&{item_count:number})[];more:boolean}>("workshops?page="+page)});
  async function create(){
    if(busy||!title.trim())return;
    setBusy(true);setError(undefined);
    try{
      const payload=newPayload(title.trim()),target=params.get("set");
      if(target){const set=await api<{revision:number}>("editor/"+target);payload.target={kind:"existing",set_id:target,revision:set.revision};}
      const value={title:title.trim(),payload},key=JSON.stringify(value);
      const command=pending.current?.key===key?pending.current.command:envelope(settings);
      pending.current={key,command};
      const result=await api<{id:string}>("workshops",{...command,...value});
      pending.current=undefined;void query.invalidateQueries({queryKey:["workshop"]});navigate("/workshop/"+result.id);
    }catch(e){if(!canRetryCommand(e))pending.current=undefined;setError(e);}finally{setBusy(false);}
  }
  return <section className="workshop-page">
    <div className="title-row"><h1 id="page-title" tabIndex={-1}>{t("Warsztat fiszek","Flashcard workshop")}</h1><Link to="/library">{t("Biblioteka","Library")}</Link></div>
    {incoming&&<section className="panel"><p>{t("Przeniesiono materiał. Wybierz szkic.","Material received. Choose a draft.")}</p><p className="workshop-excerpt">{incoming.text.slice(0,200)}</p>
      {incoming.returnTo&&<Link to={incoming.returnTo} onClick={clearIncoming}>{t("Wróć do źródła","Return to source")}</Link>}</section>}
    <section className="panel catalog-form"><h2>{t("Nowy szkic","New draft")}</h2><label>{t("Nazwa szkicu","Draft name")}<input value={title} maxLength={120} onChange={e=>setTitle(e.target.value)}/></label>
      <button className="primary" disabled={busy||offline||!title.trim()} onClick={()=>void create()}>{t("Rozpocznij warsztat","Start workshop")}</button>
      {error!=null&&<p role="alert">{errorMessage(error,t,true)??t("Nie udało się utworzyć szkicu.","Could not create draft.")}</p>}</section>
    <section className="panel"><h2>{t("Twoje szkice","Your drafts")}</h2>
      {list.isPending?<p role="status">{t("Ładowanie…","Loading…")}</p>:list.isError?<button onClick={()=>void list.refetch()}>{t("Ponów","Retry")}</button>:
        !list.data.items.length?<p>{t("Nie masz jeszcze szkiców.","No drafts yet.")}</p>:<ul className="workshop-list">{list.data.items.map(d=><li key={d.id}><Link to={"/workshop/"+d.id}><strong>{d.title}</strong><span>{d.item_count} {t("propozycji","proposals")} · {new Date(d.updated_at).toLocaleString()}</span></Link></li>)}</ul>}
      <div className="form-actions"><button disabled={page===1} onClick={()=>setPage(p=>p-1)}>{t("Wstecz","Previous")}</button><span>{page}</span><button disabled={!list.data?.more} onClick={()=>setPage(p=>p+1)}>{t("Dalej","Next")}</button></div>
    </section>
  </section>;
}
function Loader({id,...props}:Props&{id:string}){
  const detail=useQuery({queryKey:["workshop",id],queryFn:()=>api<Draft>("workshops/"+id),staleTime:0,refetchOnMount:"always",gcTime:0,refetchOnWindowFocus:false,refetchOnReconnect:false});
  if(!detail.data)return <section className="panel"><Link to="/workshop">{props.t("Wróć do szkiców","Back to drafts")}</Link><p role="status">{detail.isError?props.t("Szkic niedostępny.","Draft unavailable."):props.t("Ładowanie…","Loading…")}</p></section>;
  return <Editor initial={detail.data} {...props}/>;
}
function Editor({initial,settings,t,offline}:Props&{initial:Draft}){
  const draft=useWorkshopDraft(initial,settings,offline),{current}=draft,payload=current.payload;
  const navigate=useNavigate(),query=useQueryClient(),path="workshops/"+initial.id;
  const [incoming]=useState(peekIncoming);
  useEffect(()=>{clearIncoming();},[]);
  const [note,setNote]=useState(incoming?.text||payload.sources[0]?.text||"");
  const [noteRef,setNoteRef]=useState<Reference|undefined>(incoming?.reference);
  const [active,setActive]=useState(payload.active_item_id??payload.items[0]?.draft_item_id??"");
  const [selectedMatch,setSelectedMatch]=useState<Match>(),[matches,setMatches]=useState<Matches>(),[preview,setPreview]=useState<Preview>();
  const [published,setPublished]=useState<Publication>(),[busy,setBusy]=useState(false),[error,setError]=useState<unknown>();
  const [mergeChoice,setMergeChoice]=useState<Record<string,"mine"|"remote">>({}),[rehearse,setRehearse]=useState(false);
  const attempt=useRef<{token:string;command:ReturnType<typeof envelope>}|undefined>(undefined);
  const discardAttempt=useRef<ReturnType<typeof envelope>|undefined>(undefined),recoveryAttempt=useRef<ReturnType<typeof envelope>|undefined>(undefined);
  const materials=useQuery({queryKey:["library","workshop-targets"],queryFn:()=>api<Material[]>("library"),enabled:!offline});
  const item=payload.items.find(i=>i.draft_item_id===active)??payload.items[0];
  const temporary=Boolean(note&&!payload.sources.some(s=>s.text===note));
  useUnsavedChanges(!published&&(draft.dirty||temporary||!!attempt.current),t("Szkic lub notatka zawiera niezapisane zmiany. Opuścić warsztat?","Draft or notes contain unsaved changes. Leave workshop?"));
  function update(next:Partial<DraftState>,group=""){
    setPreview(undefined);setMatches(undefined);setSelectedMatch(undefined);setRehearse(false);
    draft.edit({...current,...next},group);
  }
  function changePayload(next:Partial<typeof payload>,group=""){update({payload:{...payload,...next}},group);}
  function replaceItem(changes:Partial<Item>,group=""){
    if(!item)return;
    const updated={...item,...changes};
    if(Object.keys(changes).some(k=>!["decision","resolution"].includes(k)))updated.resolution=null;
    changePayload({items:payload.items.map(i=>i.draft_item_id===item.draft_item_id?updated:i)},group);
  }
  function activate(id:string){setActive(id);setSelectedMatch(undefined);setRehearse(false);}
  function add(row:Item){
    if(payload.items.length>=50)return;
    changePayload({items:[...payload.items,row],active_item_id:row.draft_item_id});activate(row.draft_item_id);
  }
  async function execute(fn:()=>Promise<void>){
    if(busy||offline)return;
    setBusy(true);setError(undefined);
    try{await fn();}catch(e){setError(e);}finally{setBusy(false);}
  }
  async function selectTarget(value:string){await execute(async()=>{
    let target:Target={kind:"new",title:current.title.trim()||t("Notatki","Notes")};
    if(value){const next=await api<{revision:number}>("editor/"+value);target={kind:"existing",set_id:value,revision:next.revision};}
    changePayload({target,items:payload.items.map(i=>({...i,resolution:null}))});
  });}
  async function check(){await execute(async()=>{const rev=await draft.flush();setMatches(await api<Matches>(path+"/matches",{revision:rev}));setPreview(await api<Preview>(path+"/preview",{revision:rev}));});}
  async function publishNow(){
    if(!preview?.can_publish)return;
    await execute(async()=>{
      const rev=await draft.flush(),token=preview.preview_token;
      const command=attempt.current?.token===token?attempt.current.command:envelope(settings,rev);
      attempt.current={token,command};
      try{
        const result=await api<Publication>(path+"/publish",{...command,preview_token:token});
        setPublished(result);setNote("");clearIncoming();void query.invalidateQueries();attempt.current=undefined;
      }catch(e){if(!canRetryCommand(e)){attempt.current=undefined;setPreview(undefined);}throw e;}
    });
  }
  async function discard(){if(!window.confirm(t("Usunąć ten szkic i wszystkie jego propozycje?","Delete this draft and all proposals?")))return;
    await execute(async()=>{const rev=await draft.flush(),command=discardAttempt.current??=envelope(settings,rev);
      try{await api(path+"/discard",command);void query.invalidateQueries({queryKey:["workshop"]});navigate("/workshop");}
      catch(e){if(!canRetryCommand(e))discardAttempt.current=undefined;throw e;}});
  }
  async function recover(){await execute(async()=>{const command=recoveryAttempt.current??=envelope(settings);try{
    const result=await api<{id:string}>("workshops",{...command,...current});putIncoming({text:note,reference:noteRef});navigate("/workshop/"+result.id);
    }catch(e){if(!canRetryCommand(e))recoveryAttempt.current=undefined;throw e;}});}
  if(published){const ids=[...new Set([...published.added_ids,...published.updated_ids])];return <section className="panel"><h1>{t("Zapisano zestaw","Set published")}</h1>
    <p>{t("Dodano","Added")}: {published.added_ids.length} · {t("Poprawiono","Updated")}: {published.updated_ids.length} · {t("Cytaty","Citations")}: {published.attached_count}</p>
    <div className="form-actions"><Link to={"/material/"+published.set_id}>{t("Otwórz zestaw","Open set")}</Link>{ids.length>0&&<Link className="primary" to={"/learn?tab=lesson&set="+published.set_id+"&cards="+ids.join(",")}>{t("Ucz się z nowych i zmienionych kart","Study new and updated cards")}</Link>}<Link to="/workshop">{t("Warsztat","Workshop")}</Link></div></section>;}
  const labels={saved:t("Zapisano szkic","Draft saved"),dirty:t("Niezapisane zmiany","Unsaved changes"),saving:t("Zapisywanie…","Saving…"),error:t("Zmiany tylko na tym urządzeniu — nie zamykaj karty","Changes only on this device — keep this tab open"),conflict:t("Konflikt wersji","Version conflict"),deleted:t("Szkic usunięto na innym urządzeniu","Draft removed on another device")};
  const frozen=busy||draft.status==="conflict"||draft.status==="deleted"||!!attempt.current;
  const merged=draft.merge(mergeChoice);
  return <section className="workshop-page" onCompositionStart={draft.startComposition} onCompositionEnd={draft.endComposition}>
    <div className="title-row"><Link to="/workshop">{t("← Szkice","← Drafts")}</Link><span role="status" className="workshop-status">{labels[draft.status]}</span></div>
    <h1 id="page-title" tabIndex={-1}>{t("Warsztat fiszek","Flashcard workshop")}</h1>
    {incoming?.warning&&<p role="status">{t("Cytat pochodzi z fragmentu o niskiej pewności OCR. Sprawdź treść.","The quote has low OCR confidence. Review its text.")}</p>}
    {(error!=null||draft.error!=null)&&<p role="alert">{errorMessage(error??draft.error,t,true)??t("Nie udało się wykonać operacji. Sprawdź dane i połączenie.","Could not complete the action. Check the data and connection.")}</p>}
    {draft.status==="conflict"&&merged&&<section className="panel"><h2>{t("Porównaj wersje szkicu","Compare draft versions")}</h2>
      <p>{t("Niezależne zmiany zostaną połączone. Wybierz wersję spornych pól.","Independent changes are merged. Choose the conflicting version.")}</p>
      {merged.conflicts.map(c=><details key={c.path}><summary>{c.path}</summary><div className="workshop-diff"><pre>{JSON.stringify(c.mine,null,2)}</pre><pre>{JSON.stringify(c.remote,null,2)}</pre></div><label>{t("Wybierz wersję pola","Choose field version")}<select value={mergeChoice[c.path]??""} onChange={e=>setMergeChoice({...mergeChoice,[c.path]:e.target.value as "mine"|"remote"})}><option value="">{t("Wybierz","Choose")}</option><option value="mine">{t("Moja wersja","My version")}</option><option value="remote">{t("Drugie urządzenie","Other device")}</option></select></label></details>)}
      <button disabled={merged.conflicts.some(c=>!mergeChoice[c.path])} onClick={()=>{draft.accept(merged.merged);setMergeChoice({});}}>{t("Zatwierdź scalenie","Confirm merge")}</button></section>}
    {draft.status==="deleted"&&<button disabled={busy||offline} onClick={()=>void recover()}>{t("Odzyskaj jako nowy szkic","Recover as new draft")}</button>}
    {attempt.current&&<section className="panel"><p>{t("Oczekiwanie na potwierdzenie publikacji. Ponów tę samą operację.","Publication confirmation pending. Retry the same operation.")}</p><button disabled={busy||offline} onClick={()=>void publishNow()}>{t("Ponów publikację","Retry publication")}</button></section>}
    <fieldset disabled={frozen} className="panel catalog-form workshop-target"><legend>{t("Cel i szkic","Target and draft")}</legend>
      <label>{t("Nazwa szkicu","Draft name")}<input maxLength={120} value={current.title} onChange={e=>update({title:e.target.value},"title")}/></label>
      <label>{t("Docelowy zestaw","Destination set")}<select disabled={offline} value={payload.target.kind==="existing"?payload.target.set_id:""} onChange={e=>void selectTarget(e.target.value)}>
        <option value="">{t("Nowy zestaw","New set")}</option>{materials.data?.filter(m=>!m.kind||m.kind==="set").map(m=><option key={m.id} value={m.id}>{m.title}</option>)}</select></label>
      {payload.target.kind==="new"?<label>{t("Tytuł zestawu","Set title")}<input maxLength={120} value={payload.target.title} onChange={e=>changePayload({target:{kind:"new",title:e.target.value}},"target-title")}/></label>:
        <button type="button" disabled={offline} onClick={()=>void selectTarget(payload.target.kind==="existing"?payload.target.set_id:"")}>{t("Odśwież rewizję celu","Refresh target revision")}</button>}
      <div className="form-actions"><button disabled={!draft.canUndo} onClick={()=>{setPreview(undefined);setMatches(undefined);draft.undo();}}>{t("Cofnij","Undo")}</button><button disabled={!draft.canRedo} onClick={()=>{setPreview(undefined);setMatches(undefined);draft.redo();}}>{t("Ponów","Redo")}</button>
        <button disabled={offline||!draft.dirty} onClick={()=>void execute(async()=>{await draft.flush();})}>{t("Zapisz szkic","Save draft")}</button></div>
    </fieldset>
    <div className="workshop-grid">
      <SourcePanel t={t} offline={offline} frozen={frozen} note={note} noteRef={noteRef} returnTo={incoming?.returnTo} full={payload.sources.length>0} fullText={payload.sources[0]?.text} count={payload.items.length}
        onNote={value=>{setNote(value);setNoteRef(undefined);if(payload.sources.length)changePayload({sources:value?[{id:payload.sources[0].id,text:value}]:[]},"note");}}
        onRetain={sources=>changePayload({sources})} add={add}/>
      <fieldset disabled={frozen} className="panel catalog-form"><legend>{t("Propozycje","Proposals")} · {payload.items.length}/50</legend>
        <div className="workshop-tabs" role="group" aria-label={t("Wybierz propozycję","Select proposal")}>{payload.items.map((row,index)=><button key={row.draft_item_id} aria-pressed={row===item} onClick={()=>activate(row.draft_item_id)} title={row.front}>{index+1} {row.decision==="include"?"✓":row.decision==="skip"?"–":"?"}</button>)}</div>
        <button disabled={payload.items.length>=50} onClick={()=>add(newItem())}>{t("Dodaj pustą fiszkę","Add blank card")}</button>
        {item&&<>{!rehearse&&<Composer key={item.draft_item_id} item={item} items={payload.items} t={t} noteRef={noteRef} replace={replaceItem} change={items=>changePayload({items,active_item_id:items.some(i=>i.draft_item_id===active)?active:items[0]?.draft_item_id??null})}/>}
          <button disabled={offline||!item.front.trim()||!item.back.trim()} onClick={()=>setRehearse(!rehearse)}>{rehearse?t("Wróć do edycji","Return to editing"):t("Zobacz jak uczeń","Rehearse as a learner")}</button>
          {rehearse&&<Rehearsal key={item.draft_item_id} path={path} item={item} flush={draft.flush} t={t}/>}
          {!rehearse&&matches?.[item.draft_item_id]&&<section className="workshop-matches"><h3>{t("Dopasowania","Matches")} ({matches[item.draft_item_id].count})</h3>
            {matches[item.draft_item_id].matches.map(m=><button key={m.scope+m.id} onClick={()=>setSelectedMatch(m)}>{m.kind} · {m.title??t("Szkic","Draft")} · {m.row.front.slice(0,70)}</button>)}</section>}
          {!rehearse&&selectedMatch&&<CardDiff key={selectedMatch.id+selectedMatch.fingerprint} match={selectedMatch} item={item} t={t} save={resolution=>replaceItem({resolution})}/>}
          {item.resolution&&<><p>{t("Zapisane rozstrzygnięcie","Saved resolution")}: {item.resolution.action}</p><button onClick={()=>replaceItem({resolution:null})}>{t("Wyczyść decyzję","Clear resolution")}</button></>}
        </>}
      </fieldset>
    </div>
    <section className="panel catalog-form">
      <h2>{t("Kontrola i publikacja","Review and publish")}</h2>
      <button disabled={frozen||offline} onClick={()=>void check()}>{t("Sprawdź szkic","Review draft")}</button>
      {preview&&<><h3>{preview.target_title}</h3><div className="workshop-counts">{Object.entries(preview.counts).map(([key,value])=><span key={key}>{({add:t("Nowe","New"),update:t("Poprawki","Updates"),attach_only:t("Tylko cytaty","Citations only"),skip:t("Pominięte","Skipped"),attached:t("Powiązania","Links")} as Record<string,string>)[key]}: <strong>{value}</strong></span>)}</div>
        <p>{t("Szacowana zmiana zajętego miejsca","Estimated storage change")}: {preview.estimated_delta_bytes.toLocaleString()} B{preview.quota_limit!=null&&" · "+t("Limit","Limit")+": "+preview.quota_limit.toLocaleString()+" B"}</p>
        {preview.blockers.map((b,index)=><button key={index} className="workshop-blocker" onClick={()=>b.draft_item_id&&activate(b.draft_item_id)}>{t("Blokada","Blocker")}: {message(b.code,t)}{b.draft_item_id?" · "+(payload.items.findIndex(i=>i.draft_item_id===b.draft_item_id)+1):""}</button>)}
        {preview.warnings.map((w,index)=><p key={index}>{message(w.code,t)}</p>)}
        <button className="primary" disabled={frozen||offline||!preview.can_publish} onClick={()=>void publishNow()}>{payload.target.kind==="new"?t("Utwórz zestaw","Create set"):t("Zapisz zmiany w zestawie","Publish changes")}</button></>}
      <button disabled={frozen||offline} onClick={()=>void discard()}>{t("Usuń szkic","Discard draft")}</button>
    </section>
  </section>;
}
function message(code:string,t:Translate){return ({
  pending:t("Wybierz decyzję dla fiszki.","Choose a decision."),incomplete:t("Uzupełnij obie strony.","Complete both sides."),
  duplicate_review:t("Rozstrzygnij duplikat.","Resolve duplicate."),duplicate_changed:t("Dopasowanie zmieniło się; usuń decyzję i sprawdź ponownie.","Match changed; clear decision and review."),
  source_changed:t("Dokument zmienił się. Zweryfikuj cytat.","Document changed. Verify the quote."),target_missing:t("Cel nie istnieje.","Target missing."),
  target_changed:t("Zestaw zmienił się; odśwież rewizję celu.","Target changed; refresh its revision."),set_full:t("Zestaw przekroczyłby 5000 wierszy.","Set would exceed 5000 rows."),
  review_fields:t("Potwierdź pola i reguły oceny.","Confirm fields and grading rules."),multiple_updates:t("Dwie propozycje zmieniają tę samą kartę.","Two proposals change the same card."),
  no_new_quote:t("Nie ma nowego cytatu do dodania.","No new citation to attach."),empty_publication:t("Brak zmian do publikacji.","No changes to publish."),
  long_answer:t("Długa odpowiedź — rozważ podział.","Long answer — consider splitting."),discard_unused:t("Pełna notatka i pominięte propozycje znikną razem ze szkicem.","The full note and skipped proposals will be removed with the draft."),
  quota_estimate:t("Szacunkowo przekraczasz limit; ostateczna kontrola przy zapisie.","Estimated quota exceeded; final check at publication.")
} as Record<string,string>)[code]??code;}

