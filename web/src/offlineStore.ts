import { randomUUID } from "./uuid";
import { acknowledgeBatch } from "./offlineSync";
import { api, envelope, sessionFetch, type Settings } from "./api";
import { vaultContext, vaultPacks, vaultRemove, vaultWrite } from "./offlineVault";
import type { Card } from "./cardMedia";
import type { BlockMode } from "./blockModes";
import type { GameState } from "./games";
import { review, type LocalQuestion, type Memory, type Scheduler } from "./offlineRules";

type OfflineCard = Card & { knowledge_revision:number; revision:number };
type EventInput = {kind:"answer";question:string;answer:unknown} | {kind:"rating";card:string;rating:number;answer_side?:"front"|"back"}
  | {kind:"draft";card:string;draft:{front:string;back:string}} | {kind:"game";game:string;points:number;block_mode?:BlockMode;
      orbit_mode?:"training"};
export type SavedEvent = EventInput & {id:string;sequence:number;elapsed:number};
export type Outcome = {id:string;sequence:number;status:string;card?:string;correct?:boolean;
  draft?:{front:string;back:string};online_due?:string;offline_due?:string};
export type OrbitCheckpoint = {state:GameState;question:number;paceStartedAt?:number;nextPace?:GameState["pace"];queue:{index:number;retry:boolean}[]};
export type Pack = {id:string;material:string;title:string;kind:string;revision:number;generation:string;issued_at:number;
  owner?: string;
  vaultRevision?: number;
  reservation_ends:number;bytes:number;cards:OfflineCard[];paragraphs:{id:string;text:string}[];reserved:string[];
  scheduler:Scheduler;questions:Record<string,LocalQuestion>;memory:Record<string,{state_json:string}>;
  attachments:Record<string,number>; blobs:Record<string,Blob>; events:SavedEvent[]; outcomes:Outcome[];
  gameResults?: Record<string, GameState>;
  orbitTraining?: OrbitCheckpoint;
  gameDisplay?: { hideTime: boolean; reduceMotion: boolean };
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

export const privateOffline = () => location.protocol === "http:";
export const packs=()=>privateOffline() ? vaultPacks() : transaction<Pack[]>("readonly",(store,done)=>{
  const request=store.getAll();request.onsuccess=()=>done(request.result);
});
const syncing = new Set<string>();
async function exclusivePack<T>(id:string,action:()=>Promise<T>):Promise<T> {
  if(!navigator.locks) return action();
  return navigator.locks.request("lernbetter-pack-"+id,{ifAvailable:true},lock=>{
    if(!lock) throw Error("Pakiet jest używany w innej karcie. Spróbuj ponownie.");
    return action();
  });
}
export const removePack=(pack:Pack)=>exclusivePack(pack.id,async()=>{
  if(syncing.has(pack.id)) throw Error("Trwa synchronizacja.");
  if(privateOffline()) return vaultRemove(pack.id,pack.vaultRevision);
  return transaction<void>("readwrite",(store,done,fail)=>{
    const req=store.get(pack.id);
    req.onsuccess=()=>{
      const current=req.result as Pack|undefined;
      if(!current || JSON.stringify({...current,blobs:{}})!==JSON.stringify({...pack,blobs:{}})) {
        fail(Error("Pakiet się zmienił. Odśwież i potwierdź ponownie."));return;
      }
      store.delete(pack.id);done();
    };
  });
});
export async function checkPack(pack:Pack) {
  const missing=Object.entries(pack.attachments).filter(([id,size])=>pack.blobs[id]?.size!==size).length;
  const shell=await new Promise<{version:string;complete:boolean}>(resolve=>{
    const worker=navigator.serviceWorker?.controller;
    if(!worker){resolve({version:"",complete:false});return;}
    const channel=new MessageChannel();
    const timer=setTimeout(()=>{channel.port1.close();resolve({version:"",complete:false});},3000);
    channel.port1.onmessage=event=>{clearTimeout(timer);channel.port1.close();resolve(event.data);};
    worker.postMessage("integrity",[channel.port2]);
  });
  return {missing,shell,expired: Math.max(Date.now()/1000,pack.issued_at+pack.elapsed)>=pack.reservation_ends};
}
function change(id:string, update:(pack:Pack)=>void) {
  if (privateOffline()) {
    const owner = vaultContext()?.account;
    if (!owner) return Promise.reject(Error("Odblokuj magazyn offline."));
    return vaultWrite({ id, owner } as Pack, update);
  }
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
  const headers = offlineHeaders(settings.session_context ? settings.installation_id : undefined);
  const existing=(await packs()).filter(item=>item.material===material);
  if(existing.some(item=>item.events.length || item.outcomes.some(row=>row.status==="conflict"))) {
    throw new Error("Najpierw uzgodnij lokalne próby i konflikty tego materiału.");
  }
  await prepareShell();
  const {id}=await api<{id:string}>("offline",{...envelope(settings),material},headers);
  const pack=await api<Pack>("offline/"+id,undefined,headers);
  const blobs:Record<string,Blob>={};
  for(const [key,bytes] of Object.entries(pack.attachments)) {
    const response=await sessionFetch("offline/"+id+"/media/"+key,{cache:"no-store",headers});
    if(!response.ok) throw new Error("Pobieranie pliku z pakietu nie powiodło się.");
    const blob=await response.blob();
    const hash=await crypto.subtle.digest("SHA-256",await blob.arrayBuffer());
    const actual=Array.from(new Uint8Array(hash),value=>value.toString(16).padStart(2,"0")).join("");
    if(blob.size!==bytes||actual!==key) throw new Error("Niekompletny plik w pakiecie.");
    blobs[key]=blob;
  }
  pack.gameDisplay = { hideTime: settings.local.hide_time ?? settings.global.hide_time,
    reduceMotion: settings.local.reduce_motion ?? settings.global.reduce_motion };
  Object.assign(pack,{blobs,events:[],outcomes:[],sequence:0,elapsed:0,synced:null,
    localMemory:Object.fromEntries(Object.entries(pack.memory).map(([id,row])=>[id,JSON.parse(row.state_json)]))});
  if (settings.session_context) {
    pack.owner = settings.installation_id;
    await vaultWrite(pack);
  } else await transaction<void>("readwrite",(store,done)=>{store.put(pack);done();});
  return pack;
}

function offlineHeaders(owner: string | undefined) {
  if (!owner) return undefined;
  const context = vaultContext();
  if (context?.account !== owner) throw Error("Zaloguj się na konto pakietu i odblokuj jego magazyn.");
  return { "X-LernBetter-Offline-Device": context.device };
}

async function syncHeaders(pack: Pack) {
  if (!pack.owner) return undefined;
  const settings = await api<Settings>("preferences");
  if (settings.installation_id !== pack.owner) throw Error("Zaloguj się na konto, które pobrało pakiet.");
  return offlineHeaders(pack.owner);
}

export function addEvent(id:string,input:EventInput,elapsed:number,gameResult?:GameState) {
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
    if (input.kind === "game" && gameResult) {
      pack.gameResults ??= {};
      const variant = input.block_mode ?? input.orbit_mode;
      pack.gameResults[variant ? input.game + "/" + variant : input.game] = gameResult;
      if (input.orbit_mode === "training") delete pack.orbitTraining;
    }
  });
}

