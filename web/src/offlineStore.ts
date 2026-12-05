import { randomUUID } from "./uuid";
import { api, envelope, type Settings } from "./api";
import type { Card } from "./cardMedia";
import { review, type LocalQuestion, type Memory, type Scheduler } from "./offlineRules";

type OfflineCard = Card & { knowledge_revision:number; revision:number };
type EventInput = {kind:"answer";question:string;answer:unknown} | {kind:"rating";card:string;rating:number}
  | {kind:"draft";card:string;draft:{front:string;back:string}} | {kind:"game";game:string;points:number};
export type SavedEvent = EventInput & {id:string;sequence:number;elapsed:number};
export type Outcome = {id:string;sequence:number;status:string;card?:string;correct?:boolean;
  draft?:{front:string;back:string};online_due?:string;offline_due?:string};
export type Pack = {id:string;material:string;title:string;kind:string;revision:number;generation:string;issued_at:number;
  reservation_ends:number;bytes:number;cards:OfflineCard[];paragraphs:{id:string;text:string}[];reserved:string[];
  scheduler:Scheduler;questions:Record<string,LocalQuestion>;memory:Record<string,{state_json:string}>;
  attachments:Record<string,number>; blobs:Record<string,Blob>; events:SavedEvent[]; outcomes:Outcome[];
  sequence:number; elapsed:number; synced:number|null; localMemory:Record<string,Memory>};

function open():Promise<IDBDatabase> {
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open("lernbetter-study-downloads",1);
    request.onupgradeneeded=()=>request.result.createObjectStore("packs",{keyPath:"id"});
    request.onsuccess=()=>resolve(request.result);
    request.onerror=()=>reject(request.error);
  });
}

async function transaction<T>(mode:IDBTransactionMode, action:(store:IDBObjectStore,done:(value:T)=>void,fail:(reason:Error)=>void)=>void):Promise<T> {
  const db=await open();
  return new Promise((resolve,reject)=>{
    const tx=db.transaction("packs",mode);
    let value:T;
    let failure:Error|undefined;
    tx.oncomplete=()=>{db.close();resolve(value);};
    tx.onabort=()=>{db.close();reject(failure??tx.error);};
    const fail=(reason:Error)=>{failure=reason;tx.abort();};
    try {action(tx.objectStore("packs"),result=>{value=result;},fail);}
    catch(reason){fail(reason instanceof Error?reason:new Error(String(reason)));}
  });
}

export const packs=()=>transaction<Pack[]>("readonly",(store,done)=>{
  const request=store.getAll();request.onsuccess=()=>done(request.result);
});
export const removePack=(id:string)=>transaction<void>("readwrite",(store,done)=>{store.delete(id);done();});
function change(id:string, update:(pack:Pack)=>void) {
  return transaction<Pack>("readwrite",(store,done,fail)=>{
    const request=store.get(id);
    request.onsuccess=()=>{
      const pack=request.result as Pack|undefined;
      if(!pack){fail(new Error("Brak lokalnego pakietu."));return;}
      try {update(pack);store.put(pack);done(pack);}
      catch(reason){fail(reason instanceof Error?reason:new Error(String(reason)));}
    };
  });
}

async function prepareShell() {
  if(!("serviceWorker" in navigator)) throw new Error("Przeglądarka nie obsługuje aplikacji offline.");
  await navigator.serviceWorker.register("/offline-worker.js",{scope:"/"});
  const registration=await new Promise<ServiceWorkerRegistration>((resolve,reject)=>{
    const timer=setTimeout(()=>reject(new Error("Nie udało się uruchomić aplikacji offline.")),25000);
    void navigator.serviceWorker.ready.then(value=>{clearTimeout(timer);resolve(value);});
  });
  await new Promise<void>((resolve,reject)=>{
    const channel=new MessageChannel();
    const timer=setTimeout(()=>reject(new Error("Nie udało się przygotować aplikacji offline.")),25000);
    channel.port1.onmessage=event=>{clearTimeout(timer);channel.port1.close();if(event.data) resolve();else reject(new Error("Brak plików offline."));};
    registration.active?.postMessage("prepare",[channel.port2]);
  });
}

