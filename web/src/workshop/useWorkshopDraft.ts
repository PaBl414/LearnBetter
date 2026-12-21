import { randomUUID } from "../uuid";
import { useEffect,useRef,useState } from "react";
import { api,canRetryCommand,envelope,HttpError,sessionInvalidated,type Settings } from "../api";
import { same,mergeDraft,History,type Draft,type DraftState,type MergePreference } from "./workshopDraft";
type Pending={value:DraftState;command:ReturnType<typeof envelope>};
export function useWorkshopDraft(initial:Draft,settings:Settings,offline:boolean){
  const [current,setCurrent]=useState<DraftState>({title:initial.title,payload:initial.payload});
  const [revision,setRevision]=useState(initial.revision);
  const [status,setStatus]=useState<"saved"|"dirty"|"saving"|"error"|"conflict"|"deleted">("saved");
  const [remote,setRemote]=useState<Draft>();
  const [error,setError]=useState<unknown>();
  const base=useRef(current),latest=useRef(current),rev=useRef(initial.revision),pending=useRef<Pending|undefined>(undefined);
  const flight=useRef<Promise<number>|undefined>(undefined),mounted=useRef(true),first=useRef(0);
  const stopped=useRef(false),composing=useRef(false),history=useRef(new History());
  const path="workshops/"+initial.id;
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;history.current.clear();};},[]);
  const dirty=!same(current,base.current)||!!pending.current;
  function edit(value:DraftState,group="",record=true){
    if(record)history.current.record(latest.current,value,group);
    latest.current=value;setCurrent(value);
    if(!first.current)first.current=Date.now();
    if(!stopped.current)setStatus("dirty");
  }
  async function flush():Promise<number>{
    if(!mounted.current)throw new Error("Workshop closed");
    if(flight.current){await flight.current;return flush();}
    if(stopped.current||offline||sessionInvalidated)throw new Error("Workshop not ready");
    if(!pending.current&&same(latest.current,base.current))return rev.current;
    const task=pending.current??{value:latest.current,command:envelope(settings,rev.current)};
    pending.current=task;setStatus("saving");setError(undefined);
    const operation=(async()=>{
      try{
        const result=await api<{revision:number}>(path+"/save",{...task.command,...task.value});
        if(!mounted.current)return result.revision;
        base.current=task.value;rev.current=result.revision;setRevision(result.revision);
        pending.current=undefined;first.current=same(latest.current,task.value)?0:Date.now();
        setStatus(first.current?"dirty":"saved");
        return result.revision;
      }catch(e){
        if(!mounted.current)throw e;
        setError(e);
        if(e instanceof HttpError&&(e.status===409||e.status===404)){
          stopped.current=true;pending.current=undefined;
          try{setRemote(await api<Draft>(path));setStatus("conflict");}
          catch(fetchError){if(fetchError instanceof HttpError&&fetchError.status===404)setStatus("deleted");else{stopped.current=false;setStatus("error");}}
        }else{if(!canRetryCommand(e))pending.current=undefined;setStatus("error");}
        throw e;
      }
    })();
    flight.current=operation;
    try{await operation;}finally{flight.current=undefined;}
    if(mounted.current&&!same(latest.current,base.current))return flush();
    return rev.current;
  }
  useEffect(()=>{
    if(!dirty||offline||status==="conflict"||status==="deleted"||status==="error"||status==="saving")return;
    const wait=Math.max(0,Math.min(800,5000-(Date.now()-(first.current||Date.now()))));
    const timer=window.setTimeout(()=>{if(!composing.current)void flush().catch(()=>{});else setStatus("dirty");},wait);
    return()=>clearTimeout(timer);
  },[current,dirty,offline,status]);
  function endComposition(){composing.current=false;if(dirty&&!stopped.current)void flush().catch(()=>{});}
  function accept(value:DraftState){
    if(!remote)return;
    const baseIds=new Set(base.current.payload.items.map(i=>i.draft_item_id));
    base.current={title:remote.title,payload:remote.payload};rev.current=remote.revision;setRevision(remote.revision);
    stopped.current=false;pending.current=undefined;setRemote(undefined);history.current.clear();
    const remoteIds=new Set(remote.payload.items.map(i=>i.draft_item_id));
    // The conflict merge is explicitly accepted; restoring a removed row gets a new identity.
    const remap=new Map<string,string>();
    for(const row of value.payload.items)if(baseIds.has(row.draft_item_id)&&!remoteIds.has(row.draft_item_id))remap.set(row.draft_item_id,randomUUID());
    const restored={...value,payload:{...value.payload,items:value.payload.items.map(i=>remap.has(i.draft_item_id)?{...i,draft_item_id:remap.get(i.draft_item_id)!,resolution:null}:i),active_item_id:remap.get(value.payload.active_item_id??"")??value.payload.active_item_id}};
    edit(restored,"",false);
  }
  return {current,revision,status,error,dirty,edit,flush,remote,base:base.current,accept,
    merge:(prefer:MergePreference)=>remote?mergeDraft(base.current,current,remote,prefer):undefined,
    undo:()=>edit(history.current.back(latest.current),"",false),redo:()=>edit(history.current.forward(latest.current),"",false),
    canUndo:history.current.undo.length>0,canRedo:history.current.redo.length>0,
    startComposition:()=>{composing.current=true;},endComposition};
}

