import { useState } from "react";
import { Link,useLocation,useNavigate } from "react-router-dom";
import { api, envelope, canRetryCommand, type Settings, type Envelope } from "../api";
import type { Translate } from "../i18n";
import { reasonLabel } from "./LessonSetup";
export type LessonInfo={can_extend:boolean;kind:"lesson"|"check";scope_kind?:"capacity";planned:number;practiced:number;current:{reason:string;retry:boolean;sources:number}|null;retries:number;remaining:number;parent_session_id:string|null;result:null|{planned:number;practiced:number;counts:Record<string,number>;items:{id:string;key:[string,number,string];material:string;reason:string;category:string;attempted:boolean;answer:unknown;grade:{rule:string;correct:boolean}|null}[]}};
export function LessonResult({id,lesson,settings,t,offline}:{id:string;lesson:LessonInfo;settings:Settings;t:Translate;offline:boolean}){
  const navigate=useNavigate();const [pending,setPending]=useState<Envelope>();const [busy,setBusy]=useState(false);const [error,setError]=useState(false);
  const {state:routeState}=useLocation();
  const outcome=lesson.result;if(!outcome)return null;
  async function check(){if(busy||offline)return;const op=pending??envelope(settings);setPending(op);setBusy(true);setError(false);try{const result=await api<{id:string}>("lessons/"+id+"/check",op);navigate("/learn/"+result.id,{state:routeState});}catch(e){if(!canRetryCommand(e))setPending(undefined);setError(true);}finally{setBusy(false);}}
  const labels:Record<string,string>={first:t("Samodzielnie za pierwszym razem","Independent on first try"),repaired:t("Poprawione samodzielnie","Repaired independently"),return:t("Do powrotu","Revisit"),remaining:t("Nierozpoczęte","Not started"),unavailable:t("Niedostępne","Unavailable")};
  return <section className="panel catalog-form"><h2>{lesson.kind==="check"?t("Sprawdzenie po lekcji","Post-lesson check"):t("Wynik lekcji","Lesson result")}</h2><p>{outcome.practiced} / {outcome.planned} {t("kierunków przećwiczonych","directions practised")}, {outcome.counts.repaired??0} {t("poprawione po błędzie","repaired after a mistake")}.</p>
    <ul className="learning-totals">{Object.entries(labels).map(([key,label])=><li key={key}>{label} <strong>{outcome.counts[key]??0}</strong></li>)}</ul>
    {outcome.items.filter(i=>i.category==="return"||i.category==="unavailable").map(i=><details key={i.id}><summary>{labels[i.category]} · {reasonLabel(i.reason,t)} · {i.key[2]==="front"?t("Pojęcie","Term"):t("Definicja","Definition")}</summary>{i.answer!=null&&<p>{t("Twoja odpowiedź","Your answer")}: {typeof i.answer==="string"?i.answer:JSON.stringify(i.answer)}</p>}{i.grade&&<p>{t("Reguła oceny","Grading rule")}: {i.grade.rule}</p>}{i.category!=="unavailable"&&<Link to={"/material/"+i.material}>{t("Zobacz zestaw","View set")}</Link>}</details>)}
    {error&&<p role="alert">{t("Nie udało się rozpocząć sprawdzenia. Karty mogły się zmienić.","Could not start the check. Cards may have changed.")}</p>}
    <div className="form-actions">{lesson.kind==="lesson"&&outcome.practiced>0&&<button className="primary" disabled={offline||busy} onClick={()=>void check()}>{pending?t("Sprawdź i ponów","Check and retry"):t("Sprawdź się","Check yourself")}</button>}
    {lesson.remaining>0&&<Link to={"/learn?tab=lesson&remaining="+id} state={routeState}>{t("Dokończ pozostałe","Finish remaining")}</Link>}{lesson.parent_session_id&&<Link to={"/learn/"+lesson.parent_session_id} state={routeState}>{t("Wróć do lekcji","Back to lesson")}</Link>}<Link to="/">{t("Wróć do Dzisiaj","Return to Today")}</Link></div></section>;
}