export function saveOrbitTraining(id: string, checkpoint: OrbitCheckpoint) {
  return change(id, pack => { pack.orbitTraining = checkpoint; });
}

export async function syncPack(pack:Pack, approve:(message:string)=>boolean, progress?:(done:number,total:number)=>void) {
  return exclusivePack(pack.id,async()=>{
  if(syncing.has(pack.id)) throw Error("Synchronizacja już trwa.");
  syncing.add(pack.id);
  try {
  const context=vaultContext();
  const verify=()=>{if(pack.owner && vaultContext()!==context) throw Error("Konto offline zmieniło się.");};
  const path="offline/"+pack.id;
  const headers = await syncHeaders(pack);
  const hello=await api<{generation:string;revision:number|null;next:number;conflicts:Outcome[]}>(path+"/check",undefined,headers);
  if(hello.generation!==pack.generation) throw new Error("Baza została odtworzona. Lokalna kolejka została na urządzeniu.");
  if(hello.revision!==pack.revision&&!approve("Materiał zmienił się na serwerze. Zapisać próby jako historię bez nadpisywania nowszych danych?")) return pack;
  verify();
  const verifyPack=(latest:Pack)=>{if(latest.id!==pack.id||latest.owner!==pack.owner||latest.generation!==pack.generation) throw Error("Pakiet offline zmienił się.");};
  let current=await change(pack.id,latest=>{
    verifyPack(latest);
    const result=new Map([...latest.outcomes,...hello.conflicts].map(item=>[item.id,item]));
    latest.outcomes=[...result.values()];
  });
  let confirmed=0;
  progress?.(0,pack.events.length);
  for(let offset=0;offset<pack.events.length;offset+=20) {
    const events=pack.events.slice(offset,offset+20);
    const reply=await api<{items:Outcome[]}>(path+"/sync",{generation:pack.generation,events},headers);
    verify();
    const ack=acknowledgeBatch(events,[],events,reply.items);
    current=await change(pack.id,latest=>{
      verifyPack(latest);
      const merged=acknowledgeBatch(latest.events,latest.outcomes,events,reply.items);
      latest.events=merged.events;
      latest.outcomes=merged.outcomes;
      if(merged.confirmed) latest.synced=Date.now();
    });
    confirmed+=ack.confirmed;
    progress?.(confirmed,pack.events.length);
    if(!ack.complete) throw Error("Niepełna odpowiedź synchronizacji. Pozostałe próby zachowano.");
  }
  return current;
  } finally {syncing.delete(pack.id);}
  });
}

export async function resolveRating(pack:Pack,event:string,decision:"online"|"offline") {
  const result=await api<Outcome>("offline/"+pack.id+"/resolve/"+event,{decision},await syncHeaders(pack));
  return change(pack.id,current=>{current.outcomes=current.outcomes.map(row=>row.id===event?result:row);});
}