export async function download(settings:Settings,material:string) {
  const existing=(await packs()).filter(item=>item.material===material);
  if(existing.some(item=>item.events.length || item.outcomes.some(row=>row.status==="conflict"))) {
    throw new Error("Najpierw uzgodnij lokalne próby i konflikty tego materiału.");
  }
  await prepareShell();
  const {id}=await api<{id:string}>("offline",{...envelope(settings),material});
  const pack=await api<Pack>("offline/"+id);
  const blobs:Record<string,Blob>={};
  for(const [key,bytes] of Object.entries(pack.attachments)) {
    const response=await fetch("/api/v1/offline/"+id+"/media/"+key,{cache:"no-store"});
    if(!response.ok) throw new Error("Pobieranie pliku z pakietu nie powiodło się.");
    const blob=await response.blob();
    const hash=await crypto.subtle.digest("SHA-256",await blob.arrayBuffer());
    const actual=Array.from(new Uint8Array(hash),value=>value.toString(16).padStart(2,"0")).join("");
    if(blob.size!==bytes||actual!==key) throw new Error("Niekompletny plik w pakiecie.");
    blobs[key]=blob;
  }
  Object.assign(pack,{blobs,events:[],outcomes:[],sequence:0,elapsed:0,synced:null,
    localMemory:Object.fromEntries(Object.entries(pack.memory).map(([id,row])=>[id,JSON.parse(row.state_json)]))});
  await transaction<void>("readwrite",(store,done)=>{store.put(pack);done();});
  return pack;
}

export function addEvent(id:string,input:EventInput,elapsed:number) {
  return change(id,pack=>{
    const second=Math.max(pack.elapsed,Math.min(366*86400,Math.floor(elapsed)));
    if(input.kind==="rating") {
      const previous=pack.localMemory[input.card];
      if(!previous&&(!pack.reserved.includes(input.card)||pack.issued_at+second>=pack.reservation_ends))
        throw new Error("Brak nowej fiszki z rezerwacji na ten dzień.");
      pack.localMemory[input.card]=review(pack.scheduler,previous,input.rating,pack.issued_at+second);
    }
    pack.elapsed=second;
    pack.events.push({...input, id:randomUUID(), sequence:++pack.sequence, elapsed:second});
  });
}

export async function syncPack(pack:Pack, approve:(message:string)=>boolean) {
  const path="offline/"+pack.id;
  const hello=await api<{generation:string;revision:number|null;next:number;conflicts:Outcome[]}>(path+"/check");
  if(hello.generation!==pack.generation) throw new Error("Baza została odtworzona. Lokalna kolejka została na urządzeniu.");
  if(hello.revision!==pack.revision&&!approve("Materiał zmienił się na serwerze. Zapisać próby jako historię bez nadpisywania nowszych danych?")) return pack;
  const result=new Map([...pack.outcomes,...hello.conflicts].map(item=>[item.id,item]));
  for(let offset=0;offset<pack.events.length;offset+=20) {
    const events=pack.events.slice(offset,offset+20);
    const reply=await api<{items:Outcome[]}>(path+"/sync",{generation:pack.generation,events});
    for(const item of reply.items) result.set(item.id,item);
  }
  const sent=new Set(pack.events.map(row=>row.id));
  return change(pack.id,current=>{
    current.events=current.events.filter(row=>!sent.has(row.id));
    current.outcomes=[...result.values()];
    current.synced=Date.now();
  });
}

export async function resolveRating(pack:Pack,event:string,decision:"online"|"offline") {
  const result=await api<Outcome>("offline/"+pack.id+"/resolve/"+event,{decision});
  return change(pack.id,current=>{current.outcomes=current.outcomes.map(row=>row.id===event?result:row);});
}
