import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, type Settings } from "../api";
import { useSessionCommand } from "../sessionCommand";
import type { Translate } from "../i18n";
import { batches, saveBatchVisit, markBatch, type BatchMode, type BatchStatus, type ReviewPreview, type StudyPlan } from "./setStudy";

export function StudyBatches({ plan, setId, revision, archived, settings, t, offline, saveReturn, onClose }: {
  plan: StudyPlan; setId: string; revision: number; archived: boolean; settings: Settings; t: Translate;
  offline: boolean; saveReturn: () => string; onClose: () => void;
}) {
  const [mode,setMode]=useState<BatchMode>(archived?"browse":plan.mode);
  const [part,setPart]=useState(plan.part);
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const command=useSessionCommand();
  const navigate=useNavigate();
  const options=batches(plan.ids,mode==="lesson"?50:100);
  const selectedPart=Math.min(part,options.length-1);
  const ids=options[selectedPart]??[];
  const review=useQuery({
    queryKey:["study","set-batch-preview",ids,revision],
    queryFn:({signal})=>api<ReviewPreview>("flashcards/selection-preview",{ids},undefined,signal),
    enabled:mode==="review"&&!offline&&ids.length>0,gcTime:0,retry:false,
  });
  const blocked=busy||!!command.uncertain;
  const labels:Record<BatchMode,string>={browse:t("Przeglądaj wybrane","Browse selected"),
    review:t("Powtórki FSRS","FSRS reviews"),lesson:t("Ułóż lekcję","Plan a lesson")};
  const statuses:Record<BatchStatus,string>={selected:t("Wybrano","Selected"),opened:t("Otwarto","Opened"),
    started:t("Rozpoczęto","Started"),finished:t("Ukończono","Completed")};

  async function open(){
    if(busy||offline||!ids.length||(mode==="review"&&(!review.data||review.isFetching||review.isError)))return;
    setMessage("");
    plan.mode=mode;plan.part=selectedPart;
    const visit=saveBatchVisit(plan,mode,selectedPart,ids,review.data?.selection_token);
    const state={setReturn:saveReturn(),setBatch:visit};
    if(mode==="review"){
      navigate("/flashcards?"+new URLSearchParams({cards:ids.join(","),answer:plan.direction,review:"1",batch:"1"}),{state});
    }else if(mode==="lesson"){
      navigate("/learn?"+new URLSearchParams({tab:"lesson",set:setId,cards:ids.join(","),direction:plan.direction}),{state});
    }else{
      setBusy(true);
      const values=command.uncertain?.values??{ids:[setId],selected:ids,ordered:true};
      try{
        const {result}=await command.send<{id:string}>(settings,revision,"catalog/study","set-batch",values,values);
        markBatch(visit,"opened");
        navigate("/study/"+result.id+"?answer="+plan.direction,{state});
      }catch{setMessage(t("Nie udało się otworzyć partii. Sprawdź aktualny wybór i ponów.","Could not open this batch. Check the selection and retry."));}
      finally{setBusy(false);}
    }
  }

  return <section className="panel set-batches" aria-labelledby="set-batches-title">
    <h2 id="set-batches-title">{t("Ćwicz wybrane","Practice selected")} · {plan.ids.length}</h2>
    <p>{plan.direction==="front"?t("Definicja → pojęcie","Definition → term"):t("Pojęcie → definicja","Term → definition")}</p>
    <fieldset disabled={blocked}><legend>{t("Tryb nauki","Study mode")}</legend>
      {(Object.keys(labels) as BatchMode[]).map(value=><label key={value}>
        <input type="radio" name="set-batch-mode" value={value} checked={mode===value}
          disabled={archived&&value!=="browse"} onChange={()=>{setMode(value);setPart(0);setMessage("");}}/> {labels[value]}
      </label>)}
    </fieldset>
    {archived&&<p>{t("Powtórki FSRS i lekcja wymagają zestawu poza archiwum.","FSRS and lessons require an active set.")}</p>}
    <label>{t("Partia","Batch")} <select value={selectedPart} disabled={blocked} onChange={event=>setPart(Number(event.target.value))}>
      {options.map((items,index)=><option key={index} value={index}>{index+1} / {options.length} · {items.length} {t("fiszek","cards")} · {statuses[plan.states[mode+":"+index]??"selected"]}</option>)}
    </select></label>
    {mode==="review"&&(review.isError?<p role="alert">{t("Nie można sprawdzić partii. Sprawdź dostępność fiszek.","Could not check this batch. Check card availability.")}
      <button onClick={()=>void review.refetch()}>{t("Ponów","Retry")}</button></p>:
      <p role="status">{t("W partii","In this batch")}: {ids.length} · {t("Dostępne teraz w FSRS","Available now in FSRS")}: {review.data?.available_now??"…"}</p>)}
    {mode==="lesson"&&<p>{t("Wybrane fiszki wyznaczają zakres. Liczba pytań zależy od czasu i planu lekcji.","The selection defines the scope. The time limit and lesson plan determine the number of questions.")}</p>}
    {message&&<p role="alert">{message}</p>}
    <div className="form-actions"><button className="primary" disabled={busy||offline||!ids.length||
      (mode==="review"&&(!review.data||review.isFetching||review.isError))} onClick={()=>void open()}>
      {command.uncertain?t("Sprawdź i ponów","Check and retry"):labels[mode]}</button>
      <button disabled={busy} onClick={onClose}>{t("Zamknij podgląd","Close preview")}</button></div>
  </section>;
}
