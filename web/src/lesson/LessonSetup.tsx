import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, HttpError, type Settings } from "../api";
import { useSessionCommand } from "../sessionCommand";
import type { Translate } from "../i18n";
import { DirectionSelect, type Direction } from "../goals";
import { cardUUID, markBatch, readCardIds } from "../setView/setStudy";
import { ReturnToSet } from "../setView/ReturnToSet";

export const reasonLabel = (reason: string,t:Translate) => ({repair:t("Błąd do poprawy","Mistake to repair"),due:t("Termin powtórki","Review due"),missing:t("Nowy kierunek","New direction"),strengthen:t("Samodzielna odpowiedź","Independent recall"),check:t("Sprawdzenie pamięci","Memory check")} as Record<string,string>)[reason];
export const reasonExplanation = (reason:string,t:Translate) => ({repair:t("Ta odpowiedź wymaga jeszcze poprawy.","This answer still needs practice."),due:t("To dobry moment na powtórkę tej fiszki.","This is a good time to review this card."),missing:t("Tej strony jeszcze nie ćwiczyłeś.","You have not practised this direction yet."),strengthen:t("Spróbuj teraz odpowiedzieć bez wyboru.","Try to answer without choosing from options."),check:t("Sprawdź, co zostało w pamięci.","Check what you remember.")} as Record<string,string>)[reason];
type Kind = "today"|"goals"|"set"|"cards"|"remaining";
type Preview={policy_version:number;plan_token:string;unique_cards:number;planned_questions:number;by_reason:Record<string,number>;skipped:Record<string,number>;estimated_seconds:number;estimate_source:string;reserve_seconds:number;materials:string[];day_off:boolean;fallback:boolean;empty_reason:string|null};
export function LessonSetup({settings,t,offline}:{settings:Settings;t:Translate;offline:boolean}){
  const [params,setParams]=useSearchParams();const navigate=useNavigate();const query=useQueryClient();
  const {state:routeState}=useLocation();
  const [message,setMessage]=useState("");const [busy,setBusy]=useState(false);const command=useSessionCommand();
  const mode:Kind=params.has("cards")?"cards":params.has("remaining")?"remaining":params.has("set")?"set":params.has("goals")?"goals":"today";
  const minutes=[5,10,20].includes(Number(params.get("minutes")))?Number(params.get("minutes")):10;
  const direction:Direction=params.get("direction")==="back"||params.get("direction")==="both"?params.get("direction") as Direction:"front";
  const goalIds=(params.get("goals")||"").split(",").filter(Boolean).sort(); const setId=params.get("set")||"";
  const {ids:cardIds,problem}=readCardIds(params.get("cards"),50);
  function update(values:Record<string,string|null>){const next=new URLSearchParams(params);for(const [k,v] of Object.entries(values)){if(v===null)next.delete(k);else next.set(k,v);}setParams(next,{replace:true});}
  function choose(kind:Kind){update({set:kind==="set"?"":null,goals:kind==="goals"?"":null,remaining:null,cards:null});}
  const scope=mode==="today"?{kind:mode}:mode==="goals"?{kind:mode,goal_ids:goalIds}:mode==="remaining"?{kind:mode,session_id:params.get("remaining")}:
    mode==="cards"?{kind:mode,set_id:setId,direction,card_ids:cardIds}:{kind:mode,set_id:setId,direction};
  const valid=mode==="goals"?goalIds.length>0:mode==="cards"?!!cardIds&&cardUUID.test(setId)&&!params.has("remaining"):
    mode==="set"?!!setId:true;
  const spec={scope,minutes};const key=["study","lesson-preview",spec];
  const preview=useQuery({queryKey:key,queryFn:()=>api<Preview>("lessons/preview",spec),enabled:valid&&!offline,retry:false,staleTime:0});
  const catalog=useQuery({queryKey:["library","lesson-sets"],queryFn:()=>api<{items:{id:string;title:string;kind:string;card_count:number}[]}>("catalog"),enabled:mode==="set"&&!offline});
  const goals=useQuery({queryKey:["study","lesson-goals"],queryFn:()=>api<{items:{id:string;title:string;deadline:string}[]}>("progress/goals"),enabled:mode==="goals"&&!offline});
  const data=preview.data;const locked=busy||!!command.uncertain;
  async function start(){if(busy||offline||!valid||!data?.planned_questions)return;setBusy(true);setMessage("");
    const values=command.uncertain?.values??{...spec,plan_token:data.plan_token};
    try{const {result}=await command.send<{id:string}>(settings,0,"lessons/start","start",values,values);void query.invalidateQueries({queryKey:["study"]});
      if(mode==="cards")markBatch(routeState?.setBatch,"started");navigate("/learn/"+result.id,{state:routeState});}
    catch(e){if(e instanceof HttpError&&e.status===409){setMessage(t("Zmieniono zakres lub postępy. Sprawdź nowy plan.","Scope or progress changed. Review the new plan."));await preview.refetch();}else setMessage(t("Nie udało się rozpocząć lekcji. Spróbuj ponownie.","Could not start the lesson. Try again."));}finally{setBusy(false);}}
  return <><ReturnToSet settings={settings} t={t}/><Link to="/learn">{t("Zwykła nauka","Regular learning")}</Link><h1 id="page-title" tabIndex={-1}>{t("Ułóż lekcję","Plan a lesson")}</h1>
    {mode==="cards"&&!valid&&<p role="alert">{problem==="limit"?t("Jedna partia może zawierać najwyżej 50 fiszek.","A batch can contain at most 50 cards."):
      t("Wybierz poprawne, niepowtarzające się fiszki z jednego zestawu.","Choose valid, unique cards from one set.")}</p>}
    {offline&&<p role="status">{t("Brak połączenia. Możesz skorzystać z pobranych pakietów.","Offline. You can use downloaded packs.")} <Link to="/offline">{t("Pakiety offline","Offline packs")}</Link></p>}
    <section className="panel catalog-form"><fieldset disabled={locked||offline}><legend>{t("Ile masz czasu?","How much time do you have?")}</legend><div className="form-actions">{[5,10,20].map(n=><label key={n}><input type="radio" name="lesson-minutes" checked={minutes===n} onChange={()=>update({minutes:String(n)})}/> {n} min</label>)}</div></fieldset>
    <fieldset disabled={locked||offline||mode==="cards"&&!!routeState?.setBatch}><legend>{t("Zakres","Scope")}</legend>{([['today',t("Na dziś","Today")],['goals',t("Wybrane cele","Selected goals")],['set',t("Zestaw","Set")]] as const).map(([v,label])=><label key={v}><input type="radio" name="lesson-scope" checked={mode===v} onChange={()=>choose(v)}/> {label}</label>)}
      {mode==="remaining"&&<p>{t("Pozostałe kierunki z lekcji","Remaining lesson directions")}</p>}{mode==="cards"&&<p>{t("Wybrane fiszki","Selected cards")}</p>}
      {mode==="goals"&&(goals.isError?<p role="alert">{t("Nie udało się pobrać celów.","Could not load goals.")}</p>:goals.isPending?<p role="status">{t("Ładowanie celów…","Loading goals…")}</p>:goals.data?.items.length?goals.data.items.map(g=><label key={g.id}><input type="checkbox" checked={goalIds.includes(g.id)} disabled={!goalIds.includes(g.id)&&goalIds.length>=20} onChange={e=>update({goals:(e.target.checked?[...goalIds,g.id]:goalIds.filter(id=>id!==g.id)).sort().join(",")})}/> {g.title} · {g.deadline}</label>):<Link to="/progress?tab=plan">{t("Utwórz cel nauki","Create a study goal")}</Link>)}
      {mode==="set"&&<label>{t("Zestaw","Set")}<select value={setId} onChange={e=>update({set:e.target.value})}><option value="">{t("Wybierz zestaw","Choose a set")}</option>{catalog.data?.items.filter(i=>i.kind==="set"&&i.card_count>0).map(i=><option key={i.id} value={i.id}>{i.title}</option>)}</select></label>}
      {(mode==="set"||mode==="cards")&&<DirectionSelect value={direction} change={d=>update({direction:d})} t={t}/>}
    </fieldset></section>
    {!offline&&valid&&<section className="panel catalog-form" aria-busy={preview.isFetching}><h2>{t("Twój plan","Your plan")}</h2>
      {preview.isFetching&&<p role="status">{t("Układam lekcję…","Planning your lesson…")}</p>}{preview.isError&&<><p role="alert">{t("Nie udało się przygotować planu.","Could not prepare a plan.")}</p><button onClick={()=>void preview.refetch()}>{t("Ponów","Retry")}</button></>}
      {data&&!preview.isError&&<><p className="round-result-main"><strong>{data.planned_questions}</strong> {t("pytań z","questions from")} {data.unique_cards} {t("fiszek","cards")}</p>
        <ul className="learning-totals">{Object.entries(data.by_reason).map(([r,n])=><li key={r}>{reasonLabel(r,t)} <strong>{n}</strong></li>)}</ul>
        {data.materials.length>0&&<div>{data.materials.slice(0,3).join(" · ")}{data.materials.length>3&&<details><summary>{t("Więcej zestawów","More sets")}</summary>{data.materials.slice(3).join(" · ")}</details>}</div>}
        {!!data.planned_questions&&<p>{t("Szacowany czas","Estimated time")}: {Math.ceil(data.estimated_seconds/60)} min · {data.estimate_source==="own"?t("Twoje tempo","Your pace"):data.estimate_source==="mixed"?t("Szacunek mieszany","Mixed estimate"):t("Tempo domyślne","Default pace")} · {t("Zapas","Reserve")} {Math.ceil(data.reserve_seconds/60)} min.</p>}
        {data.fallback&&<p>{t("Plan z błędów i terminowych powtórek.","Plan from mistakes and due reviews.")}</p>}{data.day_off&&<p>{t("Niektóre cele mają dzień wolny.","Some goals have a day off.")}</p>}
        {Object.entries(data.skipped).filter(([,n])=>n>0).map(([k,n])=><p key={k}>{({unfit:t("Nie zmieściło się","Did not fit"),deferred:t("Odłożone","Deferred"),reserved:t("Zarezerwowane offline","Reserved offline"),unsupported:t("Brak obsługiwanego pytania","No supported question")} as Record<string,string>)[k]}: {n}</p>)}
        {!data.planned_questions&&<p>{data.empty_reason==="day_off"?t("Dzień wolny. Wybierz ręcznie cel lub zestaw.","A day off. Choose a goal or set manually."):data.empty_reason==="deferred"?t("Wszystkie kierunki odłożono lub zarezerwowano.","All directions are deferred or reserved."):t("Brak materiału w tym zakresie. Wybierz inny.","No material in this scope. Choose another.")}</p>}
        {message&&<p role="alert">{message}</p>}<button className="primary" disabled={busy||offline||!data.planned_questions||(!command.uncertain&&preview.isFetching)} onClick={()=>void start()}>{command.uncertain?t("Sprawdź i ponów","Check and retry"):t("Zacznij","Start")}</button></>}
    </section>}</>;
}
