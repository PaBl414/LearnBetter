import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Material, type Settings } from "./api";
import { AudioClip, Picture, Rich } from "./cardMedia";
import { OfflineGame } from "./offlineGames";
import { grade, type LocalQuestion } from "./offlineRules";
import { addEvent, download, packs, removePack, resolveRating, syncPack, type Pack } from "./offlineStore";
import type { Translate } from "./i18n";

type Props = {t:Translate};
type Mode = "browse"|"review"|"learn"|"write"|"dictation"|"test"|"edit"|"pairs"|"orbit"|"blocks"|"gems";
const names:Record<Mode,[string,string]> = {
  browse:["Fiszki","Flashcards"], review:["Powtórki FSRS","FSRS reviews"], learn:["Ucz się","Learn"],
  write:["Pisanie","Writing"], dictation:["Dyktando","Dictation"], test:["Prywatny test","Private test"],
  edit:["Szkic zmian","Editing draft"],pairs:["Pary","Pairs"],orbit:["Orbity","Orbits"],blocks:["Klocki","Blocks"],gems:["Klejnoty","Gems"],
};
const games=["pairs","orbit","blocks","gems"] as const;
const megabytes=(bytes:number)=>(bytes/1024**2).toFixed(2)+" MiB";
const fault=(error:unknown)=>error instanceof Error?error.message:String(error);

function OfflineQuestion({question,source,submit,busy,t}:Props & {question:LocalQuestion;source:(id:string)=>string;
  submit:(answer:unknown)=>void;busy:boolean}) {
  const [answer,setAnswer]=useState("");
  return <section className="panel catalog-form">
    <Rich text={question.prompt} />
    {question.audio && <AudioClip clip={question.audio} source={source} />}
    {question.image && <Picture media={question.image} t={t} source={source} practice={question.type==="diagram"}
      select={question.type==="diagram"&&!busy?id=>submit([id]):undefined} />}
    {question.type==="diagram" ? question.image?.regions?.map((row,index)=><button key={row.id} disabled={busy} onClick={()=>submit([row.id])}>
      {t("Obszar","Region")} {index+1}</button>)
      : question.choices?.length ? question.choices.map(row=><button key={row.id} disabled={busy} onClick={()=>submit([row.id])}>
        {row.image?<img width={128} alt={t("Wariant obrazka","Image choice")} src={source(row.image)} />:row.label}</button>)
      : <form className="catalog-form" onSubmit={event=>{event.preventDefault();submit(answer);}}>
        <label>{t("Odpowiedź","Answer")}<input value={answer} maxLength={4000} onChange={event=>setAnswer(event.target.value)} required /></label>
        <button disabled={busy}>{t("Zapisz odpowiedź","Save answer")}</button>
      </form>}
  </section>;
}

