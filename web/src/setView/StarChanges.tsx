import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, canRetryCommand, envelope, type Settings } from "../api";
import type { Translate } from "../i18n";
import { batches } from "./setStudy";
import { useUnsavedChanges } from "../unsavedChanges";

type Packet = ReturnType<typeof envelope> & {cards:string[];expected:boolean[];starred:boolean};
type Job = {packets:Packet[];index:number;total:number;applied:number;undo:boolean};
export type StarRequest = {ids:string[];starred:boolean};

export function StarChanges({ request, path, revision, settings, offline, t, onClose, onChanged }: {
  request: StarRequest;path:string;revision:number;settings:Settings;offline:boolean;t:Translate;
  onClose:()=>void;onChanged:()=>void;
}) {
  const [job,setJob]=useState<Job>();
  const [confirmed,setConfirmed]=useState<string[]>([]);
  const [phase,setPhase]=useState<"preview"|"ready"|"saving"|"retry"|"conflict"|"complete"|"error">("preview");
  const [skipped,setSkipped]=useState(0);
  const [previewUndo,setPreviewUndo]=useState(false);
  const client=useQueryClient();
  const requestLock=useRef(false);
  const heading=useRef<HTMLHeadingElement>(null);
  useUnsavedChanges(phase==="saving"||phase==="retry",t("Wynik zapisu gwiazdek czeka na potwierdzenie. Opuścić zestaw?",
    "The star save still needs confirmation. Leave the set?"));

  async function prepare(ids:string[], undo:boolean, signal?:AbortSignal){
    setPhase("preview");setPreviewUndo(undo);
    try{
      const desired=undo?!request.starred:request.starred;
      const changes:string[]=[];
      let ignored=0;
      for(const chunk of batches(ids,100)){
        const reply=await api<{revision:number;states:Record<string,boolean>}>(path+"/star-states",
          {revision,ids:chunk},undefined,signal);
        if(reply.revision!==revision)throw new Error("Revision changed");
        for(const id of chunk){
          const current=reply.states[id];
          if(current===!desired)changes.push(id);
          else if(undo||current===undefined)ignored++;
        }
      }
      if(signal?.aborted)return;
      if(!undo&&ignored)throw new Error("Some selected cards are unavailable");
      setSkipped(ignored);
      setJob({packets:batches(changes,100).map(cards=>({...envelope(settings,revision),cards,
        expected:cards.map(()=>!desired),starred:desired})),index:0,total:changes.length,applied:0,undo});
      setPhase("ready");
    }catch{if(!signal?.aborted)setPhase("error");}
  }

  useEffect(()=>{
    const abort=new AbortController();
    heading.current?.focus();
    void prepare(request.ids,false,abort.signal);
    return ()=>abort.abort();
  },[request]);

  async function save(){
    if(!job||requestLock.current||offline)return;
    requestLock.current=true;
    setPhase("saving");
    let current=job;
    try{
      for(let index=current.index;index<current.packets.length;index++){
        const packet=current.packets[index];
        const result=await api<{changed:string[]}>(path+"/stars",packet);
        setConfirmed(previous=>current.undo?previous.filter(id=>!result.changed.includes(id)):
          [...new Set([...previous,...result.changed])]);
        current={...current,index:index+1,applied:current.applied+result.changed.length};
        setJob(current);
      }
      setPhase("complete");
    }catch(error){setPhase(canRetryCommand(error)?"retry":"conflict");}
    finally{
      requestLock.current=false;
      if(current.applied>0){
        onChanged();
        void client.invalidateQueries({queryKey:["library"]});
      }
    }
  }

  function recheck(){
    const remaining=job?.packets.slice(job.index).flatMap(packet=>packet.cards);
    void prepare(previewUndo?confirmed:remaining??request.ids,previewUndo);
  }
  const undo=previewUndo;
  return <section className="panel set-star-changes" aria-labelledby="set-stars-title">
    <h2 id="set-stars-title" ref={heading} tabIndex={-1}>{undo?t("Cofnij zgodne zmiany gwiazdek","Undo matching star changes"):
      request.starred?t("Dodaj gwiazdki","Add stars"):t("Usuń gwiazdki","Remove stars")}</h2>
    {phase==="preview"&&<p role="status">{t("Sprawdzam aktualny stan gwiazdek…","Checking current stars…")}</p>}
    {job&&phase==="ready"&&<p role="status">{t("Fiszki do zmiany","Cards to change")}: {job.total}</p>}
    {skipped>0&&<p>{t("Pominięte fiszki ze zmienionym stanem lub niedostępne","Skipped changed or unavailable cards")}: {skipped}</p>}
    {job&&["saving","retry","conflict","complete"].includes(phase)&&<p role="status">
      {undo?t("Cofnięto","Undone"):t("Zapisano","Saved")} {job.applied} {t("z","of")} {job.total} {t("zmian","changes")}
    </p>}
    {phase==="retry"&&<p role="alert">{t("Brak potwierdzenia ostatniego zapisu. Sprawdź wynik przez ponowienie tej samej paczki.","The last save was not confirmed. Retry the same batch to check its outcome.")}</p>}
    {phase==="conflict"&&<p role="alert">{t("Stan się zmienił. Kolejne paczki wstrzymano.","The state changed. The remaining batches were paused.")}</p>}
    {phase==="error"&&<p role="alert">{t("Nie udało się sprawdzić stanu gwiazdek.","Could not check the current stars.")}</p>}
    <div className="form-actions">
      {phase==="ready"&&!!job?.total&&<button className="primary" disabled={offline} onClick={()=>void save()}>{undo?t("Potwierdź cofnięcie","Confirm undo"):t("Zapisz gwiazdki","Save stars")}</button>}
      {phase==="retry"&&<button className="primary" disabled={offline} onClick={()=>void save()}>{t("Sprawdź i ponów","Check and retry")}</button>}
      {(phase==="conflict"||phase==="error")&&<button disabled={offline} onClick={recheck}>{t("Sprawdź pozostałe zmiany","Check remaining changes")}</button>}
      {confirmed.length>0&&phase!=="saving"&&phase!=="retry"&&phase!=="preview"&&!undo&&
        <button disabled={offline} onClick={()=>void prepare(confirmed,true)}>{t("Cofnij","Undo")}</button>}
      <button disabled={phase==="saving"||phase==="retry"} onClick={onClose}>{t("Zamknij","Close")}</button>
    </div>
  </section>;
}
