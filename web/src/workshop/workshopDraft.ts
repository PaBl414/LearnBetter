import { randomUUID } from "../uuid";
export type Reference = {document_id:string;fragment_id:string;document_revision:number;source_revision:number;start:number;end:number;digest:string};
export type Options = {aliases?:string[];distractors?:string[];hint?:string;explanation?:string;media?:Record<string,unknown>;assessment?:Record<string,any>};
export type Fields = "front"|"back"|"front_language"|"back_language"|"hint"|"explanation"|"aliases"|"distractors"|"assessment";
export type Resolution = {action:"add"|"skip"|"attach_only"|"update";match_id:string;match_revision:number|null;fingerprint:string;fields:Fields[];rules:"keep"|"replace"|null};
export type Item = {draft_item_id:string;front:string;back:string;front_language:"pl"|"en"|null;back_language:"pl"|"en"|null;options:Options;references:Reference[];decision:"pending"|"include"|"skip";resolution:Resolution|null};
export type Target = {kind:"new";title:string}|{kind:"existing";set_id:string;revision:number};
export type Payload = {v:1;target:Target;sources:{id:string;text:string}[];items:Item[];active_item_id:string|null};
export type Draft = {id:string;title:string;revision:number;updated_at:string;payload:Payload};
export type DraftState = {title:string;payload:Payload};
export type Incoming = {text:string;reference?:Reference;returnTo?:string;title?:string;warning?:boolean};
let inbox:Incoming|undefined;
export function putIncoming(value:Incoming){inbox=value;}
export function peekIncoming(){return inbox;}
export function clearIncoming(){inbox=undefined;}
if(typeof window!=="undefined")window.addEventListener("lernbetter-session-changed",clearIncoming);
export const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
export const newItem=(front="",back="",references:Reference[]=[]):Item=>({
  draft_item_id:randomUUID(),front,back,front_language:null,back_language:null,options:{},references,decision:"pending",resolution:null
});
export const newPayload=(title="Notatki"):Payload=>({v:1,target:{kind:"new",title},sources:[],items:[],active_item_id:null});
export const codePointOffset=(text:string,offset:number)=>Array.from(text.slice(0,offset)).length;
type Delta={old:Partial<DraftState>;next:Partial<DraftState>;items:{id:string;old?:Item;next?:Item}[];oldOrder:string[];nextOrder:string[];group:string;time:number};
function delta(old:DraftState,next:DraftState,group:string,time:number):Delta{
  const a=new Map(old.payload.items.map(i=>[i.draft_item_id,i])),b=new Map(next.payload.items.map(i=>[i.draft_item_id,i]));
  const items=Array.from(new Set([...a.keys(),...b.keys()])).filter(id=>!same(a.get(id),b.get(id))).map(id=>({id,old:a.get(id),next:b.get(id)}));
  const {items:_ai,...ap}=old.payload,{items:_bi,...bp}=next.payload;
  // Only store non-item payload when it changes, and only the affected item records.
  return {old:{...(old.title!==next.title?{title:old.title}:{}),...(!same(ap,bp)?{payload:{...ap,items:[]}}:{})},
    next:{...(old.title!==next.title?{title:next.title}:{}),...(!same(ap,bp)?{payload:{...bp,items:[]}}:{})},
    items,oldOrder:[...a.keys()],nextOrder:[...b.keys()],group,time};
}
function apply(state:DraftState,d:Delta,forward:boolean):DraftState{
  const patch=forward?d.next:d.old, map=new Map(state.payload.items.map(i=>[i.draft_item_id,i]));
  for(const item of d.items){const row=forward?item.next:item.old;if(row)map.set(item.id,row);else map.delete(item.id);}
  return {...state,...patch,payload:{...state.payload,...patch.payload,items:(forward?d.nextOrder:d.oldOrder).map(id=>map.get(id)!).filter(Boolean)}};
}
export class History{
  undo:Delta[]=[];redo:Delta[]=[];
  record(old:DraftState,next:DraftState,group="",time=Date.now()){
    if(same(old,next))return;
    if(group&&this.undo.at(-1)?.group===group&&time-this.undo.at(-1)!.time<600){
      const last=this.undo.pop()!;old=apply(old,last,false);
    }
    this.undo.push(delta(old,next,group,time));this.redo=[];
    while(this.undo.length>30||new TextEncoder().encode(JSON.stringify(this.undo)).length>2*1024*1024)this.undo.shift();
  }
  back(state:DraftState){const d=this.undo.pop();if(!d)return state;this.redo.push(d);return apply(state,d,false);}
  forward(state:DraftState){const d=this.redo.pop();if(!d)return state;this.undo.push(d);return apply(state,d,true);}
  clear(){this.undo=[];this.redo=[];}
}
export type MergeConflict={path:string;mine:unknown;remote:unknown};
export type MergePreference="mine"|"remote"|Record<string,"mine"|"remote">;
export function mergeDraft(base:DraftState,mine:DraftState,remote:DraftState,prefer:MergePreference="mine"){
  const conflicts:MergeConflict[]=[];
  function pick<T>(path:string,a:T,b:T,c:T):T{
    if(same(b,c)||same(a,c))return b;if(same(a,b))return c;
    conflicts.push({path,mine:b,remote:c});return (typeof prefer==="string"?prefer:prefer[path]??"mine")==="mine"?b:c;
  }
  const bm=new Map(base.payload.items.map(i=>[i.draft_item_id,i])),mm=new Map(mine.payload.items.map(i=>[i.draft_item_id,i])),rm=new Map(remote.payload.items.map(i=>[i.draft_item_id,i]));
  const result=new Map<string,Item>();
  for(const id of new Set([...bm.keys(),...mm.keys(),...rm.keys()])){
    const a=bm.get(id),b=mm.get(id),c=rm.get(id);
    if(!a||!b||!c){const item=pick(id,a,b,c);if(item)result.set(id,item);continue;}
    const item={...b};
    for(const key of ["front","back","front_language","back_language","options","references","decision","resolution"] as const){
      // TS cannot express correlated union writes; each key retains its declared type.
      Object.assign(item,{[key]:pick(id+"."+key,a[key],b[key],c[key])});
    }
    if(!same(item,b)||!same(item,c))item.resolution=null;
    result.set(id,item);
  }
  const order=(x:DraftState)=>x.payload.items.map(i=>i.draft_item_id).filter(id=>bm.has(id)&&result.has(id));
  const ids=[...new Set([...pick("order",order(base),order(mine),order(remote)),...mm.keys(),...rm.keys()])].filter(id=>result.has(id));
  const target=pick("target",base.payload.target,mine.payload.target,remote.payload.target);
  const items=ids.map(id=>result.get(id)!);
  if(!same(target,mine.payload.target)||!same(target,remote.payload.target))items.forEach((item,index)=>items[index]={...item,resolution:null});
  const merged:DraftState={title:pick("title",base.title,mine.title,remote.title),payload:{v:1,target,items,
    sources:pick("sources",base.payload.sources,mine.payload.sources,remote.payload.sources),
    active_item_id:ids.includes(mine.payload.active_item_id??"")?mine.payload.active_item_id:ids[0]??null}};
  return {merged,conflicts};
}