function Reader({pack,update,t}:Props & {pack:Pack;update:(value:Pack)=>void}) {
  const [mode,setMode]=useState<Mode>("browse");
  const [index,setIndex]=useState(0);
  const [flip,setFlip]=useState(false);
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const [draft,setDraft]=useState<{front:string;back:string}|null>(null);
  const [testEnds,setTestEnds]=useState(0);
  const [countdown,setCountdown]=useState(0);
  const [score,setScore]=useState(0);
  const [minutes,setMinutes]=useState(10);
  const start=useRef(performance.now());
  const initial=useRef(Math.max(pack.elapsed,Math.min(366*86400,Math.floor(Date.now()/1000)-pack.issued_at)));
  const time=()=>initial.current+Math.max(0,Math.floor((performance.now()-start.current)/1000));
  const urls=useMemo(()=>Object.fromEntries(Object.entries(pack.blobs).map(([id,blob])=>[id,URL.createObjectURL(blob)])),[pack.id]);
  useEffect(()=>()=>Object.values(urls).forEach(url=>URL.revokeObjectURL(url)),[urls]);
  useEffect(()=>{
    if(!testEnds||mode!=="test") return;
    const timer=setInterval(()=>setCountdown(Math.max(0,Math.ceil((testEnds-performance.now())/1000))),250);
    return ()=>clearInterval(timer);
  },[mode,testEnds]);
  const source=(id:string)=>urls[id]??"";
  const at=pack.issued_at+time();
  const review=pack.cards.filter(card=>{
    const memory=pack.localMemory[card.id];
    return memory ? Date.parse(memory.due)/1000<=at : pack.reserved.includes(card.id)&&at<pack.reservation_ends&&Date.now()/1000<pack.reservation_ends;
  });
  const card=mode==="review"?review[index%Math.max(1,review.length)]:pack.cards[index%Math.max(1,pack.cards.length)];
  const pool=Object.entries(pack.questions).filter(([id])=>mode==="write" ? /^(written|formula|number):/.test(id)
    : mode==="dictation" ? id.startsWith("dictation:") : mode==="test" ? /^(written|choice|diagram|image-choice):/.test(id)
      : /^(choice|written|diagram|image-choice):/.test(id));
  const question=index<pool.length?pool[index]:null;
  async function save(input:Parameters<typeof addEvent>[1]) {
    setBusy(true);setError("");
    try {const value=await addEvent(pack.id,input,time()); update(value); return true;}
    catch(failure){setError(fault(failure));return false;}
    finally {setBusy(false);}
  }
  function choose(value:Mode) {setMode(value);setIndex(0);setFlip(false);setDraft(null);setMessage("");setTestEnds(0);setScore(0);}
  function move(amount:number) {setIndex(value=>Math.max(0,value+amount));setFlip(false);setDraft(null);}
  const pickedGame=games.find(game=>game===mode);
  if(pack.kind==="document") return <article className="panel">
    <h2>{pack.title}</h2>{pack.paragraphs.map(item=><Rich key={item.id} text={item.text} />)}
  </article>;
  return <>
    <label>{t("Tryb pracy","Study mode")}<select value={mode} onChange={event=>choose(event.target.value as Mode)}>
      {Object.entries(names).map(([key,title])=><option key={key} value={key}>{t(title[0],title[1])}</option>)}
    </select></label>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {pickedGame && <OfflineGame key={pickedGame} pack={pack} mode={pickedGame} t={t}
      finish={async points=>{await save({kind:"game",game:pickedGame,points});}} />}
    {(mode==="browse"||mode==="review")&&card && <section className="panel catalog-form">
      <button className="flashcard" data-side={flip ? "back" : "front"} onClick={()=>setFlip(!flip)}>
        <span aria-live="polite"><span className="card-face" key={card.id + flip}><Rich text={flip?card.back:card.front} /></span></span>
      </button>
      {(() => {const media=card.options?.media?.[flip?"back":"front"];return media&&<>
        {media.image&&source(media.image)&&<Picture media={media} t={t} source={source} />}
        {media.audio&&source(media.audio.digest)&&<AudioClip clip={media.audio} source={source} />}
      </>;})()}
      {mode==="review"&&flip&&<div className="form-actions">
        {[t("Powtórz","Again"),t("Trudne","Hard"),t("Dobrze","Good"),t("Łatwe","Easy")].map((label,index)=>
          <button key={label} disabled={busy} onClick={()=>void save({kind:"rating",card:card.id,rating:index+1})
            .then(ok=>{if(ok)setFlip(false);})}>{label}</button>)}
      </div>}
      {mode==="browse"&&<div className="form-actions"><button onClick={()=>move(-1)} disabled={index<=0}>{t("Poprzednia","Previous")}</button>
        <button onClick={()=>move(1)} disabled={index>=pack.cards.length-1}>{t("Następna","Next")}</button></div>}
    </section>}
    {mode==="review"&&!card&&<p>{t("Brak powtórek i nowych kart z rezerwacji.","No due reviews or reserved new cards.")}</p>}
    {mode==="test"&&!testEnds&&<section className="panel catalog-form">
      <label>{t("Czas w minutach","Minutes")}<input type="number" min={1} max={120} value={minutes} onChange={event=>setMinutes(Number(event.target.value))} /></label>
      <button disabled={!pool.length||minutes<1||minutes>120} onClick={()=>{setCountdown(minutes*60);setTestEnds(performance.now()+minutes*60000);}}>{t("Rozpocznij test","Start test")}</button>
    </section>}
    {mode==="test"&&!!testEnds&&<p role="status">{countdown}s · {index}/{pool.length}</p>}
    {(["learn","write","dictation"].includes(mode)||mode==="test"&&testEnds>0&&countdown>0)&&question&&
      <OfflineQuestion key={question[0]} question={question[1]} source={source} busy={busy} t={t} submit={answer=>{
        const evaluated=grade(question[1],answer);
        void save({kind:"answer",question:question[0],answer}).then(ok=>{
          if(!ok)return;
          setScore(value=>value+Number(evaluated.correct));
          if(mode!=="test") setMessage(evaluated.pending?t("Do samooceny","Needs self-review"):evaluated.correct?
            t("Poprawna odpowiedź","Correct answer"):t("Oczekiwana odpowiedź","Expected answer")+" · "+question[1].model);
          move(1);
        });
      }} />}
    {((mode==="test"&&testEnds>0&&(countdown===0||!question))||["learn","write","dictation"].includes(mode)&&!question)&&
      <p role="status">{pool.length?t("Wynik","Score")+" · "+score+"/"+pool.length:t("Brak pytań dla tego trybu.","There are no questions for this mode.")}</p>}
    {mode==="edit"&&card&&<form className="panel catalog-form" onSubmit={event=>{
      event.preventDefault();const value=draft??{front:card.front,back:card.back};
      void save({kind:"draft",card:card.id,draft:value}).then(ok=>{if(ok)setMessage(t("Szkic zapisany","Draft saved"));});
    }}>
      <label>{t("Karta","Card")}<select value={card.id} onChange={event=>{setIndex(pack.cards.findIndex(item=>item.id===event.target.value));setDraft(null);}}>
        {pack.cards.map(item=><option key={item.id} value={item.id}>{item.front.slice(0,70)}</option>)}</select></label>
      <label>{t("Przód","Front")}<textarea value={draft?.front??card.front} maxLength={4000}
        onChange={event=>setDraft({front:event.target.value,back:draft?.back??card.back})} /></label>
      <label>{t("Tył","Back")}<textarea value={draft?.back??card.back} maxLength={4000}
        onChange={event=>setDraft({front:draft?.front??card.front,back:event.target.value})} /></label>
      <button disabled={busy}>{t("Zapisz szkic","Save draft")}</button>
    </form>}
  </>;
}

export function OfflinePage({t}:Props) {
  const [items,setItems]=useState<Pack[]>([]);
  const [online,setOnline]=useState<{sets:Material[];settings:Settings}|null>(null);
  const [selected,setSelected]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const pack=items.find(item=>item.id===selected);
  const update=(value:Pack)=>setItems(current=>[...current.filter(item=>item.id!==value.id),value]);
  useEffect(()=>{
    void packs().then(setItems).catch(reason=>setError(fault(reason)));
    const check=async()=>{
      if(!navigator.onLine){setOnline(null);return;}
      try {
        // A failed login must not reload the offline shell.
        const response=await fetch("/api/v1/preferences",{signal:AbortSignal.timeout(3500)});
        if(!response.ok){setOnline(null);return;}
        const settings=await response.json() as Settings;
        const sets=settings.role==="edit"?await api<Material[]>("library"):[];
        setOnline({settings,sets});
      }catch{setOnline(null);}
    };
    void check();
    window.addEventListener("online",check);
    window.addEventListener("offline",check);
    const timer=setInterval(check,12000);
    return ()=>{clearInterval(timer);window.removeEventListener("online",check);window.removeEventListener("offline",check);};
  },[]);
  async function run(action:()=>Promise<void>) {
    if(busy)return;
    setBusy(true);setError("");
    try{await action();}catch(reason){setError(fault(reason));}finally{setBusy(false);}
  }
  return <main className="room-guest">
    <h1 id="page-title" tabIndex={-1}>{t("Nauka offline","Offline study")}</h1>
    <Link to="/">{t("LernBetter w LAN","LernBetter on the LAN")}</Link>
    {error&&<p role="alert">{error}</p>}
    {online?.settings.role==="edit"&&<form className="panel catalog-form" onSubmit={event=>{
      event.preventDefault();
      const id=String(new FormData(event.currentTarget).get("material"));
      void run(async()=>{const result=await download(online.settings,id);update(result);setSelected(result.id);});
    }}>
      <p>{t("Używaj zaufanego urządzenia. Przeglądarka może usunąć pobrane dane. Cofnięcie dostępu nie usuwa odłączonej kopii.",
        "Use a trusted device. The browser can delete downloads. Revoking access does not erase disconnected copies.")}</p>
      <label>{t("Materiał","Material")}<select name="material" required defaultValue=""><option value="">{t("Wybierz","Choose")}</option>
        {online.sets.filter(item=>item.kind==="set"||item.kind==="document").map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
      <button className="primary" disabled={busy}>{t("Pobierz na urządzenie","Download to device")}</button>
    </form>}
    <section className="panel catalog-form"><h2>{t("Pobrane","Downloads")}</h2><ul>{items.map(item=><li key={item.id}>
      <button onClick={()=>setSelected(item.id)}>{item.title}</button> · {megabytes(item.bytes)} · {t("Kompletny","Complete")}
      {" · "+(item.synced?new Date(item.synced).toLocaleString():t("Bez synchronizacji","Not synchronized"))}
      {" · "+item.events.length+" "+t("w kolejce","queued")}
    </li>)}</ul></section>
    {pack&&<>
      <div className="form-actions">
        <button disabled={busy||online?.settings.role!=="edit"} onClick={()=>void run(async()=>{update(await syncPack(pack,message=>window.confirm(message)));})}>{t("Synchronizuj","Sync")}</button>
        <button disabled={busy} onClick={()=>{if(window.confirm(t("Usunąć lokalną kopię wraz z oczekującymi próbami?","Delete the local copy and pending work?")))
          void run(async()=>{await removePack(pack.id);setItems(value=>value.filter(item=>item.id!==pack.id));setSelected("");});}}>{t("Usuń z urządzenia","Remove from device")}</button>
      </div>
      {pack.outcomes.filter(item=>item.status==="conflict"||item.status==="changed"||item.status==="draft").map(item=><section className="panel" key={item.id}>
        <p>{item.status==="conflict"?t("Konflikt powtórki FSRS","FSRS rating conflict"):item.status==="draft"?t("Szkic zsynchronizowany","Draft synchronized"):t("Zachowano bez nadpisania nowszych danych","Saved without overwriting newer data")}</p>
        {item.draft&&<p>{item.draft.front} · {item.draft.back}</p>}
        {item.status==="conflict"&&<>
          <p>{item.online_due} · {item.offline_due}</p>
          {(["online","offline"] as const).map(choice=><button key={choice} disabled={busy||!online}
            onClick={()=>void run(async()=>update(await resolveRating(pack,item.id,choice)))}>{choice==="online"?
              t("Zachowaj ocenę z serwera","Keep server rating"):t("Użyj oceny lokalnej","Use offline rating")}</button>)}
        </>}
      </section>)}
      <Reader key={pack.id} {...{pack,update,t}} />
    </>}
  </main>;
}
